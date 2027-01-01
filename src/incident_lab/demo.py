"""The scripted model of the free command. It reads the truth: it tests the path, not a model."""

from incident_lab.case import Case
from incident_lab.model import Reply, Request, ScriptedModel, call
from incident_lab.money import Usage
from incident_lab.runner import MakeModel
from incident_lab.site import END, START, clock
from incident_lab.tools import SUBMIT

OUTPUT = 400  # tokens of each scripted response
PERIOD = {"start": clock(START), "end": clock(END)}


class _Demo(ScriptedModel):
    """Bills as the provider does: what the previous prompt had is read from the cache."""

    previous = 0

    def send(self, request: Request) -> Reply:
        prompt = self.count(request)
        usage = Usage(output=OUTPUT, cache_write=prompt - self.previous, cache_read=self.previous)
        self.previous = prompt
        reply = super().send(request)
        return Reply(reply.content, reply.stop_reason, usage)


def scripted_model(case: Case) -> MakeModel:
    def look(_: Request) -> Reply:
        components = sorted({cause.component for cause in case.causes}) or ["web"]
        calls = [call("list_deployments", {"component": "any"}, "call_0")]
        for i, component in enumerate(components, start=1):
            calls.append(call("query_metrics", {"component": component, **PERIOD}, f"call_{i}"))
        return Reply(calls, "tool_use", Usage())

    def answer(request: Request) -> Reply:
        results = request["messages"][-2]["content"]
        seen = {line.split()[0] for r in results for line in r["content"].splitlines()[1:]}
        causes = [
            {
                "component": cause.component,
                "fault": cause.fault,
                "evidence": sorted(case.supporting(cause) & seen)[:3],
            }
            for cause in case.causes
        ]
        final = {"incident": bool(causes), "causes": causes}
        return Reply([call(SUBMIT, final, "call_submit")], "tool_use", Usage())

    return lambda _: _Demo([look, answer])
