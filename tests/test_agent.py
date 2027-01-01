import copy

from helpers import logs, metrics, submit, tools

from incident_lab.agent import diagnose
from incident_lab.cards import CARDS
from incident_lab.generator import generate
from incident_lab.judge import judge
from incident_lab.model import Reply, ScriptedModel

CASE = generate(CARDS[0])


class Recorder(ScriptedModel):
    """Keeps a copy of each request as it was sent, to notice later changes."""

    def send(self, request):
        reply = super().send(request)
        self.requests[-1] = copy.deepcopy(request)
        return reply


def test_agent_loop():
    def answer(request) -> Reply:
        results = request["messages"][3]["content"]
        logs_result = results[1]["content"].splitlines()
        killed = [line.split()[0] for line in logs_result if "killed" in line]
        return submit(("catalog", "memory_leak", killed[:1]))

    calls = tools(metrics("catalog"), logs("catalog", "ERROR"))
    model = Recorder([calls, answer])
    run = diagnose(CASE, model)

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
