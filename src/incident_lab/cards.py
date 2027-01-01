"""The development cases. WARNING: this file holds the answers."""

from incident_lab.generator import Card, CardCause, FalseLead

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
    Card(
        name="dev-02",
        symptom=(
            "Since about 11:40, many customers cannot finish their purchase: the last step shows "
            "an error. The rest of the shop looks fine."
        ),
        seed=202,
        causes=(CardCause("queue", "disk_full", "no_space", start=11 * 60 + 40),),
        false_leads=(FalseLead("innocent_deployment", "checkout", 11 * 60 + 31),),
    ),
    Card(
        name="dev-03",
        symptom=(
            "The traffic panel has gone up a lot since noon, and it does not look like a normal "
            "day. Can someone check if the shop has a problem?"
        ),
        seed=303,
        false_leads=(FalseLead("announced_peak", "web", 12 * 60),),
    ),
)
