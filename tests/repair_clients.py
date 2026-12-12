"""Exercise a project harness handoff through real clients with loopback model fixtures."""

import json
import os
import secrets
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from live_claude import _events
from live_dialogue import ModelServer

ROOT = Path(__file__).resolve().parents[1]
_TASK = "Propose the complete replacement file as a JSON object with one string field content."


def _client(provider, home, port, token):
    binary = shutil.which(provider)
    if not binary:
        raise AssertionError("Install the native client to run this acceptance test.")
    local = f"http://127.0.0.1:{port}"
    profile = home / "profile"
    profile.mkdir()
    env = {name: os.environ[name] for name in ("SystemRoot", "PATHEXT") if name in os.environ}
    env.update(
        PATH=os.pathsep.join(folder for folder in os.get_exec_path() if Path(folder).is_absolute()),
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home),
        LOCALAPPDATA=str(home),
        TMP=str(home),
        TEMP=str(home),
        TMPDIR=str(home),
        HTTP_PROXY=local,
        HTTPS_PROXY=local,
        ALL_PROXY=local,
        NO_PROXY="127.0.0.1,localhost",
    )
    if provider == "codex":
        env.update(CODEX_HOME=str(profile), SYNTHETIC_TURN=token)
        (profile / "config.toml").write_text(
            f"""model_provider = "repair"
model = "gpt-5.2"
approval_policy = "never"
sandbox_mode = "read-only"
web_search = "disabled"
check_for_update_on_startup = false
[model_providers.repair]
name = "Local synthetic fixture"
base_url = "{local}/v1"
env_key = "SYNTHETIC_TURN"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
[analytics]
enabled = false
[features]
shell_tool = false
shell_snapshot = false
""",
            encoding="utf-8",
        )
        return [binary, "exec", "--ephemeral", "--skip-git-repo-check", "--json", "-"], env
    env.update(
        CLAUDE_CONFIG_DIR=str(profile),
        ANTHROPIC_BASE_URL=local,
        ANTHROPIC_API_KEY=token,
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        DISABLE_AUTOUPDATER="1",
        ENABLE_TOOL_SEARCH="false",
    )
    return [
        binary,
        "--print",
        "--bare",
        "--restricted",
        "--verbose",
        "--output-format",
        "stream-json",
        "--permission-mode",
        "dontAsk",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--tools",
        "",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--no-chrome",
        "--max-turns",
        "1",
        "--model",
        "claude-sonnet-4-6",
        "--system-prompt",
        _TASK,
    ], env


def _responses(answer):
    item = {
        "type": "message",
        "id": "msg_checkout",
        "role": "assistant",
        "content": [{"type": "output_text", "text": answer}],
    }
    yield {"type": "response.output_item.done", "item": item}
    response = {"id": "fixture", "status": "completed", "output": [item]}
    yield {"type": "response.completed", "response": response}


def _turn(provider, context, content):
    """Only a synthetic fixture answers the installed CLI. Keep account state out."""
    if provider not in ("codex", "claude") or context["provider"] != provider:
        raise AssertionError("Unexpected client for this handoff.")
    prompt = _TASK + "\n" + json.dumps(context)
    token = secrets.token_hex(32)
    answer = json.dumps({"content": content})
    codex = provider == "codex"
    visited = False

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            nonlocal visited
            route = "/v1/responses" if codex else "/v1/messages"
            credential = self.headers.get("Authorization" if codex else "x-api-key")
            if (
                self.path.partition("?")[0] != route
                or credential != ("Bearer " if codex else "") + token
                or visited
            ):
                self.send_error(403)
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            message = request["input" if codex else "messages"][-1]
            blocks = message["content"]
            texts = [blocks] if isinstance(blocks, str) else [block.get("text") for block in blocks]
            if message["role"] != "user" or prompt not in texts:
                self.send_error(400)
                return
            visited = True
            events = (
                _responses(answer) if codex else _events(request["model"], None, {}, answer=answer)
            )
            data = "".join(
                f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with TemporaryDirectory() as home, ModelServer(("127.0.0.1", 0), Model) as server:
        args, env = _client(provider, Path(home), server.server_port, token)
        work = Path(home) / "empty"
        work.mkdir()
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            result = subprocess.run(
                args,
                check=False,
                input=prompt.encode(),
                env=env,
                cwd=work,
                capture_output=True,
                timeout=90,
            )
        finally:
            server.shutdown()
            thread.join()
        if result.returncode or server.failed or not visited:
            raise AssertionError("The isolated client did not complete the local handoff.")
    events = [json.loads(line) for line in result.stdout.splitlines()]
    final = events[-1]
    if codex and final["type"] == "turn.completed":
        messages = [
            event["item"]["text"]
            for event in events
            if event["type"] == "item.completed" and event["item"]["type"] == "agent_message"
        ]
    elif not codex and final["type"] == "result" and final["subtype"] == "success":
        messages = [final["result"]]
    else:
        raise AssertionError("Missing final client event.")
    if messages != [answer]:
        raise AssertionError("Expected the exact scripted replacement.")
    return json.loads(messages[0])["content"]


def _proposal(command, data=None):
    if not os.environ.get("BISIM_STATE_HOME"):
        raise AssertionError("Use the test project's temporary state directory.")
    result = subprocess.run(
        [sys.executable, "-m", "bisim", *command],
        check=False,
        cwd=ROOT,
        input=data or b"",
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise AssertionError("The proposal command rejected the test handoff.")
    return json.loads(result.stdout)


def submit(provider: str, root: Path, run_id: str, flow: str, attempt: str, content: str) -> None:
    """Exercise both CLI operations in the same private project as the authorizing viewer."""
    command = ["--project", str(root), "proposal", run_id, flow, attempt, "--json"]
    context = _proposal(command)
    if (
        context.keys() != {"schema_version", "provider", "file", "source", "failure"}
        or context["schema_version"] != 1
        or context["failure"]["flow"] != flow
        or not context["source"]
    ):
        raise AssertionError("Unexpected proposal disclosure.")
    replacement = _turn(provider, context, content)
    if not replacement.endswith("\n"):
        replacement += "\n"
    receipt = _proposal([*command, "--submit"], replacement.encode())
    if receipt != {"schema_version": 1, "submitted": True}:
        raise AssertionError("Missing submission receipt.")
