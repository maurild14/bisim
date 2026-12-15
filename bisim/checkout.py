"""Bundled checkout/v1 compatibility profile. Keep historical decisions pinned."""

DEFAULT_STORE = "examples/store"
FLASK_STORE = "examples/python-store"
CONTRACT = "checkout/v1"
STEPS = ["select_customer", "review", "back", "review", "save", "confirm"]

FLOWS = ("wholesale", "retail")

_TOTALS = {"wholesale": 9000, "retail": 10000}
_ISSUES = {
    "ambiguous",
    "unavailable",
    "missing_reader",
    "invalid_evidence",
    "timeout",
    "cancelled",
}
_MANDATORY = ("review", "confirmation", "orders")
_CURRENCY = "USD"
_SKU = "SKU-01"
_TRACE_STEPS = ("select_customer", "review_initial", "back", "review", "save", "confirm")

# Only these pilot adapters are supported. Never pass repository config,
# credentials, install hooks, archives, or symlinks into a runtime.
_SHARED = {"lib/catalog.js", "lib/checkout.js", "lib/orders.js"}
_LAYOUTS = {
    "pages": _SHARED | {"pages/index.js", "pages/api/orders.js"},
    "app": _SHARED | {"app/layout.js", "app/page.js", "app/api/orders/route.js"},
    "flask": {"checkout.py", "templates/checkout.html"},
}
_ALLOWED_FILES = frozenset().union(*_LAYOUTS.values())
_LIMIT = 256 * 1024

SAVE_ACTIONS = {"pages": "Save", "app": "Confirm purchase", "flask": "Place order"}


def descriptor(snapshot, reader):
    flask = snapshot.router == "flask"
    framework = "Flask" if flask else "Next.js"
    start = "python3 -I -B checkout.py" if flask else "next dev --webpack"
    return {
        "revision": snapshot.revision,
        "router": snapshot.router,
        "sha256": snapshot.digest,
        "reader": "sqlite" if reader else None,
        "actions": {"review": "Review order", "back": "Back", "save": snapshot.save_action},
        "lifecycle": {
            "prepare": f"copy verified source into the isolated {framework} runtime",
            "start": f"{start} on loopback",
            "ready": "HTTP GET / succeeds",
            "reset": "fresh SQLite volume",
            "stop": "remove both containers and the volume",
        },
    }
