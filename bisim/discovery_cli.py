"""Local CLI for passive suggestions and the reviewed library reference."""

import json
import sys
from pathlib import Path

from .source import ConfigurationError


def register(commands):
    group = commands.add_parser("flow", help="Discover operations and freeze a reviewed reference")
    sub = group.add_subparsers(dest="action", required=True)
    suggest = sub.add_parser("suggest", help="Inspect local metadata or the synthetic library")
    suggest.add_argument("--source", type=Path)
    suggest.add_argument("--save", action="store_true", help="Retain the graph for mapping review")
    active = {}
    for name, help_text in (
        ("record", "Replay an ordered demonstration on two fresh library fixtures"),
        ("explore", "Explore return, retry, cancellation and branch controls"),
        ("reduce", "Shorten a reproducible Back-dependent library failure"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        active[name] = cmd
        cmd.add_argument("--write-budget", type=int, required=True, help="Total across resets")
        cmd.add_argument("--confirm", action="store_true", help="Authorize this synthetic replay")
        if name == "explore":
            cmd.add_argument("--prioritize", action="append", default=[], metavar="CASE")
            cmd.add_argument("--recording", help="Include this completed library demonstration")
        else:
            cmd.add_argument("--role", required=True)
            cmd.add_argument("--step", required=True, action="append", dest="steps")
    freeze = sub.add_parser("freeze", help="Approve tested evidence and seal a reference contract")
    freeze.add_argument("id", help="Completed exploration ID")
    freeze.add_argument("--rule", required=True)
    freeze.add_argument(
        "--confirm",
        required=True,
        action="store_true",
        help="Approve the scope and up to 12 disposable challenge writes",
    )
    show = sub.add_parser("show", help="Reopen a saved graph, recording or contract")
    show.add_argument("id")
    handoff = sub.add_parser("handoff", help="Print the approved synthetic examples for an author")
    handoff.add_argument("id", help="Frozen contract ID")
    mapping = sub.add_parser("map", help="Review ordered bindings across two saved graphs")
    mapping.add_argument("--source-graph", required=True)
    mapping.add_argument("--target-graph", required=True)
    mapping.add_argument("--from", dest="sources", action="append", required=True, metavar="NODE")
    mapping.add_argument("--to", dest="targets", action="append", required=True, metavar="NODE")
    mapping.add_argument("--confirm", action="store_true", help="Save the reviewed bindings")
    locate = sub.add_parser("locate", help="Resolve a private operation ID read from stdin")
    locate.add_argument("id", help="Saved graph ID")
    locate.add_argument("--source", type=Path, required=True)
    locate.add_argument("--document", type=int, help="OpenAPI document number from the graph")
    review = sub.add_parser("review", help="Check two operator-supplied reference observations")
    review.add_argument("id", help="Saved suggestions graph ID")
    review.add_argument("--evidence", type=Path, required=True, help="Private synthetic JSON")
    pin = sub.add_parser("pin", help="Review a retry invariant on supplied observations")
    pin.add_argument("--retry", required=True, help="Stable history ending in a repeated write")
    pin.add_argument("--control", required=True, help="Different actor on the same branch")
    pin.add_argument("--holdout", required=True, help="Same actor retrying on a different branch")
    pin.add_argument("--slot", type=int, required=True, help="Logical effect to compare")
    pin.add_argument("--confirm", action="store_true", help="Freeze this local specification")
    seal = sub.add_parser("seal", help="Pin the owner's critical operation slots before discovery")
    seal.add_argument("--list", dest="roster", type=Path, required=True)
    score = sub.add_parser("score", help="Count reviewed suggestions and twice-replayed operations")
    score.add_argument("id", help="Sealed list ID")
    score.add_argument("--graph", required=True, help="Saved project suggestions ID")
    score.add_argument("--review", type=Path, required=True, help="Owner decisions JSON")
    for cmd in (suggest, *active.values(), freeze, show, review, pin, mapping, seal, score):
        cmd.add_argument("--view", action="store_true", help="Open the read-only local viewer")


def dispatch(args):
    from . import discovery

    scope = args.project
    action = args.action
    if action == "suggest":
        result = discovery.suggest(args.source, scope=scope, save=args.save)
    elif action == "show":
        result = discovery.show(args.id, scope=scope)
    elif action == "handoff":
        result = discovery.handoff(args.id, scope=scope)
    elif action == "review":
        result = discovery.review_observations(args.id, args.evidence, scope=scope)
    elif action == "pin":
        result = discovery.pin(
            args.retry, args.control, args.holdout, args.slot, confirm=args.confirm, scope=scope
        )
    elif action == "seal":
        result = discovery.seal(args.roster, scope=scope)
    elif action == "score":
        result = discovery.score(args.id, args.graph, args.review, scope=scope)
    elif action == "map":
        result = discovery.mapping(
            args.source_graph,
            args.target_graph,
            args.sources,
            args.targets,
            confirm=args.confirm,
            scope=scope,
        )
    elif action == "locate":
        name = sys.stdin.buffer.readline(259).removesuffix(b"\n").removesuffix(b"\r")
        if not name or len(name) > 256:
            raise ConfigurationError("Supply one bounded operation ID on standard input.")
        try:
            operation = name.decode("utf-8")
        except UnicodeError:
            raise ConfigurationError("Supply a UTF-8 operation ID on standard input.") from None
        result = discovery.locate(
            args.id, args.source, operation, document=args.document, scope=scope
        )
    elif action == "freeze":
        result = discovery.freeze(args.id, rule=args.rule, confirm=args.confirm, scope=scope)
    elif not args.confirm:
        result = discovery.suggest(scope=scope)
    elif action == "explore":
        if len(args.prioritize) > 32:
            raise ConfigurationError("Choose up to 32 case priorities.")
        result = discovery.explore(
            write_budget=args.write_budget,
            criticality={case: 3 for case in args.prioritize},
            recording_id=args.recording,
            scope=scope,
        )
    else:
        replay = discovery.record if action == "record" else discovery.reduce
        result = replay(args.role, args.steps, write_budget=args.write_budget, scope=scope)
    code = 2 if result["state"] in ("blocked", "incomplete", "partial", "unstable") else 0
    return result, code


def display(result):
    lines = [f"{result['schema']} · {result['state']}"]
    if "critical_count" in result:
        lines.append(f"Critical operations: {result['critical_count']}")
        if "overall" in result:
            for key in ("overall", "without_demonstrations"):
                counts = result[key]
                lines.append(
                    f"{key.replace('_', ' ')} · {counts['replayed']}/{counts['critical']} replayed twice"
                    f" · {counts['confirmed']}/{counts['suggested']} confirmed"
                )
            lines.append(f"Review time: {result['review_seconds']} seconds")
    elif "graph" in result:
        graph = result["graph"]
        lines.append(f"{len(graph['nodes'])} nodes · {len(graph['edges'])} evidence edges")
        lines.extend(f"  {n['id']}  {n['kind']}" for n in graph["nodes"])
        lines.extend(f"  {gap}" for gap in graph["gaps"])
        lines.append("Review the graph and library action catalog with --json.")
    elif "evidence" in result:
        evidence = result["evidence"]
        for case in evidence.get("cases", []):
            lines.append(f"  {case['name']} · {case['state']}")
        for rule in evidence.get("rules", []):
            lines.append(f"  {rule['id']} · {rule['state']}")
        if evidence.get("reason"):
            lines.append(evidence["reason"])
        if evidence.get("violation"):
            diff = evidence["violation"]
            lines.append(
                f"{diff['branch']} · expected {diff['expected']} · observed {diff['observed']}"
            )
            lines.append(" -> ".join(evidence["reduced"]["actions"]))
        if "runs" in evidence:
            lines.append(f"Operator-supplied histories: {len(evidence['runs'])}")
        if "coverage" in evidence:
            coverage = evidence["coverage"]
            lines.append(
                f"{len(coverage['transitions'])} transitions covered · "
                f"{len(coverage['uncovered_transitions'])} untested"
            )
        if "writes_used" in evidence:
            lines.append(f"Write attempts: {evidence['writes_used']}")
    elif "contract" in result:
        contract = result["contract"]
        lines.append(f"{contract['operation']} · {contract['rule']}")
        if "slot" in contract:
            lines.append(f"Operator-supplied values · slot {contract['slot']}")
        lines.append(", ".join(contract["controls"]))
    elif "mapping" in result:
        lines.append(json.dumps(result["mapping"]))
    elif "examples" in result:
        lines.extend(
            f"  {case['name']} · {' -> '.join(case['actions'])}" for case in result["examples"]
        )
        lines.append("Use --json for the exact checkpoints and obligations.")
    elif "node" in result:
        lines.append(result["node"])
    return "\n".join([*lines, result["next_action"], result["id"]])
