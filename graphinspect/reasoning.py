from __future__ import annotations

import csv
import shutil
import subprocess
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .model import Pair, Snapshot

RULES = Path(__file__).with_name("rules")


@dataclass(frozen=True)
class Inferences:
    reachable: frozenset[Pair]
    violations: frozenset[Pair]


class Reasoner:
    def __init__(self, snapshot: Snapshot, *, nmo: str | None = None):
        self.snapshot = snapshot
        self.adjacency: dict[str, list[str]] = defaultdict(list)
        for source, target in sorted(snapshot.edges):
            self.adjacency[source].append(target)
        self.nmo = None if nmo is None else shutil.which(nmo)
        if nmo is not None and self.nmo is None:
            raise ValueError(
                f"Nemo executable {nmo!r} was not found. Use --nmo PATH or --engine python."
            )
        if self.nmo:
            self.facts, _ = self._run_nemo()
        else:
            reach = frozenset(
                (source, target)
                for source in self.adjacency
                for target in self._paths(source)
            )
            self.facts = Inferences(reach, reach.intersection(snapshot.policies))

    def _paths(self, source: str, stop: str | None = None) -> dict[str, str]:
        parents = {}
        pending = deque([source])
        while pending:
            current = pending.popleft()
            for target in self.adjacency.get(current, ()):
                if target not in parents:
                    parents[target] = current
                    if target == stop:
                        return parents
                    if target != source:
                        pending.append(target)
        return parents

    def path(self, source: str, target: str) -> list[str]:
        parents = self._paths(source, target)
        if target not in parents:
            return []
        path = [target]
        while parents[path[-1]] != source:
            path.append(parents[path[-1]])
        return [source, *reversed(path)]

    def _run_nemo(self, trace: tuple[str, str, str] | None = None):
        # Integer terms keep source names out of Datalog syntax and CSV parsing.
        names = sorted(
            set(self.snapshot.modules)
            | {name for pair in self.snapshot.policies for name in pair}
        )
        ids = {name: index for index, name in enumerate(names, 1)}
        by_id = dict(enumerate(names, 1))
        lines = []
        for predicate, pairs in (
            ("depends_on", self.snapshot.edges),
            ("forbidden_dependency", self.snapshot.policies),
        ):
            lines.extend(f"{predicate}({ids[a]}, {ids[b]})." for a, b in sorted(pairs))
        for name in ("dependencies", "architecture"):
            lines.append((RULES / f"{name}.rls").read_text(encoding="utf-8"))
        with TemporaryDirectory(prefix="graphinspect-") as directory:
            work = Path(directory)
            program = work / "inspection.rls"
            program.write_text("\n".join(lines), encoding="utf-8")
            output = work / "results"
            args = [
                self.nmo,
                str(program),
                "--export-dir",
                str(output),
                "--report",
                "none",
            ]
            if trace:
                predicate, source, target = trace
                args.extend(["--trace", f"{predicate}({ids[source]},{ids[target]})"])
            result = subprocess.run(
                args,
                cwd=work,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
            if result.returncode:
                raise ValueError(
                    f"Nemo failed (exit {result.returncode}): {result.stderr or result.stdout}"
                )

            def read(predicate: str) -> frozenset[Pair]:
                file = output / f"{predicate}.csv"
                if not file.is_file():
                    return frozenset()
                with file.open(encoding="utf-8", newline="") as stream:
                    return frozenset(
                        (by_id[int(a)], by_id[int(b)]) for a, b in csv.reader(stream)
                    )

            return Inferences(
                read("reachable"), read("violation")
            ), result.stdout.strip()

    def native_trace(self, relation: str, source: str, target: str) -> dict:
        if not self.nmo:
            raise ValueError("Native traces require --engine nemo")
        known = {"reachable": self.facts.reachable, "violation": self.facts.violations}
        if relation not in known or (source, target) not in known[relation]:
            raise ValueError(
                "Native trace requires an entailed reachable or violation fact"
            )
        _, trace = self._run_nemo((relation, source, target))
        if not trace:
            raise ValueError("Nemo returned no native trace")
        names = sorted(
            set(self.snapshot.modules)
            | {name for pair in self.snapshot.policies for name in pair}
        )
        return {"trace": trace, "term_to_module": dict(enumerate(names, 1))}

    def evidence(self, relation: str, source: str, target: str) -> dict:
        path = [source, target] if relation == "direct" else self.path(source, target)
        if not path:
            raise ValueError(f"No dependency witness for {source} → {target}")
        steps = [
            {
                "source": a,
                "target": b,
                "sites": [
                    {"path": site.path, "line": site.line}
                    for site in self.snapshot.edges[a, b]
                ],
            }
            for a, b in zip(path, path[1:])
        ]
        rules = (
            []
            if relation == "direct"
            else ["reachability_base"] + ["reachability_step"] * (len(steps) - 1)
        )
        evidence = {
            "claim": [relation, source, target],
            "path": path,
            "imports": steps,
            "rules": rules,
        }
        if relation == "violation":
            evidence["policy"] = {
                "source": source,
                "target": target,
                "reason": self.snapshot.policies[source, target],
            }
            rules.append("forbidden_reachable")
        return evidence
