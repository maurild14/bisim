"""Two tools in a single authorized Codex session. No persistent client grant."""

import re

from pydantic import Field

from .bridge import Empty
from .coordinator import FLOWS
from .project import private_directory
from .protocol import Stdio
from .registry import Registry
from .repair import _find, _history, _require, handoff


class Replacement(Empty):
    content: str = Field(min_length=1, max_length=32768)


_TOOLS = {
    "read_repair": (Empty, "Read the authorized synthetic checkout file and failure."),
    "submit_repair": (
        Replacement,
        "Submit the complete replacement source for isolated checks. Does not apply changes.",
    ),
}


class ProposalTools(Stdio):
    def __init__(self, root, run, flow, key):
        super().__init__()
        _require(flow in FLOWS and all(re.fullmatch(r"[a-f0-9]{32}", x) for x in (run, key)))
        self.root = root
        self.registry = Registry(private_directory(root, create=False))
        self.scope = (run, flow)
        self.key = key

    def check(self):
        with _history(self.registry, self.scope) as (_, attempts, _, _, _):
            item = _find(attempts, self.key)
            _require(item["provider"] == "codex" and item["launch"])
            _require(item["state"] not in {"stopped", "discarded"})

    def inventory(self):
        return [
            {
                "name": name,
                "description": description,
                "inputSchema": model.model_json_schema(),
                "annotations": {
                    "readOnlyHint": name == "read_repair",
                    "destructiveHint": False,
                    "openWorldHint": False,
                },
            }
            for name, (model, description) in _TOOLS.items()
        ]

    def invoke(self, name, arguments):
        if name not in _TOOLS:
            raise ValueError
        inputs = _TOOLS[name][0].model_validate(arguments)
        content = None
        if name == "submit_repair":
            content = inputs.content.replace("\r\n", "\n")
            if not content.endswith("\n"):
                content += "\n"
        return handoff(self.root, self.registry, self.scope, self.key, content)
