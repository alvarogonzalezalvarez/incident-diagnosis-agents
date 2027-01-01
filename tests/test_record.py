import json

import httpx2
import pytest
from anthropic import DefaultHttpxClient
from helpers import logs, metrics, submit, tools

from incident_lab.agent import Limits
from incident_lab.cards import CARDS
from incident_lab.generator import generate
from incident_lab.haiku import HaikuModel, with_margin
from incident_lab.model import InfrastructureError, ScriptedModel
from incident_lab.money import Ledger, Usage, cost, worst_case
from incident_lab.runner import ExperimentStopped, run_case, run_with_repeats

CASE = generate(CARDS[0])
KEY = "sk-ant-this-is-not-a-real-key"
USAGE = {
    "input_tokens": 7,
    "output_tokens": 90,
    "cache_creation_input_tokens": 3_000,
    "cache_read_input_tokens": 0,
}


@pytest.fixture
def ledger(tmp_path):
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        yield ledger


def read_trace(folder):
    return [json.loads(line) for line in (folder / "trace.jsonl").read_text().splitlines()]


def message(reply):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": reply.content,
        "stop_reason": reply.stop_reason,
        "stop_sequence": None,
        "usage": USAGE,
    }


class FakeProvider:
    """Answers over a fake HTTP transport: the real SDK runs, and nothing reaches the network."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.sent = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.host == "api.anthropic.com"
        body = json.loads(request.content)
        if request.url.path.endswith("/count_tokens"):
            assert "max_tokens" not in body
            return httpx2.Response(200, json={"input_tokens": 3_000})
        self.sent.append(body)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, int):
            error = {"type": "error", "error": {"type": "api_error", "message": "no"}}
            return httpx2.Response(reply, json=error)
        return httpx2.Response(200, json=message(reply))

    def model(self, provider=None):
        client = DefaultHttpxClient(transport=httpx2.MockTransport(self))
        return HaikuModel(KEY, provider, http_client=client)


def test_trace_tree(tmp_path, ledger):
    first = tools(metrics("catalog"), logs("catalog"))
    fake = FakeProvider(first, submit(("catalog", "memory_leak", [])))
    result = run_case(CASE, fake.model, ledger, Limits(), tmp_path / "run")
    assert result["correct"] is True

    spans = read_trace(tmp_path / "run")
    assert len({span["context"]["trace_id"] for span in spans}) == 1
    by_id = {span["context"]["span_id"]: span for span in spans}
    parents = [
        (span["name"], by_id[span["parent_id"]]["name"] if span["parent_id"] else None)
        for span in spans
    ]
    assert parents.count(("run", None)) == 1
    assert parents.count(("agent", "run")) == 1
    assert parents.count(("tool query_metrics", "agent")) == 1
    assert parents.count(("tool search_logs", "agent")) == 1
    assert parents.count(("anthropic.messages.create", "agent")) == 2
    assert parents.count(("anthropic.messages.count_tokens", "agent")) == 2
    assert len(parents) == 8

    # The blocks go back to the provider as they came, the empty thinking included.
    assert fake.sent[1]["messages"][2]["content"] == first.content
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert {path.name for path in files} == {
        "ledger.jsonl",
        "trace.jsonl",
        "transcript.json",
        "result.json",
    }
    for path in files:
        assert KEY not in path.read_text()


def test_the_request_that_the_provider_gets(tmp_path, ledger):
    fake = FakeProvider(submit())
    run_case(CASE, fake.model, ledger, Limits(), tmp_path / "run")
    (body,) = fake.sent
    assert body["model"] == "claude-haiku-5-5"
    assert body["max_tokens"] == 4_000
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "medium"}
    assert body["cache_control"] == {"type": "ephemeral"}
    assert "tool_choice" not in body
    assert all(tool["strict"] for tool in body["tools"])


def test_the_usage_of_the_provider_becomes_money(tmp_path, ledger):
    fake = FakeProvider(submit())
    result = run_case(CASE, fake.model, ledger, Limits(), tmp_path / "run")
    # 7 x 0.10 + 90 x 0.50 + 3,000 x 0.125, in millionths of a dollar.
    assert result["cost_usd"] == 0.0004207
    assert ledger.spent == 420_700


def test_the_estimate_of_the_provider_has_a_margin():
    assert with_margin(3_000) == 3_110
    assert with_margin(0) == 50


@pytest.mark.parametrize(
    ("failure", "billed"),
    [(429, False), (500, True), (529, True), (httpx2.ConnectError("down"), True)],
)
def test_infrastructure_errors_of_the_provider(failure, billed, tmp_path, ledger):
    fake = FakeProvider(failure)
    result = run_case(CASE, fake.model, ledger, Limits(), tmp_path / "run")
    assert result["outcome"] == "infrastructure_error"
    assert len(fake.sent) == 1  # the SDK does not repeat anything on its own
    assert ledger.spent == (worst_case(with_margin(3_000), 4_000) if billed else 0)


def test_a_mistake_of_ours_is_not_an_infrastructure_error(tmp_path, ledger):
    with pytest.raises(Exception, match="400"):
        run_case(CASE, FakeProvider(400).model, ledger, Limits(), tmp_path / "run")


DOWN = InfrastructureError("down", billed=False)


def scripted(*scripts):
    models = iter([ScriptedModel(script) for script in scripts])
    return lambda _: next(models)


def test_outcome_labels(tmp_path, ledger):
    """A refusal and an invalid answer are final. An infrastructure error repeats the run."""
    limits = Limits()
    repeat = {"ledger": ledger, "limits": limits, "allowance": 10 * limits.ceiling}
    waits = []

    for number, (reply, label) in enumerate(
        [
            (submit(("catalog", "gremlins", [])), "invalid_answer"),
            (type(submit())([], "refusal", Usage(output=1)), "refusal"),
        ]
    ):
        folder = tmp_path / str(number)
        (result,) = run_with_repeats(
            CASE, scripted([reply]), folder=folder, wait=waits.append, **repeat
        )
        assert (result["outcome"], result["correct"]) == (label, False)
    assert waits == []

    models = scripted([DOWN], [DOWN], [DOWN], [submit(("catalog", "memory_leak", []))])
    results = run_with_repeats(CASE, models, folder=tmp_path / "a", wait=waits.append, **repeat)
    assert [r["outcome"] for r in results] == ["infrastructure_error"] * 3 + ["answered"]
    assert [r["attempt"] for r in results] == [1, 2, 3, 4]
    assert len(waits) == 3

    with pytest.raises(ExperimentStopped, match="4 times"):
        run_with_repeats(
            CASE, scripted(*[[DOWN]] * 9), folder=tmp_path / "b", wait=waits.append, **repeat
        )
    assert len(list((tmp_path / "b").iterdir())) == 4


def test_repeated_runs_stay_within_the_allowance(tmp_path, ledger):
    """The repeated runs count too: together they never spend more than what was announced."""
    limits = Limits()
    lost = InfrastructureError("no reply", billed=True)
    with pytest.raises(ExperimentStopped, match="announced"):
        run_with_repeats(
            CASE,
            scripted(*[[lost]] * 4),
            ledger,
            limits,
            tmp_path / "a",
            allowance=limits.ceiling + 1,
            wait=lambda _: None,
        )
    assert 0 < ledger.spent <= limits.ceiling


def test_result_and_transcript(tmp_path, ledger):
    usage = Usage(cache_write=5_000, output=300)
    steps = [tools(metrics("catalog"), usage=usage), submit(("catalog", "memory_leak", ["M999"]))]
    run_case(CASE, scripted(steps), ledger, Limits(), tmp_path / "run")
    result = json.loads((tmp_path / "run" / "result.json").read_text())
    assert result["case"] == "dev-01"
    assert (result["correct"], result["evidence_right"]) == (True, False)
    assert (result["outcome"], result["limit"]) == ("answered", None)
    assert result["tokens"] == {
        "input": 0,
        "output": 400,
        "cache_write": 5_000,
        "cache_read": 0,
    }
    assert result["cost_usd"] == (cost(usage) + cost(Usage(output=100))) / 1e9
    assert result["needed_ceiling_usd"] > result["cost_usd"]
    assert (result["requests"], result["tool_calls"]) == (2, 1)
    assert result["model"] == "claude-haiku-5-5"
    transcript = json.loads((tmp_path / "run" / "transcript.json").read_text())
    assert [m["role"] for m in transcript["messages"]] == [
        "user",
        "system",
        "assistant",
        "user",
        "system",
        "assistant",
    ]
    assert len(transcript["replies"]) == 2
    assert "High traffic is an incident only if it does harm." in transcript["request"]["system"]
