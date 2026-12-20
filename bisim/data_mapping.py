"""Closed, typed business projections. Raw values never cross the report boundary."""

import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from itertools import groupby
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MISSING = object()
SCALAR = r"(?:bytes|text|nfc|currency|integer|decimal:(?:[0-9]|1[0-8])|instant:[0-6]|local:[0-6]:[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*)"
COLLECTION = ("ordered:", "multiset:")


def _time(kind, value):
    clock, digits, *zone = kind.split(":")
    precision = int(digits)
    if isinstance(value, datetime):
        stamp = value
        if stamp.microsecond % (10 ** (6 - precision)):
            raise ValueError
    else:
        fraction = rf"\.[0-9]{{{precision}}}" if precision else ""
        offset = r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])" if clock == "instant" else ""
        if (
            not isinstance(value, str)
            or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}" + fraction + offset, value
            )
            or value.endswith("-00:00")
        ):
            raise ValueError
        # Python 3.10 accepts only 3 or 6 fractional digits.
        if precision:
            value = value[: 20 + precision] + "0" * (6 - precision) + value[20 + precision :]
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if clock == "instant" and stamp.utcoffset() is not None:
        return b"Z" + stamp.astimezone(timezone.utc).isoformat().encode()
    if clock == "local" and stamp.tzinfo is None:
        try:
            tz = timezone.utc if zone[0] == "UTC" else ZoneInfo(zone[0])
        except ZoneInfoNotFoundError:
            raise ValueError from None
        if (
            stamp.replace(tzinfo=tz, fold=0).utcoffset()
            != stamp.replace(tzinfo=tz, fold=1).utcoffset()
        ):
            raise ValueError  # ambiguous or nonexistent wall time
        return b"L" + zone[0].encode() + b":" + stamp.isoformat().encode()
    raise ValueError


def _pack(parts):
    buf = bytearray()
    for part in parts:
        if len(buf) + len(part) > 120000:
            raise ValueError
        buf.extend(len(part).to_bytes(4, "big"))
        buf.extend(part)
    return bytes(buf)


def _collection(kind, children):
    if not kind.startswith("ordered:"):
        children.sort()
    return b"A" + _pack(children)


def canonical(kind, value):
    """Encode one field without relying on an engine's affinity or collation."""
    if value is MISSING:
        return b"M"
    if value is None:
        return b"N"
    if kind.startswith(("instant:", "local:")):
        return _time(kind, value)
    if kind.startswith(COLLECTION):
        if isinstance(value, str) and len(value) <= 65536:
            value = json.loads(value)
        if not isinstance(value, list) or len(value) > 1024:
            raise ValueError
        child = kind.split(":", 1)[1]
        return _collection(kind, [canonical(child, v) for v in value])
    if kind == "bytes" and isinstance(value, (bytes, memoryview)):
        return b"B" + bytes(value)
    if isinstance(value, str):
        if len(value) > 65536:
            raise ValueError
        if kind in ("text", "nfc"):
            text = unicodedata.normalize("NFC", value) if kind == "nfc" else value
            return b"T" + text.encode("utf8")
        if kind == "currency" and re.fullmatch("[A-Z]{3}", value):
            return b"C" + value.encode("ascii")
    if kind == "integer":
        if isinstance(value, str) and re.fullmatch(r"0|-?[1-9][0-9]{0,18}", value):
            value = int(value)
        if type(value) is int and -(2**63) <= value < 2**63:
            return b"I" + value.to_bytes(8, "big", signed=True)
    if kind.startswith("decimal:"):
        scale = int(kind.split(":")[1])
        if isinstance(value, Decimal) and value.is_finite() and value.as_tuple().exponent == -scale:
            value = format(value, "f")
        fraction = rf"\.[0-9]{{{scale}}}" if scale else ""
        if (
            isinstance(value, str)
            and re.fullmatch(r"-?(0|[1-9][0-9]{0,37})" + fraction, value)
            and len(value.lstrip("-").replace(".", "")) <= 38
        ):
            return b"D" + (value.lstrip("-") if Decimal(value).is_zero() else value).encode()
    raise ValueError


def _names(names, minimum, maximum):
    if (
        not isinstance(names, list)
        or not minimum <= len(names) <= maximum
        or any(
            not isinstance(n, str) or not re.fullmatch("[A-Za-z_][A-Za-z0-9_]{0,62}", n)
            for n in names
        )
        or len(set(names)) != len(names)
    ):
        raise ValueError


def validate(mapping):
    """Field slots align left to right. Many-side rows carry one child each."""
    if set(mapping) != {
        "schema",
        "cardinality",
        "key",
        "source",
        "target",
        "types",
        "relationships",
    }:
        raise ValueError
    shape = mapping["cardinality"]
    if mapping["schema"] != "mapping/v1" or shape not in ("1:1", "1:N", "N:1", "multiset"):
        raise ValueError
    keys, types, relations = mapping["key"], mapping["types"], mapping["relationships"]
    _names(keys, 0 if shape == "multiset" else 3, 8)
    if (
        not isinstance(types, list)
        or not 1 <= len(types) <= 32
        or any(
            not isinstance(t, str)
            or len(t) > 100
            or not re.fullmatch(r"(?:(?:ordered|multiset):)?" + SCALAR, t)
            for t in types
        )
    ):
        raise ValueError
    if (
        not isinstance(relations, list)
        or any(type(i) is not int or not 0 <= i < len(types) for i in relations)
        or len(set(relations)) != len(relations)
    ):
        raise ValueError
    if shape == "multiset" and (keys or relations):
        raise ValueError
    for side in ("source", "target"):
        binding = mapping[side]
        if (
            not {"table", "fields"}
            <= set(binding)
            <= {"table", "fields", "key", "key_map", "position"}
        ):
            raise ValueError
        fields = binding["fields"]
        physical = binding.get("key", keys)
        _names(physical, len(keys), len(keys))
        _names([binding["table"]], 1, 1)
        _names(fields, len(types), len(types))
        _names([*physical, *fields], 1, 40)
        many = shape == ("1:N" if side == "target" else "N:1")
        if many and sum(t.startswith(COLLECTION) for t in types) != 1:
            raise ValueError
        if "position" in binding:
            if not many:
                raise ValueError
            _names([*physical, *fields, binding["position"]], 1, 41)
        elif many and any(t.startswith("ordered:") for t in types):
            raise ValueError
        if "key_map" in binding:
            pairs = binding["key_map"]
            if not keys or not isinstance(pairs, list) or not 1 <= len(pairs) <= 4096:
                raise ValueError
            for pair in pairs:
                if not isinstance(pair, list) or len(pair) != 2:
                    raise ValueError
                for v in pair:
                    if type(v) is int and abs(v) >= 2**53:
                        raise ValueError
                    _identity(v)
            if any(len(set(col)) != len(pairs) for col in zip(*pairs)):
                raise ValueError


def _identity(value):
    if type(value) is int:
        return canonical("integer", value)
    if isinstance(value, str) and 0 < len(value) <= 256:
        return canonical("text", value)
    raise ValueError


def _fold(rows, types):
    child = next(i for i, t in enumerate(types) if t.startswith(COLLECTION))
    items = []
    first = None
    size = 0
    for pos, *fields in rows:
        if pos < 0:
            raise ValueError
        if first is None:
            first = fields
        if (
            len(items) >= 1024
            or any(v != first[i] for i, v in enumerate(fields) if i != child)
            or (types[child].startswith("ordered:") and pos != len(items))
        ):
            raise ValueError
        size += len(fields[child])
        if size > 120000:
            raise ValueError
        items.append(fields[child])
    first[child] = _collection(types[child], items)
    return tuple(first)


def project(reader, mapping, side, stats):
    """Yield bounded logical facts. External grouping handles interleaved parents."""
    binding = mapping[side]
    shape = mapping["cardinality"]
    many = shape == ("1:N" if side == "target" else "N:1")
    fields, keys = binding["fields"], binding.get("key", mapping["key"])
    aliases = dict(binding.get("key_map", []))
    types = mapping["types"]
    rules = [t.split(":", 1)[1] if many and t.startswith(COLLECTION) else t for t in types]
    columns = [*keys, *fields]
    if "position" in binding:
        columns.append(binding["position"])
    stats[side + "_records"] = 0
    with closing(sqlite3.connect("")) as spool:
        if many:
            spool.executescript("""PRAGMA page_size=4096; PRAGMA max_page_count=262144;
                PRAGMA cache_size=-4096; PRAGMA journal_mode=OFF;""")
            names = ",".join(f"v{i} BLOB" for i in range(len(types)))
            spool.execute(
                f"CREATE TABLE children(k BLOB,p INTEGER,n INTEGER,{names},"
                "PRIMARY KEY(k,p,n)) WITHOUT ROWID"
            )
            insert = (
                "INSERT INTO children VALUES(" + ",".join("?" for _ in range(3 + len(types))) + ")"
            )
        for n, row in enumerate(reader.rows(binding["table"], columns)):
            stats[side + "_records"] += 1
            key = None
            try:
                identity = [row[k] for k in keys]
                if aliases:
                    _identity(identity[-1])
                    identity[-1] = aliases[identity[-1]]
                key = _pack(map(_identity, identity)) if keys else b"bag"
                values = tuple(canonical(t, row.get(f, MISSING)) for f, t in zip(fields, rules))
                if not many:
                    yield key, values
                    continue
                pos = row[binding["position"]] if "position" in binding else 0
                if type(pos) is not int or not 0 <= pos < 2**63:
                    raise ValueError
                spool.execute(insert, (key, pos, n, *values))
            except (ValueError, KeyError, OverflowError, RecursionError):
                # Poison only this parent. A partial aggregate could look like
                # a missing child, while a different parent can still prove a fault.
                if many and key is not None:
                    spool.execute(insert, (key, -1, n, *([None] * len(types))))
                else:
                    yield None
                    if many:
                        return
        if many:
            stats["group_bytes"] = spool.execute("PRAGMA page_count").fetchone()[0] * 4096
            rows = spool.execute("SELECT * FROM children ORDER BY k,p,n")
            for key, group in groupby(rows, lambda row: row[0]):
                try:
                    yield key, _fold(((p, *values) for _, p, _, *values in group), types)
                except ValueError:
                    yield None
