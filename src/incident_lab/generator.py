"""Turns a card into the data of the site. The same card always gives the same data."""

from collections.abc import Callable
from dataclasses import dataclass, field
from random import Random

from incident_lab.case import Case, Cause, Line
from incident_lab.site import CALLS, END, START, STEP

MINUTES = range(START, END, STEP)


@dataclass(frozen=True)
class CardCause:
    component: str
    fault: str
    signature: str
    start: int  # minute of the day when users start to notice


@dataclass(frozen=True)
class Card:
    name: str
    symptom: str
    seed: int
    causes: tuple[CardCause, ...] = ()
    noise: int = 60  # lines of log that mean nothing


@dataclass
class Metrics:
    rps: float
    errors: float
    p95: float
    cpu: float
    memory: float
    disk: float
    connections: float
    supports: set[Cause] = field(default_factory=set)


# A normal day.
NORMAL = {
    "cdn": Metrics(4200, 0.1, 40, 30, 41, 22, 28),
    "load_balancer": Metrics(1700, 0.1, 9, 24, 33, 12, 31),
    "web": Metrics(1400, 0.2, 310, 46, 58, 27, 35),
    "catalog": Metrics(1050, 0.1, 95, 43, 51, 24, 38),
    "search": Metrics(390, 0.1, 120, 48, 55, 46, 25),
    "checkout": Metrics(150, 0.2, 260, 35, 47, 21, 29),
    "cache": Metrics(3100, 0.0, 3, 27, 66, 8, 34),
    "database": Metrics(820, 0.0, 14, 44, 62, 57, 42),
    "queue": Metrics(210, 0.0, 6, 22, 39, 44, 20),
    "payment_provider": Metrics(95, 0.2, 340, 0, 0, 0, 0),
}


class Builder:
    """The data of a case while it is being written."""

    def __init__(self, card: Card) -> None:
        self.card = card
        self.drafts: list[Line] = []
        random = self.random("metrics")
        self.metrics = {
            (name, minute): Metrics(
                rps=normal.rps * random.uniform(0.95, 1.05),
                errors=normal.errors * random.uniform(0.5, 1.5),
                p95=normal.p95 * random.uniform(0.92, 1.08),
                cpu=normal.cpu * random.uniform(0.95, 1.05),
                memory=normal.memory * random.uniform(0.98, 1.02),
                disk=normal.disk * random.uniform(0.995, 1.005),
                connections=normal.connections * random.uniform(0.95, 1.05),
            )
            for name, normal in NORMAL.items()
            for minute in MINUTES
        }

    def random(self, part: str) -> Random:
        """Each part has its own numbers, so that a change in one does not move the others."""
        return Random(f"{self.card.seed}:{part}")

    def add(
        self,
        kind: str,
        minute: int,
        component: str,
        text: str,
        level: str = "",
        cause: Cause | None = None,
    ) -> None:
        supports = frozenset({cause} if cause else ())
        self.drafts.append(Line("", kind, minute, component, level, text, supports))

    def hurt_callers(self, component: str, minute: int, errors: float, p95: float) -> None:
        """Errors and latency go up from a component to everything that depends on it."""
        for caller, targets in CALLS.items():
            if component in targets:
                metrics = self.metrics[caller, minute]
                metrics.errors += errors
                metrics.p95 += p95
                self.hurt_callers(caller, minute, errors * 0.6, p95 * 0.8)

    def finish(self) -> Case:
        for (component, minute), m in self.metrics.items():
            text = f"rps={m.rps:.0f} errors={m.errors:.1f}% p95={m.p95:.0f}ms"
            if component != "payment_provider":
                text += (
                    f" cpu={m.cpu:.0f}% memory={m.memory:.0f}%"
                    f" disk={m.disk:.0f}% connections={m.connections:.0f}%"
                )
            self.drafts.append(
                Line("", "metric", minute, component, "", text, frozenset(m.supports))
            )
        # The ids follow the order of time, so they say nothing about the cause.
        self.drafts.sort(key=lambda line: (line.kind, line.minute, line.component, line.text))
        counters: dict[str, int] = {}
        lines = []
        for draft in self.drafts:
            number = counters[draft.kind] = counters.get(draft.kind, 0) + 1
            lines.append(
                Line(
                    f"{draft.kind[0].upper()}{number:03}",
                    draft.kind,
                    draft.minute,
                    draft.component,
                    draft.level,
                    draft.text,
                    draft.supports,
                )
            )
        causes = frozenset(Cause(cause.component, cause.fault) for cause in self.card.causes)
        return Case(self.card.name, self.card.symptom, causes, tuple(lines))


def memory_kills(data: Builder, cause: CardCause, truth: Cause) -> None:
    """Memory climbs to the limit, the system kills the process, and it starts again."""
    random = data.random("signature")
    begin = cause.start - 50
    for minute in MINUTES:
        if minute < begin:
            continue
        metrics = data.metrics[cause.component, minute]
        metrics.memory = 55 + 44 * (((minute - begin) % 60) / 50)
        if metrics.memory > 88:
            metrics.supports.add(truth)
            metrics.errors += 6
            data.hurt_callers(cause.component, minute, 5, 250)
            data.add(
                "log",
                minute + random.randint(1, 4),
                cause.component,
                f"process of {cause.component}-{random.randint(1, 3)} killed by the system: "
                "it went over its memory limit (exit 137)",
                "ERROR",
                truth,
            )


Signature = Callable[[Builder, CardCause, Cause], None]

SIGNATURES: dict[str, dict[str, Signature]] = {
    "memory_leak": {"kills": memory_kills},
}

NOISE = (
    ("web", "INFO", "GET /product/{n} 200 in {ms} ms"),
    ("web", "WARN", "client closed the connection before the end of /home"),
    ("catalog", "INFO", "price list {n} loaded in {ms} ms"),
    ("search", "INFO", "index segment {n} merged in {ms} ms"),
    ("checkout", "INFO", "order {n} accepted in {ms} ms"),
    ("checkout", "WARN", "card of order {n} declined by the bank"),
    ("database", "WARN", "query {n} took {ms} ms"),
    ("queue", "INFO", "consumer group {n} rebalanced"),
    ("cdn", "INFO", "edge {n} refreshed its routes"),
    ("cache", "INFO", "{n} entries expired"),
)


def generate(card: Card) -> Case:
    data = Builder(card)
    random = data.random("noise")
    for _ in range(card.noise):
        component, level, text = random.choice(NOISE)
        text = text.format(n=random.randint(1000, 9999), ms=random.randint(40, 290))
        data.add("log", random.randrange(START, END), component, text, level)
    for cause in card.causes:
        truth = Cause(cause.component, cause.fault)
        SIGNATURES[cause.fault][cause.signature](data, cause, truth)
    return data.finish()
