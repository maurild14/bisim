"""Plan simple static-site interactions. Only the independent observer runs a browser."""

import os
import re
from html.parser import HTMLParser

from . import inventory
from .repo_store import require

# Permit ordinary text only. Locator strings are data, never selector expressions.
_NAME = re.compile(r"[\w][\w .,+!?()'-]{0,79}")
_LINK = re.compile(r"/?(?:[\w-]+/)*[\w-]+\.html")
_STORAGE = re.compile(
    r"\b(?:localStorage|sessionStorage|indexedDB|fetch|XMLHttpRequest|WebSocket|sendBeacon)\b|document\.cookie"
)


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.buttons = []
        self.links = []
        self.reads = []
        self.active = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"base", "form", "iframe", "object", "embed"}:
            require(False, "review_browser_scope")
        if "hidden" in attrs or "disabled" in attrs or attrs.get("aria-hidden") == "true":
            return
        handle = attrs.get("data-testid") or ""
        role = attrs.get("role") or {"main": "main", "output": "status"}.get(tag)
        label = attrs.get("aria-label") or ""
        selector = None
        if _NAME.fullmatch(handle):
            selector = {"handle": handle}
        elif role in {"status", "main", "alert"} and (not label or _NAME.fullmatch(label)):
            selector = {"role": role, "name": label}
        if tag in ("button", "a") or re.fullmatch("h[1-6]", tag):
            self.active = (tag, attrs, selector, [])
        elif selector and tag not in ("input", "textarea", "script", "style"):
            priority = 0 if role in {"status", "alert"} else 2 if role == "main" else 1
            self.reads.append((priority, selector))

    def handle_data(self, data):
        if self.active:
            self.active[3].append(data)

    def handle_endtag(self, tag):
        if not self.active or tag != self.active[0]:
            return
        _, attrs, selector, chunks = self.active
        self.active = None
        if not selector:
            name = attrs.get("aria-label") or " ".join("".join(chunks).split())
            if not _NAME.fullmatch(name):
                return
            role = {"button": "button", "a": "link"}.get(tag, "heading")
            selector = {"role": role, "name": name}
        if tag == "button":
            self.buttons.append(selector)
        elif tag == "a":
            href = (attrs.get("href") or "").removeprefix("./")
            if _LINK.fullmatch(href) and not attrs.get("target"):
                self.links.append((href.removeprefix("/"), selector))
        else:
            self.reads.append((3, selector))

    def read(self):
        require(self.reads, "review_browser_locator")
        locator = min(self.reads, key=lambda pair: pair[0])[1]
        require(sum(other == locator for _, other in self.reads) == 1, "ambiguous_browser_locator")
        return {"action": "read", **locator}


def _document(root, path):
    try:
        text = inventory._read(root / path).decode("utf-8-sig")
        require(not _STORAGE.search(text), "review_browser_storage")
        page = _Page()
        page.feed(text)
        page.close()
        return page
    except (UnicodeError, OSError, AssertionError):
        require(False, "review_browser_document")


def _flows(root, names):
    page = _document(root, "index.html")
    read = page.read()
    if page.buttons:
        button = page.buttons[0]
        require(page.buttons.count(button) == 1, "ambiguous_browser_locator")
        click = {"action": "click", **button}
        return [[read], [click, read], [click, click, read]]
    for name, link in page.links:
        if name in names and name != "index.html":
            require(sum(other == link for _, other in page.links) == 1, "ambiguous_browser_locator")
            other = _document(root, name).read()
            click = {"action": "click", **link}
            # Hold the response shape constant so an extra read alone cannot prove an effect.
            return [[read], [click, other], [click, {"action": "back"}, read]]
    require(False, "review_browser_interaction")


def frontend(ws, paths, profile, details):
    """Return None for other adapters. Browser observations cover UI text only."""
    from .repo_probes import _KINDS, _case

    inputs = ws["inputs"]
    names = {side: {f["path"] for f in info["files"]} for side, info in inputs.items()}
    if "index.html" not in names["source"] or profile["source"].get("start"):
        return None
    require(ws["target"]["data"] == "retain", "review_database_binding")
    for side, info in inputs.items():
        env = profile[side]
        require(
            not details[side].get("stores") and not env.get("readers"), "review_browser_storage"
        )
        if side == "target" and env.get("start"):
            continue
        require("index.html" in names[side], "review_browser_entrypoint")
        require(not any(f["role"] == "manifest" for f in info["files"]), "review_browser_build")
        scripts = [f for f in info["files"] if f["path"].endswith((".js", ".mjs", ".html"))]
        require(
            len(scripts) <= 64 and sum(f["size"] for f in scripts) <= inventory.TOTAL_BYTES,
            "review_browser_scope",
        )
        for file in scripts:
            require(file["size"] <= inventory.FILE_BYTES, "review_browser_document")
            raw = inventory._read(paths[side] / file["path"])
            require(not _STORAGE.search(raw.decode("utf-8", "replace")), "review_browser_storage")
        env.update(
            root=".",
            invoke=[],
            start=["python3", "-I", "-m", "http.server", "{port}", "--bind", "127.0.0.1"],
            ready="/index.html",
            build=[],
            env={},
            port=None,
            image=os.getenv("BISIM_" + side.upper() + "_IMAGE")
            or os.getenv("BISIM_TOOLCHAIN_PYTHON", "")
            or env.get("image", ""),
        )
        details[side].update(
            language="html", architecture="frontend", entrypoint="index.html", root="."
        )
    if "target" not in inputs:
        target = profile["target"]
        require(target.get("invoke"), "review_browser_entrypoint")
        target.update(start=["env", "PORT={port}", *target["invoke"]], invoke=[], ready="/")
    actions = _flows(paths["source"], names["source"])
    cases = [
        _case("interface", kind, [{"channel": "browser", "path": "/", "body": flow}])
        for kind, flow in zip(_KINDS, actions, strict=True)
    ]
    return [{"schema": "operation/v3", "id": "interface", "cases": cases}]
