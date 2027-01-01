"""The development cases. WARNING: this file holds the answers."""

from incident_lab.generator import Card, CardCause

CARDS = (
    Card(
        name="dev-01",
        symptom=(
            "Since about 11:20, customers say that product pages sometimes fail to load. "
            "They reload and it works, and after a while it fails again."
        ),
        seed=101,
        causes=(CardCause("catalog", "memory_leak", "kills", start=11 * 60 + 20),),
    ),
)
