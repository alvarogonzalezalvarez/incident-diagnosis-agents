"""Turns a card into the data of the site. The same card always gives the same data."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from random import Random

from incident_lab.case import Case, Cause, Line
from incident_lab.site import CALLS, END, START, STEP, clock

MINUTES = range(START, END, STEP)
DAY = 24 * 60


@dataclass(frozen=True)
class CardCause:
    component: str
    fault: str
    signature: str
    start: int  # minute of the day when users start to notice


@dataclass(frozen=True)
class FalseLead:
    """Something that catches the eye and is not the cause."""

    kind: str
    component: str
    minute: int


@dataclass(frozen=True)
class Card:
    name: str
    symptom: str
    seed: int
    causes: tuple[CardCause, ...] = ()
    false_leads: tuple[FalseLead, ...] = ()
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


@dataclass
class Pod:
    version: str
    started: int
    restarts: int = 0
    exit_code: int = 0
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
        random = self.random("pods")
        self.pods = {
            name: [
                Pod(version, started + i, 0)
                for version, started in [(_version(random), _days_ago(random))]
                for i in range(3)
            ]
            for name in NORMAL
            if name != "payment_provider"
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

    def hurt(self, component: str, minute: int, errors: float, p95: float) -> None:
        """Errors and latency go up in a component and in everything that depends on it."""
        metrics = self.metrics[component, minute]
        metrics.errors += errors
        metrics.p95 += p95
        for caller, targets in CALLS.items():
            if component in targets:
                self.hurt(caller, minute, errors * 0.6, p95 * 0.8)

    def callers_complain(self, component: str, minute: int) -> None:
        """What the direct callers write. It shows where it is noticed, not the cause."""
        for caller, targets in CALLS.items():
            if component in targets:
                self.add("log", minute, caller, f"call to {component} failed: no reply", "ERROR")

    def deploy(self, minute: int, component: str, what: str) -> None:
        old = self.pods[component][0].version
        major, minor, _ = old.split(".")
        new = f"{major}.{int(minor) + 1}.0"
        self.add("deployment", minute, component, f"version {old} -> {new}: {what}")
        for i, pod in enumerate(self.pods[component]):
            pod.version, pod.started = new, minute + i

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
        for component, pods in self.pods.items():
            for i, pod in enumerate(pods, start=1):
                text = (
                    f"{component}-{i} Running version={pod.version} restarts={pod.restarts}"
                    f" started={clock(pod.started)}"
                )
                if pod.restarts:
                    text += f" last_exit_code={pod.exit_code}"
                self.drafts.append(
                    Line("", "pod", END, component, "", text, frozenset(pod.supports))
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


def _version(random: Random) -> str:
    return f"{random.randint(1, 9)}.{random.randint(0, 30)}.{random.randint(0, 9)}"


def _days_ago(random: Random) -> int:
    return -random.randint(3, 12) * DAY + random.randint(9 * 60, 17 * 60)


def memory_kills(data: Builder, cause: CardCause, truth: Cause) -> None:
    """Memory climbs to the limit, the system kills the process, and it starts again."""
    random = data.random("signature")
    for minute in MINUTES:
        since = minute - (cause.start - 30)
        if since < 0:
            continue
        metrics = data.metrics[cause.component, minute]
        metrics.memory = (57, 71, 86, 99)[since // STEP % 4] + random.uniform(-1, 1)
        if since // STEP % 4 < 3:
            continue
        metrics.supports.add(truth)
        data.hurt(cause.component, minute, 7, 260)
        number = random.randint(1, 3)
        killed = minute + random.randint(2, 5)
        data.add(
            "log",
            killed,
            cause.component,
            f"{cause.component}-{number} killed by the system: over its memory limit (exit 137)",
            "ERROR",
            truth,
        )
        data.add("log", killed + 1, cause.component, f"{cause.component}-{number} starting", "INFO")
        for _ in range(3):
            data.callers_complain(cause.component, killed + random.randint(0, 3))
        pod = data.pods[cause.component][number - 1]
        pod.restarts, pod.exit_code, pod.started = pod.restarts + 1, 137, killed + 1
        pod.supports.add(truth)


def memory_collector(data: Builder, cause: CardCause, truth: Cause) -> None:
    """Memory stays near its limit, the collector stops the requests, and a process gives up."""
    random = data.random("signature")
    for minute in MINUTES:
        since = minute - (cause.start - 60)
        if since < 0:
            continue
        metrics = data.metrics[cause.component, minute]
        metrics.memory = min(52 + since * 0.72, 95) + random.uniform(0, 2)
        if minute < cause.start:
            continue
        metrics.supports.add(truth)
        metrics.cpu += 15
        data.hurt(cause.component, minute, 2, 1100)
        pause = random.randint(1400, 2600)
        data.add(
            "log",
            minute + random.randint(0, 8),
            cause.component,
            f"garbage collector stopped every request for {pause} ms: heap 96% in use",
            "WARN",
            truth,
        )
        data.callers_complain(cause.component, minute + random.randint(0, 8))
    end = cause.start + 47
    data.add(
        "log",
        end,
        cause.component,
        f"{cause.component}-2 cannot allocate: heap exhausted, the process ends (exit 134)",
        "ERROR",
        truth,
    )
    pod = data.pods[cause.component][1]
    pod.restarts, pod.exit_code, pod.started = 1, 134, end + 1
    pod.supports.add(truth)


def _fill_disk(data: Builder, cause: CardCause, truth: Cause) -> Iterator[int]:
    """The storage grows all morning. Gives each step of metrics from the moment it is full."""
    first = data.metrics[cause.component, START].disk
    for minute in MINUTES:
        metrics = data.metrics[cause.component, minute]
        metrics.disk = min(first + (100 - first) * (minute - START) / (cause.start - START), 100)
        if minute >= cause.start:
            metrics.supports.add(truth)
            yield minute


def disk_no_space(data: Builder, cause: CardCause, truth: Cause) -> None:
    """Each write fails with the error of the operating system."""
    random = data.random("signature")
    for minute in _fill_disk(data, cause, truth):
        data.hurt(cause.component, minute, 9, 120)
        for _ in range(2):
            data.add(
                "log",
                minute + random.randint(0, 9),
                cause.component,
                f"write of block {random.randint(1000, 9999)} failed: no space left on device",
                "ERROR",
                truth,
            )
            data.callers_complain(cause.component, minute + random.randint(0, 9))


def disk_read_only(data: Builder, cause: CardCause, truth: Cause) -> None:
    """The component protects itself: it stops taking writes, and says it only now and then."""
    random = data.random("signature")
    data.add(
        "log",
        cause.start,
        cause.component,
        "0 bytes free in the data volume: switching to read-only mode",
        "WARN",
        truth,
    )
    for minute in _fill_disk(data, cause, truth):
        data.hurt(cause.component, minute, 8, 30)
        data.callers_complain(cause.component, minute + random.randint(0, 9))
        if minute % 30 == 0:
            data.add(
                "log",
                minute + random.randint(1, 9),
                cause.component,
                f"{random.randint(200, 900)} writes refused in read-only mode, waiting for space",
                "WARN",
                truth,
            )


Signature = Callable[[Builder, CardCause, Cause], None]

# Only the faults that a case uses. Each one has at least two ways to show itself.
SIGNATURES: dict[str, dict[str, Signature]] = {
    "memory_leak": {"kills": memory_kills, "collector": memory_collector},
    "disk_full": {"no_space": disk_no_space, "read_only": disk_read_only},
}


def innocent_deployment(data: Builder, lead: FalseLead) -> None:
    data.deploy(lead.minute, lead.component, "new texts in the summary of the order")


def announced_peak(data: Builder, lead: FalseLead) -> None:
    """A campaign that was prepared: more traffic, within capacity and within the objectives."""
    prepared = lead.minute - DAY - 75
    what = f"replicas 2 -> 3, for the campaign of tomorrow at {clock(lead.minute)}"
    data.add("config", prepared, lead.component, what)
    data.pods[lead.component][-1].started = prepared + 1
    for (_, minute), metrics in data.metrics.items():
        if minute >= lead.minute:
            growth = min(1.75, 1.4 + 0.1 * (minute - lead.minute) / STEP)
            metrics.rps *= growth
            metrics.cpu *= 1 + (growth - 1) * 0.6
            metrics.connections *= 1 + (growth - 1) * 0.6
            metrics.p95 *= 1 + (growth - 1) * 0.3


FALSE_LEADS: dict[str, Callable[[Builder, FalseLead], None]] = {
    "innocent_deployment": innocent_deployment,
    "announced_peak": announced_peak,
}

OLD_DEPLOYMENTS = ("small fixes", "update of libraries", "clearer messages in the logs")
OLD_CONFIG = (
    ("cdn", "time to keep images 12 h -> 24 h"),
    ("search", "results per page 20 -> 24"),
    ("load_balancer", "interval of health checks 10 s -> 5 s"),
    ("checkout", "currencies EUR -> EUR, GBP"),
)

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
    _history(data)
    for lead in card.false_leads:
        FALSE_LEADS[lead.kind](data, lead)
    for cause in card.causes:
        truth = Cause(cause.component, cause.fault)
        SIGNATURES[cause.fault][cause.signature](data, cause, truth)
    return data.finish()


def _history(data: Builder) -> None:
    """Changes of other days, never in a component that causes the incident."""
    random = data.random("history")
    causes = {cause.component for cause in data.card.causes}
    others = [name for name in data.pods if name not in causes]
    for name, what in zip(random.sample(others, 3), OLD_DEPLOYMENTS, strict=True):
        data.deploy(_days_ago(random), name, what)
    for name, what in OLD_CONFIG:
        if name not in causes:
            data.add("config", _days_ago(random), name, what)
