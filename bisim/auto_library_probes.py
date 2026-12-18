"""Build public development examples and separate seed-derived challenges."""

from __future__ import annotations

import ast
import hashlib
import re

from .rehearsal import canonical
from .repo_store import digest, require


def _text(raw):
    return raw.decode("utf-8", "replace")[:65536]


_COMPARE = r"(?:===|!==|==|!=|<=|>=|<|>)"
SYMBOLS = ["a.b", "a-b", "a*b", "a+b", "(a)", "[a]", "a\\b", "$a", "a^b", "a|b", "a?b", "{a}"]
UNICODE = [
    "caf\u00e9",
    "cafe\u0301",
    "\u65e5\u672c\u8a9e",
    "\U0001f600",
    "\u05e9\u05dc\u05d5\u05dd",
]
NEWLINES = ["a\n", "a\r\n"]


def _boundaries(source):
    """Integer comparison constants seen in the public source, with omission counts."""
    found, other = [], 0
    for match in re.finditer(
        rf"(?<![\w.])(-?\d+(?:\.\d+)?)\s*{_COMPARE}(?!=)|(?<!=){_COMPARE}\s*(-?\d+(?:\.\d+)?)(?![\w.])",
        source,
    ):
        raw = match[1] or match[2]
        if re.fullmatch(r"-?\d{1,6}", raw) and int(raw) >= 0:
            found.append(int(raw))
        else:
            other += 1
    seen = sorted(set(found))
    return seen[:8], {"boundaries": max(len(seen) - 8, 0), "non_integer_conditions": other}


def mine(files, entry):
    raw_source = files[entry]
    source = _text(raw_source)
    boundaries, omitted = _boundaries(source)
    omitted["truncated_source"] = len(raw_source) > 65536
    declarations = "\n".join(_text(f) for k, f in files.items() if k.endswith(".d.ts"))
    tests = [_text(f) for k, f in files.items() if re.search(r"\b(test|spec)s?\b", k)]
    texts = "\n".join(tests + [declarations])[:131072]
    names = set(re.findall(r"export\s+default\s+function\s+(\w{1,48})", source))
    names.update(re.findall(r"""import\s+(\w{1,48})\s+from\s+['"]\./""", texts))
    options = sorted(set(re.findall(r"\b([a-z][a-zA-Z0-9_]{0,23})\?\s*:\s*boolean", declarations)))
    require(len(options) <= 6, "review_library_options")
    terms = source + "\n" + declarations
    escapes = bool(re.search(r"\.replace(?:All)?\(|\bRegExp\b|\bescape\w*\(", source))
    evidence = {
        "operation": "default export",
        "boundaries": boundaries,
        "escapes": escapes,
        "omitted": omitted,
        "options": [
            {
                "name": key,
                "type": "boolean",
                "default": (
                    match[1] == "true"
                    if (match := re.search(rf"\b{key}\s*=\s*(true|false)\b", source))
                    else "unknown"
                ),
            }
            for key in options
        ],
        "tests_mined": len(tests),
        "upstream_tests": "not executed; development dependencies unavailable",
        "declarations": bool(declarations),
        "binary": "Uint8Array" in terms,
        "url": bool(re.search(r"\bURL\b", terms)),
        "newline": bool(re.search(r"\\[nr]|\bnewline\b", terms)),
        "trim": ".trim(" in source,
        "exceptions": sorted(set(re.findall(r"throw new (TypeError|Error|RangeError)\(", source))),
    }
    probes = []
    for name in sorted(names)[:8]:
        for match in re.finditer(
            rf"""\b{re.escape(name)}\(\s*('(?:\\.|[^\\'\n]){{0,100}}'|"(?:\\.|[^\\"\n]){{0,100}}")""",
            texts,
        ):
            try:
                raw = ast.literal_eval(match[1])
            except (ValueError, SyntaxError):
                continue
            # These are untrusted public inputs. Never transmit the raw literal to a role.
            if re.fullmatch(r"[A-Za-z0-9_.,/: %\t\r\n-]{0,100}", raw):
                probes.append([raw])
    for seq in re.findall(r"\b(?:inputs?|samples?)\s*=\s*\[([^\]]{1,1024})\]", texts):
        for item in re.findall(r"'([A-Za-z0-9_.,/: %\\-]{1,100})'", seq):
            if re.fullmatch(r"(?:[a-z ]|\\[rnt])+", item):
                probes.append([ast.literal_eval("'" + item + "'")])
    evidence["literal_examples"] = len({digest(p) for p in probes})
    omitted["literals"] = max(len(probes) - 48, 0)
    return evidence, probes[:48]


def _samples(tag, info):
    values = [tag, tag + " ", "\t" + tag, tag + " " + tag, tag + "\n"]
    if info["url"]:
        host = tag + ".example"
        address = "https://" + host
        values.extend(
            [
                host,
                "//" + host,
                address,
                address + "/a b",
                address + "/a%20b",
                "  " + address + "\t",
                "http://" + tag,
                address + ":99999",
                address + "/b?c=1",
            ]
        )
    if info["newline"]:
        values.extend(tag + tail for tail in ["\r", "\r\n", "\n\n", " \n", "\n\r\n", "\ny"])
    return values


def _family(tag, info, public):
    samples = _samples(tag, info)
    if public:
        samples.extend(["", "\n", "\r\n", " ", "0", "\r"])
    for sample in samples:
        yield [sample]
        if info["binary"]:
            yield [{"$bytes": sample.encode().hex()}]
    for option in info["options"]:
        for value in samples[:10]:
            yield [value, {option["name"]: True}]
            yield [value, {option["name"]: False}]
    if public:
        yield [1]
        yield [None]
        yield [True]
        yield [[]]
        yield [{}]
        yield [{"$integer": "9007199254740993"}]
    else:
        yield [int(hashlib.sha256(tag.encode()).hexdigest()[:7], 16)]


def _public(info):
    """Boundary and symbol stimuli derived only from public source and fixed vocabularies."""
    for n in info.get("boundaries", []):
        for k in range(max(n - 1, 0), n + 2):
            yield [k], "boundary"
            if k <= 100:
                yield ["a" * k], "boundary"
    kind = "escape" if info.get("escapes") else "symbol"
    for i, text in enumerate(SYMBOLS):
        yield [text], kind
        if info["binary"]:
            yield [{"$bytes": text.encode().hex()}], kind
        if i < 3:
            for option in info["options"]:
                yield [text, {option["name"]: True}], kind
                yield [text, {option["name"]: False}], kind
    for text in UNICODE + NEWLINES:
        yield [text], "unicode"
        if info["binary"]:
            yield [{"$bytes": text.encode().hex()}], "unicode"
    for option in info["options"][:3]:
        yield [UNICODE[0], {option["name"]: True}], "unicode"
        yield [UNICODE[0], {option["name"]: False}], "unicode"


def probes(info, literals, seed, *, fresh=False):
    require(isinstance(seed, str) and bool(seed), "missing_seed")
    rows = {}

    def add(args, origin, provenance=None):
        rows.setdefault(
            digest(args), {"args": args, "origin": origin, "provenance": provenance or origin}
        )

    if not fresh:
        for args in _family("q", info, True):
            add(args, "development")
        for args in literals:
            add(args, "upstream")
        for args, provenance in _public(info):
            add(args, "development", provenance)
    for i in range(1 if fresh else 4):
        tag = digest([seed, i])[:10]
        for args in _family(tag, info, False):
            add(args, "sealed")
    require(len(rows) <= 640, "case_limit")
    return list(rows.values())


def _valid(value, depth=0):
    if depth > 4:
        return False
    if value is None or type(value) in (bool, int):
        return True
    if type(value) is str:
        return len(value) <= 128 and all(c in "\t\r\n" or c.isprintable() for c in value)
    if type(value) is list:
        return len(value) <= 12 and all(_valid(x, depth + 1) for x in value)
    if type(value) is dict:
        if set(value) == {"$bytes"}:
            return type(value["$bytes"]) is str and re.fullmatch(
                "(?:[0-9a-f]{2}){0,128}", value["$bytes"]
            )
        if set(value) == {"$integer"}:
            return type(value["$integer"]) is str and re.fullmatch(
                "-?(?:0|[1-9][0-9]{0,48})", value["$integer"]
            )
        return len(value) <= 12 and all(
            re.fullmatch(r"[a-zA-Z]\w{0,23}", k) and _valid(v, depth + 1) for k, v in value.items()
        )
    return False


def proposed(items):
    require(type(items) is list and len(items) <= 64, "invalid_proposal")
    for item in items:
        require(
            type(item) is dict
            and set(item) == {"args"}
            and type(item["args"]) is list
            and 1 <= len(item["args"]) <= 2
            and _valid(item["args"])
            and len(canonical(item)) <= 1024,
            "invalid_proposal",
        )
        yield {"args": item["args"], "origin": "proposed", "provenance": "proposed"}


def describe(rows):
    values = [row["args"] for row in rows]
    binary = sum(type(v[0]) is dict and "$bytes" in v[0] for v in values)
    options = sum(len(v) > 1 for v in values)
    provenance = {}
    for row in rows:
        tag = row.get("provenance", row["origin"])
        provenance[tag] = provenance.get(tag, 0) + 1
    return {
        "inputs": len(values),
        "stimuli": len({digest(v) for v in values}),
        "provenance": provenance,
        "strings": len({v[0] for v in values if type(v[0]) is str}),
        "options": options,
        "binary": binary,
        "typed": sum(type(v[0]) is not str for v in values),
        "sealed": sum(row["origin"] == "sealed" for row in rows),
        "assertions": len(rows),
        "obligations": 1
        + len({k for v in values if len(v) > 1 and type(v[1]) is dict for k in v[1]})
        + int(bool(binary))
        + int(any("error" in r["expected"] for r in rows)),
    }


def strength(rows):
    """Evaluate counterfactual outputs against independent actual observations."""
    default = {digest(r["args"][:1]): r["expected"] for r in rows if len(r["args"]) == 1}
    mutants = {"identity": [], "constant": []}
    constant = rows[0]["expected"]
    # An off-by-one at a mined boundary changes only the boundary value itself, so
    # it is visible only if the reference differs from a neighbour there.
    edge = {}
    for r in rows:
        tag, first = r.get("provenance"), r["args"][0]
        if tag == "boundary" and len(r["args"]) == 1:
            edge[(type(first).__name__, first if type(first) is int else len(first))] = r[
                "expected"
            ]
    kills = [
        any(
            (kind, n + d) in edge and canonical(value) != canonical(edge[(kind, n + d)])
            for d in (-1, 1)
        )
        for (kind, n), value in edge.items()
    ]
    if kills:
        mutants["off_by_one"] = kills
    # Escaping only some metacharacters leaves the other symbol rows unchanged.
    partial = [
        canonical(r["expected"]) != canonical({"value": r["args"][0]})
        for r in rows
        if r.get("provenance") == "escape" and len(r["args"]) == 1
    ]
    if partial:
        mutants["partial_escape"] = partial
    for row in rows:
        args = row["args"]
        expected = row["expected"]
        for name, alternative in [
            ("identity", {"value": args[0]}),
            ("constant", constant),
            ("swallow_error", {"value": False} if "error" in expected else None),
            ("ignore_options", default.get(digest(args[:1])) if len(args) > 1 else None),
        ]:
            if alternative is not None:
                mutants.setdefault(name, []).append(canonical(expected) != canonical(alternative))
    return {name: sum(kills) for name, kills in mutants.items()}
