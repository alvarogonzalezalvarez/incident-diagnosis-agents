"""The simulated site, and the description of it that every agent reads."""

from functools import cache
from pathlib import Path

ROOT = Path(__file__).parents[2]

# Every case covers the same hours of one day, in minutes since midnight.
START = 10 * 60
END = 13 * 60
STEP = 10  # minutes between two lines of metrics

CALLS = {
    "cdn": ("load_balancer",),
    "load_balancer": ("web",),
    "web": ("catalog", "search", "checkout"),
    "catalog": ("cache", "database"),
    "search": (),
    "checkout": ("database", "queue", "payment_provider"),
    "cache": (),
    "database": (),
    "queue": (),
    "payment_provider": (),
}

# Requests per second that each component supports. Nobody publishes that of the third party.
CAPACITY = {
    "cdn": 9000,
    "load_balancer": 4000,
    "web": 3000,
    "catalog": 2400,
    "search": 900,
    "checkout": 400,
    "cache": 8000,
    "database": 2000,
    "queue": 600,
}

MAX_ERROR_PERCENT = 1.0
MAX_P95_MS = 800


def clock(minute: int) -> str:
    """`10:05` today, or `D-3 10:05` three days ago."""
    days, rest = divmod(minute, 24 * 60)
    time = f"{rest // 60:02}:{rest % 60:02}"
    return f"D{days} {time}" if days else time


@cache
def protocol_rules() -> str:
    """Section 3 of the protocol, whole. It is read from there so that no copy can differ."""
    protocol = (ROOT / "docs" / "experiment.md").read_text()
    start = protocol.index("## 3. Task and answer")
    return protocol[start : protocol.index("\n## 4. ", start)].strip()


@cache
def description() -> str:
    calls = "\n".join(
        f"- `{caller}` calls {', '.join(f'`{called}`' for called in targets)}."
        for caller, targets in CALLS.items()
        if targets
    )
    capacity = "\n".join(f"- `{name}`: {rps} requests/s" for name, rps in CAPACITY.items())
    return f"""\
# The site

An online shop with a lot of traffic. Users reach `cdn` first.

{calls}

`cache`, `database` and `queue` store data. `payment_provider` is a third party.

Capacity of each component:

{capacity}

Objectives, measured at `web`: at most {MAX_ERROR_PERCENT:g}% of errors, and a p95 latency of at \
most {MAX_P95_MS} ms.

The data covers today from {clock(START)} to {clock(END)}, and it is now {clock(END)}. `D-3` means \
three days ago. In the metrics, `connections` is the used part of the connection limit of that \
component, and `disk` is the used part of its storage.

{protocol_rules()}
"""
