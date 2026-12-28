from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from .reasoning import Reasoner

RELATIONS = {"direct", "reachable", "violation"}


class Model(Protocol):
    def complete(self, instruction: str, payload: dict) -> dict: ...


@dataclass(frozen=True)
class Query:
    relation: str
    source: str | None = None
    target: str | None = None

    @classmethod
    def validate(cls, raw: dict, modules: set[str]) -> Query:
        if not isinstance(raw, dict) or set(raw) != {"relation", "source", "target"}:
            raise ValueError("Query must contain exactly relation, source and target")
        relation, source, target = raw["relation"], raw["source"], raw["target"]
        if not isinstance(relation, str) or relation not in RELATIONS:
            raise ValueError("Unsupported query relation")
        for name in (source, target):
            if name is not None and (not isinstance(name, str) or name not in modules):
                raise ValueError(f"Unknown module: {name!r}")
        return cls(relation, source, target)


MODULE = r"([\w.]+)"
PATTERNS = [
    (rf"does {MODULE} directly depend on {MODULE}", "direct", "both"),
    (rf"does {MODULE} depend on {MODULE}", "reachable", "both"),
    (
        rf"does {MODULE} violate (?:the policy against|policy for) {MODULE}",
        "violation",
        "both",
    ),
    (rf"what does {MODULE} directly depend on", "direct", "source"),
    (rf"what does {MODULE} depend on", "reachable", "source"),
    (rf"what directly depends on {MODULE}", "direct", "target"),
    (rf"what depends on {MODULE}", "reachable", "target"),
    (rf"what (?:could|would) a change to {MODULE} impact", "reachable", "target"),
    (rf"what policies does {MODULE} violate", "violation", "source"),
    (r"(?:list|show) (?:all )?(?:architecture )?violations", "violation", "none"),
]


def plan(question: str, modules: set[str], model: Model | None = None) -> Query:
    if model is not None:
        raw = model.complete(
            'Return a query object with exactly "relation", "source", and "target". '
            "An endpoint is a single exact module name or JSON null. Arrays are invalid. "
            "Keep endpoints null when the user asks for an unknown set of modules. "
            '"direct" means explicit local imports. "reachable" means one or more imports '
            'including direct imports. "violation" means a reachable forbidden dependency. '
            "Examples with illustrative module names:\n"
            'Does alpha directly depend on beta? {"relation":"direct","source":"alpha","target":"beta"}\n'
            "Does alpha violate a policy forbidding dependency on beta? "
            '{"relation":"violation","source":"alpha","target":"beta"}\n'
            'Which modules does alpha depend on? {"relation":"reachable","source":"alpha","target":null}\n'
            'Which modules directly depend on beta? {"relation":"direct","source":null,"target":"beta"}\n'
            "Which modules would be affected by changing beta? "
            '{"relation":"reachable","source":null,"target":"beta"}\n'
            'List all policy violations. {"relation":"violation","source":null,"target":null}\n'
            "What forbidden dependencies does alpha have? "
            '{"relation":"violation","source":"alpha","target":null}\n'
            "Use actual module names from the input. If the question is unsupported, use "
            '{"relation":"unsupported","source":null,"target":null}. Return just the query.',
            {"question": question, "modules": sorted(modules)},
        )
        return Query.validate(raw, modules)
    normalized = question.strip().rstrip("?.").strip()
    for pattern, relation, binding in PATTERNS:
        match = re.fullmatch(pattern, normalized, re.IGNORECASE)
        if match:
            return Query.validate(
                {
                    "relation": relation,
                    "source": match[1] if binding in {"source", "both"} else None,
                    "target": match[2]
                    if binding == "both"
                    else match[1]
                    if binding == "target"
                    else None,
                },
                modules,
            )
    raise ValueError(
        "Unrecognized question. Use a documented template, structured query, or --planner llm."
    )


def answer(reasoner: Reasoner, query: Query) -> dict:
    relation = query.relation
    pairs = {
        "direct": reasoner.snapshot.edges,
        "reachable": reasoner.facts.reachable,
        "violation": reasoner.facts.violations,
    }[relation]
    matches = sorted(
        (a, b)
        for a, b in pairs
        if (query.source is None or query.source == a)
        and (query.target is None or query.target == b)
    )
    boolean = query.source is not None and query.target is not None
    value = bool(matches) if boolean else [list(pair) for pair in matches]
    if boolean:
        summary = (
            "Yes, the relation is supported by this snapshot."
            if value
            else (
                "No matching fact was derived from the extracted graph and configured policies."
            )
        )
    else:
        summary = f"{len(matches)} matching pair(s) in this snapshot."
    return {
        "answer": value,
        "summary": summary,
        "evidence": [reasoner.evidence(relation, a, b) for a, b in matches],
    }
