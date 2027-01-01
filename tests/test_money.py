import os
import subprocess
import sys

import pytest

from incident_lab.money import (
    RESERVED,
    TOTAL,
    Ledger,
    LedgerBusy,
    OverBudget,
    Usage,
    cost,
    dollars,
    worst_case,
)


@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        # By hand, in dollars: tokens x price / 1,000,000.
        (Usage(input=10_000), "0.001000000"),  # x 0.10
        (Usage(output=10_000), "0.005000000"),  # x 0.50
        (Usage(cache_write=10_000), "0.001250000"),  # x 0.125
        (Usage(cache_read=10_000), "0.000100000"),  # x 0.01
        # 0.0000120 + 0.0004000 + 0.0003750 + 0.0000900
        (Usage(input=120, output=800, cache_write=3_000, cache_read=9_000), "0.000877000"),
    ],
)
def test_cost_from_usage(usage, expected):
    assert f"{dollars(cost(usage)):.9f}" == expected


def test_cost_over_100k_tokens_is_five_times_higher():
    # The prompt counts every input token, cache included. 100,000 is still the low price.
    at = Usage(input=1, cache_write=9_999, cache_read=90_000, output=10)
    over = Usage(input=2, cache_write=9_999, cache_read=90_000, output=10)
    assert cost(at) == 100 + 9_999 * 125 + 90_000 * 10 + 10 * 500
    assert cost(over) == 5 * (2 * 100 + 9_999 * 125 + 90_000 * 10 + 10 * 500)


def test_worst_case():
    # Everything at the price of a cache write, and all the output: 0.00125 + 0.002
    assert f"{dollars(worst_case(10_000, 4_000)):.9f}" == "0.003250000"
    assert worst_case(100_001, 1) == 5 * (100_001 * 125 + 500)


def test_ledger_counts_what_was_sent(tmp_path):
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        first = ledger.reserve(1_000)
        assert ledger.spent == 1_000
        ledger.settle(first, 300)
        assert ledger.spent == 300
        ledger.reserve(50)
        assert ledger.spent == 350


def test_ledger_survives_interruption(tmp_path):
    path = tmp_path / "ledger.jsonl"
    # Another process answers one request, sends a second one, and dies without cleaning up.
    program = f"""
import os
from pathlib import Path
from incident_lab.money import Ledger
ledger = Ledger(Path({str(path)!r}))
ledger.settle(ledger.reserve(1_000), 300)
ledger.reserve(2_000)
os._exit(9)
"""
    assert subprocess.run([sys.executable, "-c", program]).returncode == 9
    with Ledger(path) as ledger:
        assert ledger.spent == 300 + 2_000
        ledger.settle(ledger.reserve(10), 10)
    with Ledger(path) as ledger:
        assert ledger.spent == 300 + 2_000 + 10


def test_ledger_survives_a_line_cut_in_half(tmp_path):
    path = tmp_path / "ledger.jsonl"
    with Ledger(path) as ledger:
        ledger.reserve(700)
        ledger.reserve(900)
    # The line of a request is on disk before the request leaves, so a cut line was never sent.
    os.truncate(path, path.stat().st_size - 5)
    with Ledger(path) as ledger:
        assert ledger.spent == 700
        ledger.reserve(5)
    with Ledger(path) as ledger:
        assert ledger.spent == 705


def test_a_damaged_ledger_is_an_error(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text("nonsense\n")
    with pytest.raises(ValueError):
        Ledger(path)


def test_two_programs_cannot_share_the_ledger(tmp_path):
    with Ledger(tmp_path / "ledger.jsonl"), pytest.raises(LedgerBusy):
        Ledger(tmp_path / "ledger.jsonl")


def test_reserve_is_untouchable(tmp_path):
    # Section 8: 2.52 for B and C and 6.12 for the held-out run.
    assert f"{dollars(RESERVED):.2f}" == "8.64"
    assert f"{dollars(TOTAL):.2f}" == "10.00"
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        assert f"{dollars(ledger.spendable):.2f}" == "1.36"
        ledger.reserve(ledger.spendable - 1)
        with pytest.raises(OverBudget):
            ledger.reserve(2)
        ledger.reserve(1)
        with pytest.raises(OverBudget):
            ledger.reserve(1)
        assert ledger.spent == TOTAL - RESERVED
