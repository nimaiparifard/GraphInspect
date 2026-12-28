from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from .checks import check, sarif
from .diff import compare
from .evaluation import METHODS, evaluate
from .exports import export_csv, export_rdf, graph_data, publish_neo4j
from .extraction import extract
from .llm import ChatModel
from .model import load_policies
from .query import Query, answer, plan
from .reasoning import Reasoner
from .simulation import simulate_removals


def _arguments():
    parser = argparse.ArgumentParser(
        description="Inspect explicit Python imports and architecture rules."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", required=True, type=Path, help="Repository directory")
    common.add_argument(
        "--source-root", default=".", help="Import root relative to the repository"
    )
    common.add_argument("--policies", type=Path)
    common.add_argument(
        "--ref", help="Git commit-ish to inspect directly from its tree"
    )
    common.add_argument("--engine", choices=["nemo", "python"], default="nemo")
    common.add_argument("--nmo", default=os.environ.get("GRAPHINSPECT_NMO", "nmo"))
    common.add_argument("--output", type=Path, help="Write the JSON result to a file")

    commands.add_parser(
        "inspect", parents=[common], help="List architecture violations with evidence"
    )
    ask = commands.add_parser(
        "ask", parents=[common], help="Answer a natural-language question"
    )
    ask.add_argument("question")
    ask.add_argument("--planner", choices=["templates", "llm"], default="templates")
    query = commands.add_parser(
        "query", parents=[common], help="Run a structured graph query"
    )
    query.add_argument("relation", choices=["direct", "reachable", "violation"])
    query.add_argument("--source")
    query.add_argument("--target")
    trace = commands.add_parser(
        "trace", parents=[common], help="Return a native Nemo proof"
    )
    trace.add_argument("relation", choices=["reachable", "violation"])
    trace.add_argument("source")
    trace.add_argument("target")
    diff = commands.add_parser(
        "diff", parents=[common], help="Compare directories or Git snapshots"
    )
    diff.add_argument("--after-repo", type=Path)
    diff.add_argument("--after-ref")
    diff.add_argument("--after-policies", type=Path)
    diff.add_argument("--after-source-root")
    gate = commands.add_parser(
        "check", parents=[common], help="Fail CI on architecture policy violations"
    )
    gate.add_argument("--baseline-ref", help="Compare against a Git commit")
    gate.add_argument(
        "--baseline-repo", type=Path, help="Compare against another directory"
    )
    gate.add_argument(
        "--baseline-policies",
        type=Path,
        help="Evaluate the baseline with its own policy file",
    )
    gate.add_argument(
        "--sarif", type=Path, help="Write blocking findings as SARIF 2.1.0"
    )
    simulation = commands.add_parser(
        "simulate", parents=[common], help="Analyze hypothetical import removals"
    )
    simulation.add_argument(
        "--remove-import",
        nargs=2,
        metavar=("SOURCE", "TARGET"),
        action="append",
        required=True,
        help="Remove all import sites for this directed pair. Repeat to combine removals.",
    )
    exporter = commands.add_parser(
        "export", parents=[common], help="Export the knowledge graph"
    )
    exporter.add_argument(
        "--format", choices=["json", "csv", "rdf", "neo4j"], required=True
    )
    exporter.add_argument(
        "--destination", type=Path, help="CSV directory or RDF N-Triples file"
    )
    exporter.add_argument("--project", help="Project name for Neo4j export")
    evaluation = commands.add_parser(
        "evaluate", parents=[common], help="Run benchmark and baselines"
    )
    evaluation.add_argument("--benchmark", type=Path, required=True)
    evaluation.add_argument(
        "--methods", nargs="+", choices=METHODS, default=["symbolic"]
    )
    evaluation.add_argument("--retrieval-budget", type=int, default=8)
    return parser.parse_args()


def _run(args) -> dict:
    if args.command == "diff" and args.after_repo is None and args.after_ref is None:
        raise ValueError("Provide --after-repo or --after-ref")
    if args.command == "check":
        if args.policies is None:
            raise ValueError("check requires --policies")
        if args.baseline_policies and not (args.baseline_ref or args.baseline_repo):
            raise ValueError(
                "--baseline-policies requires --baseline-ref or --baseline-repo"
            )
        if args.output and args.sarif and args.output.resolve() == args.sarif.resolve():
            raise ValueError("--output and --sarif require different paths")
    started = perf_counter()
    policies = load_policies(args.policies)
    snapshot = extract(args.repo, policies, source_root=args.source_root, ref=args.ref)
    nmo = args.nmo if args.engine == "nemo" else None
    if args.command == "evaluate" and not {"symbolic", "graphinspect"}.intersection(
        args.methods
    ):
        reasoner = None
    else:
        reasoner = Reasoner(snapshot, nmo=nmo)
    metadata = {
        "snapshot": snapshot.fingerprint,
        "engine": args.engine,
        "diagnostics": list(snapshot.diagnostics),
    }
    if args.command == "evaluate":
        setup_ms = (perf_counter() - started) * 1000
        report = evaluate(
            snapshot,
            reasoner,
            args.benchmark,
            args.methods,
            args.retrieval_budget,
            args.engine if reasoner else None,
            setup_ms,
        )
        return {**report, "diagnostics": list(snapshot.diagnostics)}
    if args.command == "diff":
        after_policies = (
            load_policies(args.after_policies) if args.after_policies else policies
        )
        after = extract(
            args.after_repo or args.repo,
            after_policies,
            source_root=args.after_source_root or args.source_root,
            ref=args.after_ref,
        )
        return {"engine": args.engine, **compare(reasoner, Reasoner(after, nmo=nmo))}
    if args.command == "check":
        baseline = None
        if args.baseline_repo is not None or args.baseline_ref is not None:
            snapshot_baseline = extract(
                args.baseline_repo or args.repo,
                load_policies(args.baseline_policies)
                if args.baseline_policies
                else policies,
                source_root=args.source_root,
                ref=args.baseline_ref,
            )
            baseline = Reasoner(snapshot_baseline, nmo=nmo)
        return {"engine": args.engine, **check(reasoner, baseline)}
    if args.command == "simulate":
        edges = {(source, target) for source, target in args.remove_import}
        return {"engine": args.engine, **simulate_removals(reasoner, edges)}
    if args.command == "export":
        data = graph_data(reasoner)
        if args.format == "json":
            return {**metadata, **data}
        if args.format == "neo4j":
            if not args.project:
                raise ValueError("Neo4j export requires --project")
            publish_neo4j(data, args.project)
            return {**metadata, "format": "neo4j", "project": args.project}
        if args.destination is None:
            raise ValueError("CSV and RDF exports require --destination")
        export = export_csv if args.format == "csv" else export_rdf
        export(data, args.destination)
        return {**metadata, "format": args.format, "destination": str(args.destination)}
    if args.command == "trace":
        return {
            **metadata,
            **reasoner.native_trace(args.relation, args.source, args.target),
        }
    if args.command == "ask":
        model = ChatModel() if args.planner == "llm" else None
        query = plan(args.question, set(snapshot.modules), model)
    elif args.command == "inspect":
        query = Query("violation")
    else:
        query = Query.validate(
            {"relation": args.relation, "source": args.source, "target": args.target},
            set(snapshot.modules),
        )
    return {**metadata, "query": vars(query), **answer(reasoner, query)}


def _write_json(result: dict, path: Path | None) -> None:
    data = json.dumps(result, indent=2, ensure_ascii=True) + "\n"
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
    else:
        sys.stdout.write(data)


def main() -> int:
    args = _arguments()
    try:
        result = _run(args)
        _write_json(result, args.output)
        if args.command == "check":
            if args.sarif:
                _write_json(sarif(result, args.repo), args.sarif)
            return {"passed": 0, "failed": 1, "incomplete": 2}[result["status"]]
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"graphinspect: {error}", file=sys.stderr)
        return 2
    return 0
