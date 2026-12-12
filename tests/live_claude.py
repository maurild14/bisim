"""Drive an installed Claude Code client using an offline, scripted model turn.

Only the model is simulated. Claude must expand the project skill, discover
the local server, pass its own permission checks and relay the real result.
Use this adapter only with the disposable project and home from the live suite.
"""

import json
import secrets
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import Thread

from live_dialogue import ALLOWED, Dialogue, ModelServer

PREFIX = "mcp__bisim__"


def _events(model: str, tool: str | None, arguments: dict, identifier="bisim", answer="Done"):
    """One Messages API stream, requesting at most one explicit operation."""
    usage = {"input_tokens": 10, "output_tokens": 1}
    message = {
        "id": "msg_" + identifier,
        "role": "assistant",
        "model": model,
        "type": "message",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": usage,
    }
    yield {"type": "message_start", "message": message}
    if tool:
        block = {
            "type": "tool_use",
            "id": "toolu_" + identifier,
            "name": PREFIX + tool,
            "input": {},
        }
        delta = {"type": "input_json_delta", "partial_json": json.dumps(arguments)}
    else:
        block = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": answer}
    yield {"type": "content_block_start", "index": 0, "content_block": block}
    yield {"type": "content_block_delta", "index": 0, "delta": delta}
    yield {"type": "content_block_stop", "index": 0}
    stop = {"stop_reason": "tool_use" if tool else "end_turn", "stop_sequence": None}
    yield {"type": "message_delta", "delta": stop, "usage": usage}
    yield {"type": "message_stop"}


def _evidence(block: dict) -> dict:
    content = block.get("content", [])
    texts = [content] if isinstance(content, str) else [part.get("text", "") for part in content]
    for text in texts:
        try:
            value = json.loads(text)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    if block.get("is_error"):
        return {"error": "tool_error"}
    raise AssertionError("Claude Code did not deliver a structured result.")


def session(
    root: Path,
    env: dict,
    tool: str | None,
    arguments: dict,
    *,
    skill: bool = False,
    deny: bool = False,
    dialogue: Dialogue | None = None,
) -> tuple[set[str], dict]:
    """Start a fresh process, then return discovered Bisim tools and the observed reply."""
    if not all(env.get(name) for name in ("CLAUDE_CONFIG_DIR", "HOME", "BISIM_STATE_HOME")):
        raise AssertionError("Use a disposable Claude home and local registration.")
    if Path(env["HOME"]).resolve() == Path.home() or Path(env["CLAUDE_CONFIG_DIR"]).resolve() == (
        Path.home() / ".claude"
    ):
        raise AssertionError("Use a disposable Claude home and local registration.")
    client = shutil.which("claude", path=env["PATH"])
    if not client or Path(client).resolve().is_relative_to(root):
        raise AssertionError("Use an installed Claude Code client outside the test project.")
    prompt = "Compare the wholesale checkout flow and explain the first difference."
    expected = ""
    if skill:
        prompt = "/bisim " + prompt
        path = root / ".claude" / "skills" / "bisim" / "SKILL.md"
        expected = path.read_text(encoding="utf-8").split("---", 2)[-1].strip()
        if not expected:
            raise AssertionError("The project skill has no instructions.")

    session_key = secrets.token_hex(24)
    visited = requested = expanded = False
    inventory: set[str] = set()
    results = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log request content or client metadata.

        def do_POST(self):
            nonlocal visited, requested, expanded
            if (
                self.path.partition("?")[0] != "/v1/messages"
                or self.headers.get("x-api-key") != session_key
            ):
                self.send_error(404)
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            visited = True
            inventory.update(
                item["name"].removeprefix(PREFIX)
                for item in request.get("tools", [])
                if item.get("name", "").startswith(PREFIX)
            )
            previous = None
            for message in request["messages"]:
                content = message["content"]
                for part in [{"text": content}] if isinstance(content, str) else content:
                    if expected and expected in part.get("text", "").replace("\r\n", "\n"):
                        expanded = True
                    if part.get("tool_use_id") == "toolu_bisim":
                        results.append(part)
                    if dialogue and part.get("tool_use_id") == "toolu_" + dialogue.identifier:
                        previous = _evidence(part)

            selected, params, identifier, answer = None, arguments, "bisim", "Done"
            if dialogue:
                dialogue.advance(previous)
                identifier = dialogue.identifier
                if dialogue.answer:
                    answer = dialogue.answer
                elif not dialogue.failure:
                    selected, params = dialogue.calls[-1]
            elif not requested and tool in inventory:
                requested = True
                selected = tool
            data = "".join(
                f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
                for event in _events(request["model"], selected, params, identifier, answer)
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    command = [
        client,
        "--print",
        "--verbose",
        "--output-format",
        "stream-json",
        "--no-session-persistence",
        "--no-chrome",
        "--model",
        "sonnet",
        "--system-prompt",
        "Run the synthetic local verification.",
        "--tools",
        "",
        "--permission-mode",
        "dontAsk",
        "--max-turns",
        "32" if dialogue else "2",
    ]
    if dialogue:
        command.extend(["--allowedTools", *[PREFIX + name for name in ALLOWED]])
    elif tool and not deny:
        command.extend(["--allowedTools", PREFIX + tool])
    command.extend(["--", prompt])
    with ModelServer(("127.0.0.1", 0), Model) as server:
        local = f"http://127.0.0.1:{server.server_port}"
        environment = dict(
            {
                key: value
                for key, value in env.items()
                if not key.upper().startswith(("ANTHROPIC_", "CLAUDE_CODE_", "OTEL_"))
            },
            ANTHROPIC_BASE_URL=local,
            ANTHROPIC_API_KEY=session_key,
            ENABLE_TOOL_SEARCH="false",
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
            DISABLE_AUTOUPDATER="1",
            HTTP_PROXY=local,
            HTTPS_PROXY=local,
            ALL_PROXY=local,
            NO_PROXY="127.0.0.1,localhost",
        )
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            response = subprocess.run(
                command,
                env=environment,
                cwd=root,
                capture_output=True,
                timeout=360 if dialogue else 90,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise AssertionError("Claude Code failed to start or timed out.") from None
        finally:
            server.shutdown()
            thread.join()
    if response.returncode or not visited or server.failed:
        raise AssertionError("Claude Code did not complete the isolated session.")
    if skill and not expanded:
        raise AssertionError("Claude Code did not expand the installed /bisim skill.")
    if dialogue:
        final = json.loads(response.stdout.splitlines()[-1])
        return inventory, dialogue.verify(final.get("result"))
    if not tool:
        return inventory, {}
    if not requested:
        return inventory, {"error": "unavailable"}
    if len(results) != 1:
        raise AssertionError("Expected exactly one tool response in the next model turn.")
    if deny:
        denied = any(
            json.loads(line).get("subtype") == "permission_denied"
            for line in response.stdout.splitlines()
        )
        if not denied or not results[0].get("is_error"):
            raise AssertionError("Claude Code failed to enforce the client-side denial.")
        return inventory, {"error": "permission_denied"}
    return inventory, _evidence(results[0])
