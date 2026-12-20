"""Exercise an installed Codex App Server in a disposable project.

A loopback Responses fixture verifies native skill expansion, individual
approvals and multi-step conversations. Direct requests use the App Server's
MCP interface. No account, remote model, or persistent thread is needed.
"""

import json
import shutil
import subprocess
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread

from live_dialogue import Dialogue, ModelServer


def _reply(result: dict) -> dict:
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for block in result.get("content", []):
        try:
            value = json.loads(block.get("text", ""))
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    if result.get("isError"):
        return {"error": "tool_error"}
    raise AssertionError("Missing structured Codex tool response.")


def _exercise(child, root, tool, arguments, skill_path, deny, dialogue, server_name="bisim"):
    messages = Queue()

    def read():
        for line in child.stdout:
            messages.put(line)
        messages.put(None)

    Thread(target=read, daemon=True).start()
    deadline = time.monotonic() + (360 if dialogue else 75)

    def receive():
        try:
            line = messages.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise AssertionError("Codex App Server timed out.") from None
        if line is None:
            raise AssertionError("Codex App Server closed unexpectedly.")
        return json.loads(line)

    def send(**message):
        child.stdin.write(json.dumps(message) + "\n")
        child.stdin.flush()

    def request(index, method, **params):
        send(id=index, method=method, params=params)
        while True:
            event = receive()
            if "method" in event:
                if "id" in event:
                    raise AssertionError("Unexpected Codex approval request.")
                continue
            if event.get("id") == index:
                if "error" in event:
                    raise AssertionError(f"Codex rejected {method}.")
                return event["result"]

    request(
        1,
        "initialize",
        clientInfo={"name": "bisim-test", "version": "1"},
        capabilities={"experimentalApi": True},
    )
    send(method="initialized", params={})
    if skill_path:
        listing = request(2, "skills/list", cwds=[str(root)], forceReload=True)
        if not any(
            entry["name"] == "bisim"
            and entry["enabled"]
            and entry["scope"] == "repo"
            and Path(entry["path"]).resolve() == skill_path
            for group in listing["data"]
            for entry in group["skills"]
        ):
            raise AssertionError("Codex did not discover the enabled project skill.")
    thread = request(
        3,
        "thread/start",
        cwd=str(root),
        ephemeral=True,
        approvalPolicy="on-request",
        sandbox="read-only",
    )
    if thread["modelProvider"] != "fixture":
        raise AssertionError("Refusing to use any other model provider.")
    tid = thread["thread"]["id"]
    status = request(4, "mcpServerStatus/list", threadId=tid, serverName=server_name)
    inventory = {
        name
        for server in status["data"]
        if server["name"] == server_name
        for name in server["tools"]
    }
    if tool and tool not in inventory:
        return inventory, {"error": "unavailable"}
    if not skill_path and not deny and not dialogue:
        if not tool:
            return inventory, {}
        result = request(
            5,
            "mcpServer/tool/call",
            threadId=tid,
            server=server_name,
            tool=tool,
            arguments=arguments,
        )
        return inventory, _reply(result)

    prompt = "Compare the wholesale checkout flow and explain the first difference."
    inputs = []
    if skill_path:
        prompt = "$bisim " + prompt
        inputs.append({"type": "skill", "name": "bisim", "path": str(skill_path)})
    inputs.append({"type": "text", "text": prompt})
    request(6, "turn/start", threadId=tid, input=inputs)
    decision = False
    calls = []
    answer = None
    while True:
        event = receive()
        method, params = event["method"], event["params"]
        if "id" in event:
            meta = params.get("_meta", {})
            if dialogue and len(dialogue.calls) > len(calls):
                tool, arguments = dialogue.calls[len(calls)]
            if not (
                method == "mcpServer/elicitation/request"
                and params["serverName"] == "bisim"
                and params["threadId"] == tid
                and meta.get("codex_approval_kind") == "mcp_tool_call"
                and meta.get("tool_params") == arguments
                and f'"{tool}"' in params["message"]
                and not decision
            ):
                raise AssertionError("Unexpected Codex approval request.")
            decision = True
            send(
                id=event["id"],
                result={"action": "decline" if deny else "accept", "content": None if deny else {}},
            )
        elif method == "item/completed" and params["item"]["type"] == "mcpToolCall":
            calls.append(params["item"])
            if dialogue:
                decision = False
        elif method == "item/completed" and params["item"]["type"] == "agentMessage":
            answer = params["item"]["text"]
        elif method == "turn/completed":
            if params["turn"]["status"] != "completed":
                raise AssertionError("Codex did not complete the scripted turn.")
            break
    if dialogue:
        if [(call["tool"], call["arguments"]) for call in calls] != dialogue.calls:
            raise AssertionError("Unexpected native tool sequence.")
        return inventory, dialogue.verify(answer)
    if tool is None:
        return inventory, {}
    if len(calls) != 1 or calls[0]["tool"] != tool or calls[0]["arguments"] != arguments:
        raise AssertionError("Expected one matching Codex tool call.")
    if deny:
        if not decision or calls[0]["result"] or calls[0]["status"] != "failed":
            raise AssertionError("Codex did not enforce the permission denial.")
        return inventory, {"error": "permission_denied"}
    if not calls[0]["result"]:
        raise AssertionError("Codex did not deliver a tool response.")
    return inventory, _reply(calls[0]["result"])


def session(
    root: Path,
    env: dict,
    tool: str | None,
    arguments: dict,
    *,
    skill: bool = False,
    deny: bool = False,
    dialogue: Dialogue | None = None,
    proposal: tuple[str, str, str] | None = None,
) -> tuple[set[str], dict]:
    """Start one fresh client and return its Bisim inventory and result."""
    if not env.get("HOME") or Path(env["HOME"]).resolve() == Path.home():
        raise AssertionError("Use an isolated Codex home.")
    executable = shutil.which("codex", path=env["PATH"])
    if not executable:
        raise AssertionError("Install Codex CLI to run this test.")
    skill_path = root / ".agents" / "skills" / "bisim" / "SKILL.md" if skill else None
    expected = skill_path.read_text(encoding="utf-8").strip() if skill else ""
    expanded = requested = False

    class Responses(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # No logs from prompts or client metadata.

        def do_POST(self):
            nonlocal expanded, requested
            if self.path != "/v1/responses":
                self.send_error(404)
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            previous = None
            for item in request["input"]:
                if (
                    dialogue
                    and item.get("type") == "function_call_output"
                    and item.get("call_id") == dialogue.identifier
                ):
                    output = item["output"]
                    # App Server can prefix tool text with timing metadata.
                    if isinstance(output, str) and output.startswith("Wall time:"):
                        output = output.partition("\nOutput:\n")[2]
                    previous = (
                        json.loads(output)
                        if isinstance(output, str)
                        else _reply({"content": output})
                    )
                for block in item.get("content", []):
                    if expected and expected in block.get("text", "").replace("\r\n", "\n"):
                        expanded = True
            events = []
            selected, params, identifier = tool, arguments, "checkout"
            if dialogue:
                dialogue.advance(previous)
                identifier = dialogue.identifier
                if dialogue.answer:
                    item = {
                        "type": "message",
                        "id": "msg_checkout",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": dialogue.answer}],
                    }
                    events.append({"type": "response.output_item.done", "item": item})
                elif not dialogue.failure:
                    selected, params = dialogue.calls[-1]
            if selected and (dialogue or not requested):
                requested = True
                call = {
                    "type": "function_call",
                    "name": selected,
                    "namespace": "mcp__bisim",
                    "id": "fc_" + identifier,
                    "call_id": identifier,
                    "arguments": json.dumps(params),
                }
                events.append({"type": "response.output_item.done", "item": call})
            response = {"id": "fixture", "status": "completed", "output": []}
            events.append({"type": "response.completed", "response": response})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

    with ModelServer(("127.0.0.1", 0), Responses) as server:
        local = f"http://127.0.0.1:{server.server_port}"
        profile = TemporaryDirectory(dir=env["HOME"])
        config = Path(profile.name) / "config.toml"
        config.write_text(
            f"""model_provider = "fixture"
model = "gpt-5.2"
check_for_update_on_startup = false

[model_providers.fixture]
name = "Local test"
base_url = "{local}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0

[analytics]
enabled = false

[projects.{json.dumps(str(root), ensure_ascii=False)}]
trust_level = "trusted"
""",
            encoding="utf-8",
        )
        environment = dict(
            env,
            CODEX_HOME=profile.name,
            HTTP_PROXY=local,
            HTTPS_PROXY=local,
            ALL_PROXY=local,
            NO_PROXY="127.0.0.1,localhost",
        )
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            command = [executable, "app-server"]
            server_name = "bisim"
            if proposal:
                from bisim.session import proposal_config

                server_name = "bisim_repair"
                command.extend(["-c", proposal_config(root, *proposal)])
            with subprocess.Popen(
                command,
                env=environment,
                cwd=root,
                text=True,
                encoding="utf-8",
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as child:
                try:
                    inventory, result = _exercise(
                        child, root, tool, arguments, skill_path, deny, dialogue, server_name
                    )
                finally:
                    child.stdin.close()
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        child.kill()
        finally:
            server.shutdown()
            thread.join()
            # Windows can retain a directory handle briefly after the client exits.
            for _ in range(50):
                try:
                    profile.cleanup()
                    break
                except PermissionError:
                    time.sleep(0.1)
            else:
                raise AssertionError("Codex did not release the disposable profile.")
    if server.failed:
        raise AssertionError("The local Codex test endpoint failed.")
    if skill and not expanded:
        raise AssertionError("Codex did not expand the installed $bisim skill.")
    return inventory, result
