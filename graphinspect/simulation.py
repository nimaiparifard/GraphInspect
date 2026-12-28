from dataclasses import replace

from .diff import compare
from .model import Pair
from .reasoning import Reasoner


def simulate_removals(before: Reasoner, removed: set[Pair]) -> dict:
    snapshot = before.snapshot
    missing = removed - snapshot.edges.keys()
    if missing:
        pairs = ", ".join(f"{source} → {target}" for source, target in sorted(missing))
        raise ValueError(f"No extracted direct dependency for: {pairs}")
    hypothetical = replace(
        snapshot,
        edges={
            pair: sites for pair, sites in snapshot.edges.items() if pair not in removed
        },
        excluded_imports=tuple(sorted(set(snapshot.excluded_imports) | removed)),
    )
    after = Reasoner(hypothetical, nmo=before.nmo)
    remaining = sorted(after.facts.violations)
    rerouted = []
    for source, target in remaining:
        old_path = before.path(source, target)
        if removed.intersection(zip(old_path, old_path[1:])):
            rerouted.append(
                {
                    "previous_path": old_path,
                    "evidence": after.evidence("violation", source, target),
                }
            )
    return {
        "hypothetical": True,
        **compare(before, after),
        "remaining_violations": [list(pair) for pair in remaining],
        "rerouted_violations": rerouted,
    }
