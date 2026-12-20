"""One lifecycle reducer for the local SQLite store and the managed PostgreSQL plane."""

from .repo_store import require

ALLOWED = {
    None: {"queued"},
    "queued": {"queued", "running", "waiting", "stopped"},
    "running": {"running", "queued", "waiting", "completed", "stopped"},
    "waiting": {"waiting", "queued", "stopped"},
    "completed": {"completed", "queued", "waiting"},
    "stopped": set(),
}
# Every automatic job state, as its shared lifecycle and its finding.
LIFECYCLE = {
    "queued": ("queued", None),
    "running": ("running", None),
    "blocked": ("waiting", "missing"),
    "disputed": ("waiting", "unstable"),
    "difference": ("completed", "different"),
    "matched": ("completed", "match"),
    "verified": ("completed", "match"),
    "inspected": ("completed", None),
    "cancelled": ("stopped", None),
    "expired": ("stopped", None),
}


def advance(prior, following):
    require(prior in ALLOWED and following in ALLOWED[prior], "invalid_transition")
    return following


def advance_local(prior, following):
    """The same decision for the finer local states."""
    require(following in LIFECYCLE and (prior is None or prior in LIFECYCLE), "invalid_transition")
    advance(prior and LIFECYCLE[prior][0], LIFECYCLE[following][0])


def replay(rows):
    """Fold an ordered history without effects. A gap or an illegal step is refused."""
    state = None
    for expected, (seq, following) in enumerate(rows, 1):
        require(seq == expected, "history_gap")
        state = advance(state, following)
    return state
