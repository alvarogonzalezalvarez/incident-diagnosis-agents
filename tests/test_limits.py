"""The limits of a run. An error here would spoil the experiment without anyone noticing."""

import json
from random import Random

import pytest
from helpers import logs, metrics, submit, tools

from incident_lab.agent import TURN_TOKENS, Limits, diagnose
from incident_lab.cards import CARDS
from incident_lab.generator import generate
from incident_lab.judge import judge
from incident_lab.model import InfrastructureError, Reply, ScriptedModel
from incident_lab.money import RESERVED, TOTAL, Ledger, Usage, cost, worst_case
from incident_lab.tools import MAX_RESULT_BYTES, READ_TOOLS, SUBMIT

CASE = generate(CARDS[0])
RIGHT = submit(("catalog", "memory_leak", []))
TEXT = Reply([{"type": "text", "text": "It is the catalog."}], "end_turn", Usage(output=20))


class FixedCounts(ScriptedModel):
    """Says that the prompts have the given sizes, so that a person can do the sums."""

    def __init__(self, script, counts):
        super().__init__(script)
        self.counts = iter(counts)

    def count(self, request):
        return next(self.counts)


@pytest.fixture
def ledger(tmp_path):
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        yield ledger


def last_notice(request) -> str:
    assert request["messages"][-1]["role"] == "system"
    return request["messages"][-1]["content"]


def test_needed_ceiling(ledger):
    assert TURN_TOKENS == 10_500
    step = tools(metrics("catalog"), usage=Usage(cache_write=10_000, output=600))
    answer = submit(
        ("catalog", "memory_leak", []),
        usage=Usage(cache_read=10_000, cache_write=4_000, output=200),
    )
    run = diagnose(CASE, FixedCounts([step, answer], [10_000, 14_000]), ledger)
    # By hand, in dollars. Cost: 0.00125 + 0.0003, and then 0.0001 + 0.0005 + 0.0001.
    assert run.cost == 1_550_000 + 700_000
    # Before request 1: 0 + (0.00125 + 0.002) + a last prompt of 24,500 (0.0030625 + 0.002).
    # Before request 2: 0.00155 + (0.00175 + 0.002) + a last one of 28,500 (0.0035625 + 0.002).
    assert run.needed == max(8_312_500, 10_862_500)
    assert ledger.spent == run.cost


# A first step that fits, and then something that leaves no room for a second one.
BIG_ANSWER = Usage(cache_write=10_000, output=4_000)
LIMITS = {
    "money": (Limits(ceiling=9_000_000), [10_000, 14_000, 14_050]),
    "requests": (Limits(requests=2), [10_000, 14_000, 14_050]),
    "prompt": (Limits(prompt=25_000), [10_000, 14_000, 14_050]),
}


@pytest.mark.parametrize("limit", LIMITS)
@pytest.mark.parametrize(
    ("last", "outcome", "correct"),
    [
        (RIGHT, "answered", True),
        (TEXT, "no_answer", False),
        (tools(metrics("web")), "no_answer", False),
        (Reply(RIGHT.content, "max_tokens", Usage(output=4_000)), "output_cut", False),
    ],
)
def test_last_request_at_each_limit(ledger, limit, last, outcome, correct):
    limits, counts = LIMITS[limit]
    model = FixedCounts([tools(metrics("catalog"), usage=BIG_ANSWER), last], counts)
    run = diagnose(CASE, model, ledger, limits)
    assert len(model.requests) == 2
    assert "last request" not in last_notice(model.requests[0])
    assert "last request" in last_notice(model.requests[1])
    assert (run.limit, run.outcome) == (limit, outcome)
    assert judge(run.answer, CASE, run.seen).correct is correct


def test_a_response_cut_before_the_last_request_is_wrong(ledger):
    cut = Reply(tools(metrics("catalog")).content, "max_tokens", Usage(output=4_000))
    run = diagnose(CASE, ScriptedModel([cut]), ledger)
    assert (run.outcome, run.limit, run.answer) == ("output_cut", None, None)
    assert run.tool_calls == 0


def test_agent_knows_what_is_left(ledger):
    usage = Usage(cache_write=10_000, output=600)
    model = FixedCounts([tools(metrics("catalog"), usage=usage), RIGHT], [10_000, 14_000])
    diagnose(CASE, model, ledger, Limits(ceiling=15_000_000, requests=12, prompt=95_000))
    first, second = (last_notice(request) for request in model.requests)
    assert "$0.0150 of $0.0150" in first
    assert "12 of 12 requests" in first
    assert "95,000 of 95,000 tokens" in first
    # 0.015 - 0.00155 = 0.01345, rounded down, and 95,000 - 10,000 - 600.
    assert "$0.0134 of $0.0150" in second
    assert "11 of 12 requests" in second
    assert "84,400 of 95,000 tokens" in second
    assert "4,000 tokens" in first
    assert "4,000 tokens" in second


@pytest.mark.parametrize(
    ("reply", "outcome"),
    [
        (Reply([], "refusal", Usage(output=5)), "refusal"),
        (Reply(RIGHT.content, "refusal", Usage(output=5)), "refusal"),
        (submit(("catalog", "gremlins", [])), "invalid_answer"),
        (submit(*[("catalog", "memory_leak", [])] * 3), "invalid_answer"),
        (Reply(RIGHT.content * 2, "tool_use", Usage(output=5)), "invalid_answer"),
        (Reply(RIGHT.content, "schema_enforcement_failed", Usage(output=5)), "invalid_answer"),
        (TEXT, "invalid_answer"),
        (InfrastructureError("rate limit", billed=False), "infrastructure_error"),
        (InfrastructureError("no response", billed=True), "infrastructure_error"),
    ],
)
def test_outcome_of_one_run(ledger, reply, outcome):
    run = diagnose(CASE, ScriptedModel([reply]), ledger)
    assert run.outcome == outcome
    assert run.answer is None
    assert not judge(run.answer, CASE, run.seen).correct


def test_failed_requests_in_the_ledger(ledger):
    lost = InfrastructureError("no response", billed=True)
    run = diagnose(CASE, FixedCounts([lost], [10_000]), ledger)
    assert run.cost == ledger.spent == worst_case(10_000, 4_000)
    rejected = InfrastructureError("rate limit", billed=False)
    run = diagnose(CASE, FixedCounts([rejected], [10_000]), ledger)
    assert run.cost == 0
    assert ledger.spent == worst_case(10_000, 4_000)


def test_calls_over_the_maximum_of_a_turn_do_not_run(ledger):
    model = ScriptedModel([tools(*[logs()] * 7), RIGHT])
    run = diagnose(CASE, model, ledger)
    results = model.requests[1]["messages"][3]["content"]
    assert [block["is_error"] for block in results] == [False] * 4 + [True] * 3
    assert run.tool_calls == 4


class Spender(ScriptedModel):
    """Always spends as much as it can: nothing cached, all the output, and the largest results."""

    def __init__(self, seed: int, ledger: Ledger, ceiling: int) -> None:
        super().__init__([])
        self.random, self.ledger, self.ceiling = Random(seed), ledger, ceiling
        self.spent = 0

    def send(self, request):
        prompt = self.count(request)
        # The ledger already counts this request at its worst case when it leaves.
        assert self.ledger.spent <= TOTAL - RESERVED
        usage = Usage(
            cache_write=prompt, output=self.random.choice([1, 2_000, request["max_tokens"]])
        )
        self.spent += cost(usage)
        assert self.spent <= self.ceiling
        self.requests.append(request)
        content = tools(*[logs()] * self.random.randint(1, 8)).content
        # Thinking comes back in the next prompt: three bytes are one token in this model.
        content[0]["signature"] = "s" * (3 * max(0, usage.output - 800))
        return Reply(content, "tool_use", usage)


def test_no_request_over_the_ceiling(tmp_path):
    for seed in range(60):
        random = Random(seed)
        ceiling = random.randint(1_000_000, 60_000_000)
        with Ledger(tmp_path / f"{seed}.jsonl") as ledger:
            if seed % 2:  # here the total runs out before the ceiling of the run
                left = random.randint(0, ceiling)
                ledger.reserve(ledger.spendable - left)
                ceiling = left
            before = ledger.spent
            model = Spender(seed, ledger, ceiling)
            limits = Limits(ceiling=60_000_000 if seed % 2 else ceiling)
            run = diagnose(CASE, model, ledger, limits)
            assert run.cost == model.spent == ledger.spent - before <= ceiling
            assert run.outcome == "no_answer"
            assert run.limit
            # A run that could send one request always kept its last one.
            if model.requests:
                assert "last request" in last_notice(model.requests[-1])


@pytest.mark.parametrize("limits", [Limits(ceiling=3_000_000), Limits(prompt=9_000)])
def test_nothing_is_sent_if_not_even_the_last_request_fits(ledger, limits):
    # A prompt of 10,000 tokens costs up to 0.00325 dollars.
    model = FixedCounts([RIGHT], [10_000, 10_050])
    run = diagnose(CASE, model, ledger, limits)
    assert model.requests == []
    assert (run.outcome, run.cost, ledger.spent) == ("no_answer", 0, 0)
    assert run.limit


def test_the_turn_bound_covers_the_largest_results(ledger):
    # No token is shorter than one byte, so this many bytes can never be more tokens.
    run = diagnose(CASE, FixedCounts([tools(*[logs()] * 4), RIGHT], [1_000, 1_000]), ledger)
    results, notice = run.messages[3:5]
    text = sum(len(block["content"].encode()) for block in results["content"])
    assert text > 3 * MAX_RESULT_BYTES  # the test does use large results
    assert text + len(notice["content"].encode()) <= TURN_TOKENS


def test_the_answer_tool_is_not_a_read_tool():
    assert SUBMIT not in json.dumps(READ_TOOLS)
