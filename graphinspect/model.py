from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

Pair = tuple[str, str]


@dataclass(frozen=True, order=True)
class Site:
    path: str
    line: int


@dataclass(frozen=True)
class Snapshot:
    modules: dict[str, str]
    sources: dict[str, str]
    edges: dict[Pair, tuple[Site, ...]]
    policies: dict[Pair, str]
    diagnostics: tuple[str, ...] = ()
    analysis_errors: tuple[str, ...] = ()
    excluded_imports: tuple[Pair, ...] = ()

    @property
    def fingerprint(self) -> str:
        contents = [
            sorted(self.modules.items()),
            sorted(self.sources.items()),
            sorted(self.policies.items()),
            self.diagnostics,
        ]
        if self.excluded_imports:
            contents.append(self.excluded_imports)
        return hashlib.sha256(
            json.dumps(contents, ensure_ascii=True).encode()
        ).hexdigest()


def load_policies(path: Path | None) -> dict[Pair, str]:
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or set(data) != {"forbidden_dependencies"}:
        raise ValueError("Expected a policy object with forbidden_dependencies")
    policies = data["forbidden_dependencies"]
    if not isinstance(policies, list):
        raise ValueError("forbidden_dependencies must be an array")
    result = {}
    for item in policies:
        required = {"source", "target", "reason"}
        if (
            not isinstance(item, dict)
            or set(item) != required
            or any(
                not isinstance(item[k], str) or not item[k].strip() for k in required
            )
        ):
            raise ValueError(
                "Each policy needs nonempty source, target and reason strings"
            )
        pair = (item["source"], item["target"])
        if pair in result:
            raise ValueError(f"Duplicate policy pair: {pair}")
        result[pair] = item["reason"]
    return result
