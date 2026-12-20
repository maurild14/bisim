"""Cold-install proof for agent-proposed applications.

`app_package.cold_install` verifies, transfers, installs and starts the machine. These phases
then prove the installed bundle against the original through the frozen journeys alone: no
knowledge of what the application does. Every challenge uses text chosen after authorship.
"""

from __future__ import annotations

import json
import secrets
import shutil
from pathlib import Path

from . import app_contract, app_data
from . import pilot_journeys as pj
from .app_package import (
    APP_ROOT,
    BACKUP,
    ContainerApp,
    _pretty,
    _reader_for,
    canonical,
    sha256,
)


def _print(state) -> str:
    return sha256(canonical(state))


class Receiver:
    """Runs journeys against the installed bundle on a chosen database file."""

    def __init__(self, box, port, entry, names, browser, scratch):
        self.box, self.port, self.entry, self.browser = box, port, entry, browser
        self.scratch = Path(scratch)
        self.impl = pj.Implementation("candidate", Path("."), "python", entry, names)
        self.count = 0

    def reader(self, db):
        return _reader_for(self.box, db, self.scratch, app_data.read_tables)

    def server(self, db, seed="/in/seed.json"):
        return ContainerApp(self.box, self.port, db, seed, self.entry)

    def run(self, steps, db):
        self.count += 1
        label = f"cold-{self.count}"
        work = self.scratch / label
        work.mkdir()
        try:
            return pj.Scenario(
                self.impl,
                self.browser,
                None,
                work,
                label,
                self.reader(db),
                server_factory=lambda *_: self.server(db),
            ).run(steps)
        finally:
            shutil.rmtree(work, ignore_errors=True)


def prove(phases, report, evidence, app, *, box, port, manifest, scratch, reference_dir, browser):
    journeys = app.rules.journeys
    selected = list(journeys)
    reference = pj.load_implementation(reference_dir)
    names = tuple(manifest.get("journeys", ()))
    receiver = Receiver(box, port, manifest["entry"], names, browser, scratch)
    write = journeys[app.repeatable]["steps"] if app.repeatable else None
    with app.servers() as factory:

        def original(journey, steps=None, observe=None):
            runner = pj.Runner(
                browser,
                app.seed,
                app.reader,
                Path(scratch) / ("original-" + secrets.token_hex(4)),
                server_factory=factory,
                observe=observe,
            )
            return runner.run(reference, journey, steps)

        _empty(phases, receiver, app)
        _history(phases, receiver, original, app, scratch)
        _journeys(phases, receiver, original, app, selected, evidence)
        db = "/data/live.sqlite"
        read = receiver.reader(db)
        _restart(phases, receiver, db, read, write)
        _challenge(phases, report, receiver, original, app)
        _restore(phases, receiver, db, read, write)


def _started(phases, name, server):
    try:
        server.start()
    except pj.RunError as error:
        phases.add(name, "fail", f"{name}_{error}")


def _empty(phases, receiver, app):
    db = "/data/empty.sqlite"
    server = receiver.server(db, "/in/seed.empty.json")
    _started(phases, "empty_start", server)
    server.stop()
    state = receiver.reader(db)()
    wanted = set(json.loads(app.seed.read_bytes()))
    if any(state["tables"].values()) or not wanted <= set(state["tables"]):
        phases.add("empty_start", "fail", "empty_start_not_empty")
    phases.add("empty_start", "pass", digests={"projection": _print(state)})


def _history(phases, receiver, original, app, scratch):
    """Import data the original wrote itself, then start on it without changing a row."""
    history = Path(scratch) / "history.sqlite"
    journey = app.rules.journeys[app.repeatable or (app.writes or tuple(app.rules.journeys))[0]]
    run = original(journey, observe=lambda db: shutil.copyfile(db, history) and {})
    if run["status"] != "ok":
        phases.add("import", "fail", "history_unavailable")
    source = app_data.read_tables(history)
    db = "/data/app.sqlite"
    box, read = receiver.box, receiver.reader(db)
    box.put("/in/history.sqlite", history.read_bytes())

    def importer(*extra):
        command = [f"{APP_ROOT}/venv/bin/python", "-I", f"{APP_ROOT}/import_data.py"]
        command += ["--source", "/in/history.sqlite", "--target", db, *extra]
        done = box.run(*command, workdir=APP_ROOT)
        return done.returncode, (done.stdout + done.stderr).decode("utf8", "replace")[-300:]

    code, said = importer("--dry-run")
    if code or box.sh(f"test -e {db}").returncode == 0:
        phases.add("import", "fail", "dry_run_failed" if code else "dry_run_wrote", detail=said)
    code, said = importer()
    if code:
        phases.add("import", "fail", "import_failed", detail=said)
    if read() != source:
        phases.add("import", "fail", "import_mismatch")
    phases.add(
        "import",
        "pass",
        digests={"history_sha256": sha256(history.read_bytes()), "projection": _print(source)},
    )
    server = receiver.server(db)
    _started(phases, "history_start", server)
    server.stop()
    if read() != source:
        phases.add("history_start", "fail", "history_mismatch")
    phases.add("history_start", "pass", digests={"projection": _print(source)})


def _journeys(phases, receiver, original, app, selected, evidence):
    results = {}
    for jid in selected:
        journey = app.rules.journeys[jid]
        cand = receiver.run(journey["steps"], f"/data/j/{jid}.sqlite")
        verdict = pj.compare_journey(journey, app.rules.doc, original(journey), cand)
        results[jid] = {
            "status": verdict["status"],
            "rule": verdict["rule"],
            "candidate": cand.get("status"),
            "error": cand.get("error"),
        }
    (evidence / "journeys.json").write_bytes(_pretty(results))
    if any(r["status"] != "matched" for r in results.values()):
        phases.add("journeys", "fail", "journeys_failed", journeys=results)
    phases.add("journeys", "pass", journeys=results, rules_digest=app.rules.digest)


def _restart(phases, receiver, db, read, write):
    """A journey's writes survive a crash: `run` ends by killing the process."""
    if not write:
        phases.add("restart", "gap", "write_unavailable")
        return
    server = receiver.server(db)
    _started(phases, "restart", server)
    server.stop()
    before = read()
    receiver.run(write, db)
    after = read()
    _started(phases, "restart", server)
    server.stop()
    if before == after or read() != after:
        phases.add("restart", "fail", "restart_lost_write")
    phases.add("restart", "pass", digests={"projection": _print(after)})


def _challenge(phases, report, receiver, original, app):
    token = "q" + "".join(secrets.choice("abcdefghijkmnpqrstuvwxyz") for _ in range(9))
    outcomes = []
    for jid in app.writes:
        journey = app.rules.journeys[jid]
        steps = app_contract.challenge(journey["steps"], token)
        if not steps:
            continue
        ref = original(journey, steps)
        if ref["status"] != "ok" or any("error" in o for o in ref["observations"]):
            continue  # The original cannot follow the varied journey: no expectation exists.
        cand = receiver.run(steps, f"/data/j/challenge-{jid}.sqlite")
        verdict = pj.compare_journey({**journey, "steps": steps}, app.rules.doc, ref, cand)
        outcomes.append({"control": jid, "ok": verdict["status"] == "matched"})
    if not outcomes:
        phases.add("challenge", "gap", "challenge_unavailable")
        return
    if not all(o["ok"] for o in outcomes):
        phases.add("challenge", "fail", "hidden_control_failed", controls=outcomes)
    phases.add("challenge", "pass", controls=outcomes, token_sha256=sha256(token.encode()))


def _restore(phases, receiver, db, read, write):
    """Back up, lose a later write, restore, then write again and restart."""
    if not write:
        phases.add("restore", "gap", "write_unavailable")
        return
    box, server = receiver.box, receiver.server(db)
    _started(phases, "restore", server)
    backup = box.run(f"{APP_ROOT}/venv/bin/python", "-c", BACKUP, db, "/backup/app.sqlite")
    saved = read()
    server.stop()
    receiver.run(write, db)
    lost = read()
    restored = box.sh(f"rm -f {db} && cp /backup/app.sqlite {db}")
    _started(phases, "restore", server)
    server.stop()
    if backup.returncode or restored.returncode or lost == saved or read() != saved:
        phases.add("restore", "fail", "restore_mismatch")
    phases.add("restore", "pass", digests={"projection": _print(saved)})
    receiver.run(write, db)
    written = read()
    _started(phases, "write_again", server)
    server.stop()
    if written == saved or read() != written:
        phases.add("write_again", "fail", "write_after_restore_failed")
    phases.add("write_again", "pass", digests={"projection": _print(written)})
