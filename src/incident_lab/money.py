"""Prices, costs and the ledger. Money is counted in whole nanodollars, so sums are exact."""

import fcntl
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

# Claude Haiku 5.5 on 2027-01-01: nanodollars per token, for prompts up to 100,000 tokens.
INPUT = 100
OUTPUT = 500
CACHE_WRITE = 125
CACHE_READ = 10
LONG_PROMPT = 100_000
LONG_PROMPT_FACTOR = 5

USD = 1_000_000_000
TOTAL = 10 * USD
# Section 8 of the protocol: 2.52 for B and C, and 6.12 for the held-out run. To be calculated
# again each time the ceilings change.
RESERVED = 2_520_000_000 + 6_120_000_000


def dollars(nanodollars: int) -> float:
    """Only to show an amount. Never calculate with the result."""
    return nanodollars / USD


@dataclass(frozen=True)
class Usage:
    input: int = 0
    output: int = 0
    cache_write: int = 0
    cache_read: int = 0

    @property
    def prompt(self) -> int:
        return self.input + self.cache_write + self.cache_read

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input + other.input,
            self.output + other.output,
            self.cache_write + other.cache_write,
            self.cache_read + other.cache_read,
        )


def cost(usage: Usage) -> int:
    """The cost of one response. Do not pass a sum: the price depends on the size of each prompt."""
    base = (
        usage.input * INPUT
        + usage.output * OUTPUT
        + usage.cache_write * CACHE_WRITE
        + usage.cache_read * CACHE_READ
    )
    return base * (LONG_PROMPT_FACTOR if usage.prompt > LONG_PROMPT else 1)


def worst_case(prompt: int, max_output: int) -> int:
    """The most a request can cost: nothing cached, and all the output that it may write."""
    return cost(Usage(cache_write=prompt, output=max_output))


class OverBudget(Exception):
    """A request does not fit in the money that is left. It was not sent."""


class LedgerBusy(Exception):
    """Another program is using the ledger."""


class Ledger:
    """A file with one line per event. A request is written, at its worst case, before it is sent.
    Its real cost replaces that when the response arrives. If it never does, the worst case stays.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("a+b")
        try:
            fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._file.close()
            raise LedgerBusy(f"{path} is in use by another program") from None
        self._amounts: list[int] = []
        self._load()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._file.close()

    def _load(self) -> None:
        self._file.seek(0)
        content = self._file.read()
        # A program that died while writing leaves a last line without its end. Dropping it is safe:
        # a request leaves only after its line is on disk, and a lost cost keeps its worst case.
        complete = content[: content.rfind(b"\n") + 1]
        if complete != content:
            self._file.truncate(len(complete))
        for text in complete.splitlines():
            event = json.loads(text)
            if "sent" in event:
                self._amounts.append(event["worst_case"])
            else:
                self._amounts[event["settled"]] = event["cost"]

    def _write(self, event: dict[str, Any]) -> None:
        self._file.write(json.dumps(event).encode() + b"\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    @property
    def spent(self) -> int:
        return sum(self._amounts)

    @property
    def spendable(self) -> int:
        """What is left outside the reserve."""
        return TOTAL - RESERVED - self.spent

    def reserve(self, amount: int, run: str = "") -> int:
        """Count a request before sending it. Returns its number."""
        if amount > self.spendable:
            raise OverBudget(f"{amount} nanodollars do not fit in the {self.spendable} left")
        number = len(self._amounts)
        self._write({"sent": number, "worst_case": amount, "run": run})
        self._amounts.append(amount)
        return number

    def settle(self, number: int, amount: int) -> None:
        self._write({"settled": number, "cost": amount})
        self._amounts[number] = amount
