"""Bounded newline-delimited MCP over a local, single-client pipe."""

import json
import re

import mcp_types as wire
from pydantic import ValidationError

from . import __version__
from .bridge import TOOLS, inventory, invoke
from .connections import Access
from .registry import RegistryError
from .source import ConfigurationError

MODERN = "2026-07-28"
HANDSHAKES = ("2025-11-25", "2025-06-18")
VERSIONS = (MODERN, *HANDSHAKES)
PREFIX = "io.modelcontextprotocol/"
SERVER = {"name": "bisim", "version": __version__}
MAX_REQUEST = 65536
MAX_RESPONSE = 16384


def _error(task, code, message, **extra):
    return {"jsonrpc": "2.0", "id": task, "error": {"code": code, "message": message, **extra}}


def _version_error(task, version):
    data = {"supported": list(VERSIONS)}
    if isinstance(version, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", version):
        data["requested"] = version
    return _error(task, -32022, "Unsupported protocol version", data=data)


def _content(payload, *, failed=False):
    return wire.CallToolResult.model_validate(
        {
            "isError": failed,
            "content": [{"type": "text", "text": json.dumps(payload, allow_nan=False)}],
            "structuredContent": payload,
        }
    )


class Stdio:
    """Legacy clients initialize once. Modern calls carry their own metadata."""

    def __init__(self):
        self.version = None
        self.ready = False

    def reply(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, -32600, "Invalid request")
        if "id" not in message:
            if message.get("method") == "notifications/initialized" and self.version:
                self.ready = True
            return None
        try:
            request = wire.JSONRPCRequest.model_validate(message)
        except ValidationError:
            return _error(None, -32600, "Invalid request")
        task, method, params = request.id, request.method, request.params or {}
        if isinstance(task, str) and len(task) > 128:
            return _error(None, -32600, "Invalid request ID")
        try:
            self.check()
            meta = params.get("_meta", {})
            if not isinstance(meta, dict):
                return _error(task, -32602, "Invalid metadata")
            modern = PREFIX + "protocolVersion" in meta
            if not modern and any(
                PREFIX + key in meta for key in ("clientCapabilities", "clientInfo")
            ):
                return _error(task, -32602, "Missing protocol version")
            if modern:
                version = meta[PREFIX + "protocolVersion"]
                if version != MODERN:
                    return _version_error(task, version)
                if not isinstance(meta.get(PREFIX + "clientCapabilities"), dict):
                    return _error(task, -32602, "Missing client capabilities")
                if method == "initialize":
                    return _error(task, -32600, "Use server/discover")
            elif method == "initialize":
                version = params.get("protocolVersion")
                if version not in HANDSHAKES:
                    return _version_error(task, version)
                if self.version:
                    return _error(task, -32600, "Already initialized")
                wire.InitializeRequest.model_validate({"method": method, "params": params})
                self.version = version
            elif not self.ready or method == "server/discover":
                return _error(task, -32002, "Initialize or supply request metadata")
            if method == "ping":
                body = {}
            else:
                result = self._dispatch(method, params)
                if result is None:
                    return _error(task, -32601, "Unsupported method")
                body = result.model_dump(by_alias=True, exclude_none=True, exclude_unset=not modern)
            if modern:
                body["_meta"] = {PREFIX + "serverInfo": SERVER}
            return {"jsonrpc": "2.0", "id": task, "result": body}
        except ConfigurationError:
            return _error(task, -32001, "Project access denied")
        except (ValueError, TypeError):
            return _error(task, -32602, "Invalid request parameters")
        except Exception:  # noqa: BLE001 - never include exception details on the wire
            return _error(task, -32603, "Server unavailable")

    def _dispatch(self, method, params):
        if method == "initialize":
            return wire.InitializeResult.model_validate(
                {
                    "protocolVersion": self.version,
                    "serverInfo": SERVER,
                    "capabilities": {"tools": {}},
                }
            )
        if method == "server/discover":
            return wire.DiscoverResult.model_validate(
                {"supportedVersions": list(VERSIONS), "capabilities": {"tools": {}}}
            )
        if method == "tools/list":
            return wire.ListToolsResult.model_validate({"tools": self.inventory()})
        if method != "tools/call":
            return None
        call = wire.CallToolRequest.model_validate({"method": method, "params": params}).params
        if set(params) - {"_meta", "arguments", "name"}:
            raise ValueError
        try:
            return _content(self.invoke(call.name, call.arguments or {}))
        except (ConfigurationError, RegistryError) as exc:
            return _content({"error": str(exc)}, failed=True)


class Protocol(Stdio):
    """The long-lived comparison grant never gains repair operations."""

    def __init__(self, access: Access):
        super().__init__()
        self.access = access

    def check(self):
        self.access.check()

    def inventory(self):
        return inventory(self.access)

    def invoke(self, name, arguments):
        if name not in TOOLS:
            raise ValueError
        payload = invoke(self.access, name, arguments)
        self.check()
        return payload


def _unique(items):
    record = dict(items)
    if len(items) != len(record):
        raise ValueError
    return record


def _invalid(value):
    raise ValueError


def serve(protocol: Stdio, source, sink):
    """Drain oversized frames and never include parser diagnostics or raw inputs."""
    while line := source.readline(MAX_REQUEST + 1):
        if len(line) > MAX_REQUEST:
            while line and not line.endswith(b"\n"):
                line = source.readline(MAX_REQUEST + 1)
            reply = _error(None, -32600, "Request too large")
        else:
            try:
                message = json.loads(
                    line.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid
                )
                reply = protocol.reply(message)
            except (ValueError, RecursionError):
                reply = _error(None, -32700, "Invalid JSON")
        if reply is None:
            continue
        encoded = json.dumps(reply, allow_nan=False, separators=(",", ":")).encode()
        if len(encoded) > MAX_RESPONSE:
            encoded = json.dumps(_error(reply["id"], -32603, "Reply too large")).encode()
        sink.write(encoded + b"\n")
        sink.flush()
