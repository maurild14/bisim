"""Short-lived authenticated mail for a private preview. Runner retains all authority."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time

from .repo_store import Denied, digest, require, uid, valid


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def cipher():
    from cryptography.fernet import Fernet

    return Fernet(os.environ["BISIM_RELAY_KEY"].encode("ascii"))


def signature(verifier, grant):
    return hmac.new(bytes.fromhex(verifier), digest(grant).encode(), "sha256").hexdigest()


def account(user):
    require(re.fullmatch("[a-zA-Z0-9_-]{1,48}", user), "invalid_account")
    config = json.loads(os.environ["BISIM_RELAY_ACCOUNTS"])
    require(user in config, "invalid_account")
    return config[user]


def sign_in(header):
    require(header.startswith("Basic "), "sign_in")
    user, sep, password = base64.b64decode(header[6:], validate=True).decode("ascii").partition(":")
    require(
        sep
        and len(password) >= 32
        and secrets.compare_digest(account(user)["password_hash"], fingerprint(password)),
        "sign_in",
    )
    return user


def authenticate(header):
    return fingerprint(sign_in(header))


def enroll(db, data, now):
    user = data["account"]
    db.execute(
        "DELETE FROM bisim_devices_v1 WHERE owner_id=%s AND expires<=%s", (fingerprint(user), now)
    )
    token = data["invite"]
    require(
        len(token) >= 32
        and secrets.compare_digest(fingerprint(token), account(user)["enrollment_hash"]),
        "invalid_invite",
    )
    require(
        re.fullmatch("[a-f0-9]{64}", data["verifier"])
        and re.fullmatch("[a-f0-9]{64}", data["challenge"]),
        "invalid_device",
    )
    kind = data.get("kind")
    require(kind in ("paired", "assigned"), "invalid_device")
    assigned = kind == "assigned"
    if assigned:
        require(account(user).get("assigned") is True, "assignment_not_allowed")
    device = valid(data["device"])
    require(
        not db.execute(
            "SELECT 1 FROM bisim_revoked_devices_v1 WHERE device=%s", (device,)
        ).fetchone(),
        "invalid_device",
    )
    db.execute(
        "INSERT INTO bisim_devices_v1 VALUES(%s,%s,%s,%s,%s,%s,0,%s)",
        (
            fingerprint(user),
            device,
            data["verifier"],
            None if assigned else data["challenge"],
            assigned,
            now + (86400 * 7 if assigned else 300),
            kind,
        ),
    )
    return {"registered": True}


def runner(db, data, token, now):
    device = valid(data["device"])
    row = db.execute(
        "SELECT verifier,paired FROM bisim_devices_v1 WHERE device=%s AND expires>%s FOR UPDATE",
        (device, now),
    ).fetchone()
    require(row and secrets.compare_digest(row[0], fingerprint(token)), "invalid_device")
    if not row[1]:
        return {"pending": True}
    db.execute("UPDATE bisim_devices_v1 SET last_seen=%s WHERE device=%s", (now, device))
    if data["action"] == "complete":
        updated = db.execute(
            """UPDATE bisim_mail_v1 SET response=%s WHERE device=%s AND id=%s AND fence=%s
                 AND response IS NULL AND expires>%s AND until_at>%s""",
            (
                cipher()
                .encrypt(json.dumps([data["id"], data["reply"]], allow_nan=False).encode())
                .decode(),
                device,
                valid(data["id"]),
                valid(data["fence"]),
                now,
                now,
            ),
        )
        return {"ack": updated.rowcount == 1}
    item = db.execute(
        """SELECT id,body,expires FROM bisim_mail_v1 WHERE device=%s
           AND expires>%s AND response IS NULL AND (until_at IS NULL OR until_at<=%s)
           ORDER BY expires FOR UPDATE SKIP LOCKED LIMIT 1""",
        (device, now, now),
    ).fetchone()
    if not item:
        return {}
    key, body, expires = item
    recipient, message, request = json.loads(cipher().decrypt(body.encode(), ttl=32))
    require((recipient, message) == (device, key), "invalid_envelope")
    until = min(expires, now + 25)
    grant = {
        "id": key,
        "body": request,
        "device": device,
        "fence": uid(),
        "expires": until,
    }
    db.execute(
        "UPDATE bisim_mail_v1 SET fence=%s,until_at=%s WHERE id=%s", (grant["fence"], until, key)
    )
    return {"grant": grant, "signature": signature(row[0], grant)}


def inspect_public(db, data, owner, now):
    """A disconnected preview reads Git metadata only. Never unpack or execute a project here."""
    from pathlib import Path, PurePosixPath
    from urllib.parse import quote

    from . import repo_intake as intake
    from .repo_technologies import SUFFIXES

    key = digest(["inspection", owner, data["key"]])[:32]
    intent = digest(data)

    def existing():
        row = db.execute(
            "SELECT intent,report FROM bisim_inspections_v1 WHERE owner_id=%s AND id=%s AND expires>%s",
            (owner, key, now),
        ).fetchone()
        if row:
            require(row[0] == intent, "key_conflict")
            return json.loads(row[1])

    prior = existing()
    if prior:
        return prior
    preview = intake.snapshot(data["source"], Path("."), fetch=False)
    api = "https://api.github.com/repos/" + preview["project"]
    ref = preview["ref"]
    pin = (
        ref
        if intake.SHA1.fullmatch(ref)
        else intake._metadata(api + "/commits/" + quote(ref, safe=""))["sha"]
    )
    require(intake.SHA1.fullmatch(pin), "invalid_revision")
    manifest = intake._metadata(api + "/git/trees/" + pin + "?recursive=1")
    require(manifest["truncated"] is False, "select_smaller_component")
    tree = intake._Tree(None)
    languages = set()
    files = 0
    for entry in manifest["tree"]:
        path = intake._select(entry["path"], preview["component"])
        if path and intake._admit(tree, path, entry["mode"], entry["sha"]):
            files += 1
            suffix = PurePosixPath(path).suffix
            if suffix in SUFFIXES:
                languages.add(SUFFIXES[suffix].name)
    require(files, "empty_component")
    message = "Inspected public Git metadata. Connect a runner to inspect source and run checks."
    report = {
        "id": key,
        "schema": "automatic-report/v1",
        "operation": message,
        "reason": message,
        "events": [{"seq": 1, "message": message}],
        "mode": "inspect",
        "language": data.get("language", ""),
        "started": now,
        "starts": 0,
        "attempts": [],
        "state": "inspected",
        "download": False,
        "revision": 1,
        "inventory": {
            "revision": pin,
            "files": files,
            "omitted": len(tree.omitted),
            "components": 0,
            "languages": sorted(languages) or ["unknown"],
            "gaps": ["metadata_only"],
        },
        "project_verified": False,
    }
    db.execute(
        "INSERT INTO bisim_inspections_v1 VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (owner, key, intent, now + 604800, json.dumps(report)),
    )
    return existing()


def browser(db, data, owner, now):
    action = data["action"]
    if action == "pair":
        result = db.execute(
            """UPDATE bisim_devices_v1 SET challenge=NULL, paired=true, expires=%s
                WHERE owner_id=%s AND challenge=%s AND NOT paired AND expires>%s""",
            (now + 7 * 86400, owner, fingerprint(data["code"]), now),
        )
        require(result.rowcount == 1, "invalid_device_code")
        return {"paired": True}
    if action == "devices":
        rows = db.execute(
            """SELECT device,kind,paired,last_seen,expires FROM bisim_devices_v1
                WHERE owner_id=%s AND expires>%s ORDER BY expires""",
            (owner, now),
        ).fetchall()
        keys = ("id", "kind", "paired", "last_seen", "expires")
        return {"devices": [dict(zip(keys, row, strict=True)) for row in rows]}
    if action == "revoke":
        # Deleting the device cascades to its mail, so a granted fence can never be acknowledged.
        scope = " AND device=%s" if data.get("device") else ""
        args = (owner, valid(data["device"])) if scope else (owner,)
        db.execute(
            "INSERT INTO bisim_revoked_devices_v1 SELECT device,owner_id,%s FROM bisim_devices_v1"
            " WHERE owner_id=%s" + scope + " ON CONFLICT DO NOTHING",
            (now, *args),
        )
        db.execute("DELETE FROM bisim_devices_v1 WHERE owner_id=%s" + scope, args)
        if not scope:
            db.execute("DELETE FROM bisim_inspections_v1 WHERE owner_id=%s", (owner,))
        return {"revoked": True}
    require(
        action
        in (
            "recent",
            "status",
            "capabilities",
            "start",
            "download",
            "stop",
            "repair",
            "resume",
            "cases",
        ),
        "invalid_action",
    )
    if action == "start":
        from .auto_jobs import validate_start

        validate_start(data)
    if action == "status":
        row = db.execute(
            "SELECT report FROM bisim_inspections_v1 WHERE owner_id=%s AND id=%s AND expires>%s",
            (owner, valid(data["id"]), now),
        ).fetchone()
        if row:
            return json.loads(row[0])
    row = db.execute(
        """SELECT device FROM bisim_devices_v1 WHERE owner_id=%s AND expires>%s
                        AND paired AND last_seen>%s
                        ORDER BY last_seen DESC""",
        (owner, now, now - 35),
    ).fetchone()
    if not row:
        if action == "start" and data.get("mode") == "inspect":
            return inspect_public(db, data, owner, now)
        if action == "recent":
            return {"jobs": []}
        if action == "capabilities":
            from .repo_technologies import languages

            return {
                "enabled": False,
                "online": False,
                "providers": [],
                "languages": languages(),
                "location": "Runner offline",
                "catalog_revision": "",
                "refreshed_at": 0,
            }
        raise Denied("runner_offline")
    key = uid()
    envelope = cipher().encrypt(json.dumps([row[0], key, data], allow_nan=False).encode())
    db.execute(
        "INSERT INTO bisim_mail_v1(id,device,body,expires) VALUES(%s,%s,%s,%s)",
        (key, row[0], envelope.decode(), now + 32),
    )
    return key


def dispatch(db, data, auth, origin):
    now = int(time.time())
    action = data["action"]
    with db.transaction():
        if action == "enroll":
            return enroll(db, data, now)
        if action in ("poll", "complete"):
            require(auth.startswith("Bearer "), "invalid_device")
            answer = runner(db, data, auth[7:], now)
            db.execute("DELETE FROM bisim_mail_v1 WHERE expires<=%s", (now,))
            return answer
        require(origin and origin == os.environ["BISIM_ORIGIN"], "invalid_origin")
        owner = authenticate(auth)
        db.execute("DELETE FROM bisim_inspections_v1 WHERE expires<=%s", (now,))
        db.execute("DELETE FROM bisim_devices_v1 WHERE expires<=%s AND owner_id=%s", (now, owner))
        request = browser(db, data, owner, now)
    if type(request) is dict:
        return request
    # The relay never waits for a build or owns the job. Only wait for the runner's RPC receipt.
    end = time.monotonic() + 31
    while time.monotonic() < end:
        time.sleep(0.25)
        with db.transaction():
            row = db.execute(
                """DELETE FROM bisim_mail_v1 m USING bisim_devices_v1 d
                 WHERE m.device=d.device AND d.owner_id=%s AND d.paired AND d.expires>%s
                 AND m.id=%s AND m.response IS NOT NULL AND m.expires>%s RETURNING m.response""",
                (owner, int(time.time()), request, int(time.time())),
            ).fetchone()
            if row:
                key, reply = json.loads(cipher().decrypt(row[0].encode(), ttl=32))
                require(key == request, "invalid_envelope")
                return reply
    raise Denied("runner_offline")
