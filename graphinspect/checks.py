import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from . import __version__
from .reasoning import Reasoner

RULE_ID = "forbidden-dependency"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"


def check(candidate: Reasoner, baseline: Reasoner | None) -> dict:
    current = candidate.facts.violations
    prior = baseline.facts.violations if baseline else frozenset()
    blocking = sorted(current - prior)
    incomplete = bool(
        candidate.snapshot.analysis_errors
        or (baseline and baseline.snapshot.analysis_errors)
    )
    return {
        "status": "incomplete" if incomplete else "failed" if blocking else "passed",
        "mode": "regression" if baseline else "full",
        "snapshot": candidate.snapshot.fingerprint,
        "baseline": baseline.snapshot.fingerprint if baseline else None,
        "blocking_violations": [list(pair) for pair in blocking],
        "existing_violations": [list(pair) for pair in sorted(current & prior)],
        "resolved_violations": [list(pair) for pair in sorted(prior - current)],
        "evidence": [candidate.evidence("violation", a, b) for a, b in blocking],
        "diagnostics": {
            "candidate": list(candidate.snapshot.diagnostics),
            "baseline": list(baseline.snapshot.diagnostics) if baseline else [],
        },
    }


def sarif(report: dict, repo: Path) -> dict:
    results = []
    for proof in report["evidence"]:
        _, source, target = proof["claim"]
        locations = []
        for step in proof["imports"]:
            # One observed site per edge forms a complete dependency witness.
            site = step["sites"][0]
            locations.append(
                {
                    "physicalLocation": {
                        "artifactLocation": {
                            "uri": quote(site["path"], safe="/"),
                            "uriBaseId": "SRCROOT",
                        },
                        "region": {"startLine": site["line"]},
                    },
                    "message": {"text": f"{step['source']} imports {step['target']}"},
                }
            )
        fingerprint = hashlib.sha256(json.dumps([source, target]).encode()).hexdigest()
        results.append(
            {
                "ruleId": RULE_ID,
                "ruleIndex": 0,
                "level": "error",
                "message": {
                    "text": f"{source} reaches forbidden dependency {target}. {proof['policy']['reason']}"
                },
                "locations": [locations[0]],
                "codeFlows": [
                    {
                        "threadFlows": [
                            {
                                "locations": [
                                    {"location": location} for location in locations
                                ]
                            }
                        ]
                    }
                ],
                "partialFingerprints": {"graphinspectPairHash/v1": fingerprint},
            }
        )
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "GraphInspect",
                        "version": __version__,
                        "rules": [
                            {
                                "id": RULE_ID,
                                "shortDescription": {
                                    "text": "Forbidden architecture dependency"
                                },
                            }
                        ],
                    }
                },
                "originalUriBaseIds": {
                    "SRCROOT": {"uri": repo.resolve().as_uri().rstrip("/") + "/"}
                },
                "invocations": [
                    {"executionSuccessful": report["status"] != "incomplete"}
                ],
                "results": results,
            }
        ],
    }
