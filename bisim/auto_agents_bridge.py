"""Single-use stdio MCP bridge. Only the isolated shell accepts agent commands."""

import json
import re
import subprocess
import sys
from pathlib import Path
from threading import Timer

TOOL = {
    "name": "workspace",
    "description": (
        "Run a POSIX shell script in your private, offline workspace. "
        "Files persist across calls. Use find, grep, sed, diff, Python, and shell heredocs. "
        "No credentials, network, or host access. Limit output to 32 KiB."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {"script": {"type": "string", "maxLength": 65536}},
        "required": ["script"],
        "additionalProperties": False,
    },
}


def shell(config, script):
    # No shell on the host. The container and executable are both controller-bound.
    command = [
        *config["docker"],
        "exec",
        "-i",
        "-u",
        "65534:65534",
        config["container"],
        "/usr/bin/timeout",
        "-k",
        "1",
        "20",
        "/bin/sh",
        "-s",
    ]
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as proc:
        timer = Timer(25, proc.kill)
        timer.start()
        try:
            proc.stdin.write(script.encode())
            proc.stdin.close()
            raw = proc.stdout.read(32769)
            if len(raw) > 32768:
                return "Output limit exceeded. Narrow the command.", True
            code = proc.wait()
            output = raw.decode("utf-8")
            if (
                re.search(config["deny"], output)
                or any(marker in output.casefold() for marker in config["markers"])
                or "\x00" in output
            ):
                return "Response withheld by disclosure policy.", True
            return f"Exit {code}\n{output}", code != 0
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def serve(directory):
    config = json.loads((directory / "bridge.json").read_bytes())
    for _ in range(150):
        raw = sys.stdin.buffer.readline(2**19)
        if not raw.endswith(b"\n"):
            return
        request = json.loads(raw)
        if "id" not in request:
            continue
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        params = request.get("params", {})
        method = request.get("method")
        if method == "initialize":
            reply["result"] = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bisim", "version": "0.7"},
            }
        elif method == "tools/list":
            reply["result"] = {"tools": [TOOL]}
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/call" and params.get("name") == TOOL["name"]:
            args = params.get("arguments")
            text, error = "Invalid workspace request.", True
            if (
                isinstance(args, dict)
                and args.keys() == {"script"}
                and isinstance(args["script"], str)
                and 0 < len(args["script"].encode()) <= 65536
            ):
                # Atomic counter across client reconnects. Never store scripts or output.
                for index in range(100):
                    try:
                        (directory / f"call-{index}").touch(exist_ok=False)
                    except FileExistsError:
                        continue
                    try:
                        text, error = shell(config, args["script"])
                    except (UnicodeError, OSError, subprocess.SubprocessError):
                        text, error = "Workspace command unavailable.", True
                    break
                else:
                    text, error = "Workspace call budget exhausted.", True
            reply["result"] = {"content": [{"type": "text", "text": text}], "isError": error}
        else:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    serve(Path(sys.argv[1]))
