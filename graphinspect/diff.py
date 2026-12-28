from .reasoning import Reasoner


def compare(before: Reasoner, after: Reasoner) -> dict:
    old, new = before.snapshot, after.snapshot

    def delta(left, right) -> dict:
        left, right = set(left), set(right)

        def display(values):
            return [
                list(value) if isinstance(value, tuple) else value
                for value in sorted(values)
            ]

        return {"added": display(right - left), "removed": display(left - right)}

    policy_changes = [
        {
            "source": a,
            "target": b,
            "before": old.policies[a, b],
            "after": new.policies[a, b],
        }
        for a, b in sorted(old.policies.keys() & new.policies.keys())
        if old.policies[a, b] != new.policies[a, b]
    ]
    return {
        "before": old.fingerprint,
        "after": new.fingerprint,
        "modules": delta(old.modules, new.modules),
        "changed_modules": [
            name
            for name in sorted(old.modules.keys() & new.modules.keys())
            if (old.sources.get(name), old.modules[name])
            != (new.sources.get(name), new.modules[name])
        ],
        "imports": delta(old.edges, new.edges),
        "reachable": delta(before.facts.reachable, after.facts.reachable),
        "violation_delta": delta(before.facts.violations, after.facts.violations),
        "added_violation_evidence": [
            after.evidence("violation", a, b)
            for a, b in sorted(after.facts.violations - before.facts.violations)
        ],
        "removed_violation_evidence": [
            before.evidence("violation", a, b)
            for a, b in sorted(before.facts.violations - after.facts.violations)
        ],
        "policies": {
            **delta(old.policies, new.policies),
            "changed_reasons": policy_changes,
        },
        "diagnostics": {"before": old.diagnostics, "after": new.diagnostics},
    }
