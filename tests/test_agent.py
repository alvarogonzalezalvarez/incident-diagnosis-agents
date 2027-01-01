import copy

from helpers import logs, metrics, submit, tools

from incident_lab.agent import diagnose
from incident_lab.cards import CARDS
from incident_lab.case import COMPONENTS, FAULTS
from incident_lab.generator import generate
from incident_lab.judge import judge
from incident_lab.model import Reply, ScriptedModel
from incident_lab.money import Ledger
from incident_lab.site import CAPACITY

CASE = generate(CARDS[0])


class Recorder(ScriptedModel):
    """Keeps a copy of each request as it was sent, to notice later changes."""

    def send(self, request):
        reply = super().send(request)
        self.requests[-1] = copy.deepcopy(request)
        return reply


def test_agent_loop(tmp_path):
    def answer(request) -> Reply:
        results = request["messages"][3]["content"]
        logs_result = results[1]["content"].splitlines()
        killed = [line.split()[0] for line in logs_result if "killed" in line]
        return submit(("catalog", "memory_leak", killed[:1]))

    calls = tools(metrics("catalog"), logs("catalog", "ERROR"))
    model = Recorder([calls, answer])
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        run = diagnose(CASE, model, ledger)

    first, second = model.requests
    # Both results come back together, in the order of the calls, in one message.
    results = second["messages"][3]
    assert results["role"] == "user"
    assert [block["tool_use_id"] for block in results["content"]] == ["call_0", "call_1"]
    # The conversation only grows, and nothing else changes: thinking and cache depend on it.
    sent = len(first["messages"])
    assert second["messages"][:sent] == first["messages"]
    assert second["messages"][sent]["content"] == calls.content
    assert {k: v for k, v in first.items() if k != "messages"} == {
        k: v for k, v in second.items() if k != "messages"
    }
    verdict = judge(run.answer, CASE, run.seen)
    assert verdict.correct
    assert verdict.evidence_right


def test_the_run_goes_on_after_a_wrong_argument(tmp_path):
    name, arguments = logs("catalog")
    wrong = tools((name, arguments | {"start": "noon"}), ("restart_pod", {}), metrics("catalog"))
    model = Recorder([wrong, submit(("catalog", "memory_leak", []))])
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        run = diagnose(CASE, model, ledger)
    results = model.requests[1]["messages"][3]["content"]
    assert [block["is_error"] for block in results] == [True, True, False]
    assert "`start` must be a time like 11:30, not 'noon'" in results[0]["content"]
    assert "no tool called 'restart_pod'" in results[1]["content"]
    assert run.outcome == "answered"
    assert judge(run.answer, CASE, run.seen).correct


def test_fault_rules_reach_the_agent(tmp_path):
    model = Recorder([submit()])
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        diagnose(CASE, model, ledger)
    system = model.requests[0]["system"]
    rows = {
        cells[0].strip("` "): [cell.strip() for cell in cells[1:]]
        for line in system.splitlines()
        if line.startswith("| `")
        for cells in [line.strip("|").split("|")]
    }
    assert set(rows) == set(FAULTS)
    for definition, component, example in rows.values():
        assert definition and component
        assert any(f"`{name}`" in example for name in COMPONENTS)
    # One cell of each column, copied here by hand.
    assert rows["connection_exhaustion"][0] == "A pool or connection limit is used up."
    assert (
        rows["expired_certificate"][1] == "The one that presents it, not the one that rejects it."
    )
    assert rows["bad_config"][2].endswith("`database` slows down: `cache`.")
    # High traffic, with the data that the rule needs.
    assert "High traffic is an incident only if it does harm." in system
    assert "the type is `traffic_overload`" in system
    assert "at most 1% of errors, and a p95 latency of at most 800 ms" in system
    for component, capacity in CAPACITY.items():
        assert f"- `{component}`: {capacity} requests/s" in system
