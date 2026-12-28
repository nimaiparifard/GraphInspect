import json
import os
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from rdflib import Graph, URIRef

from graphinspect.diff import compare
from graphinspect.evaluation import evaluate
from graphinspect.exports import NS, export_csv, export_rdf, graph_data
from graphinspect.extraction import extract
from graphinspect.llm import ChatModel
from graphinspect.model import Site, load_policies
from graphinspect.query import Query, answer, plan
from graphinspect.reasoning import Reasoner

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
NMO = os.environ.get("GRAPHINSPECT_NMO") or shutil.which("nmo")


@pytest.fixture
def snapshot():
    return extract(EXAMPLES / "before", load_policies(EXAMPLES / "policies.json"))


def test_extract_packages_and_report_unreadable_ast(tmp_path):
    pkg = tmp_path / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("from . import core\n")
    (pkg / "core.py").write_text(
        "from . import util\nimport subprocess\nfrom pkg import util\n"
    )
    (pkg / "util.py").write_text("from .missing import name\n")
    (pkg / "broken.py").write_text("if:\n")
    got = extract(tmp_path, {("pkg.core", "missing"): "Example"}, source_root="src")
    assert got.edges == {
        ("pkg", "pkg.core"): (Site("src/pkg/__init__.py", 1),),
        ("pkg.core", "pkg.util"): (
            Site("src/pkg/core.py", 1),
            Site("src/pkg/core.py", 3),
        ),
    }
    assert "pkg.broken" in got.modules
    assert any("broken.py" in diagnostic for diagnostic in got.diagnostics)
    assert any("absent" in diagnostic for diagnostic in got.diagnostics)


def test_cycle_positive_length_and_shortest_witness(tmp_path):
    (tmp_path / "a.py").write_text("import b\n")
    (tmp_path / "b.py").write_text("import a, c\n")
    (tmp_path / "c.py").write_text("")
    reasoner = Reasoner(extract(tmp_path, {}))
    assert reasoner.path("a", "a") == ["a", "b", "a"]
    assert reasoner.path("a", "c") == ["a", "b", "c"]
    assert ("c", "c") not in reasoner.facts.reachable


def test_report_exposes_original_evidence_and_resolved_violations(snapshot):
    before = Reasoner(snapshot)
    after = Reasoner(extract(EXAMPLES / "after", snapshot.policies))
    report = compare(before, after)
    assert report["changed_modules"] == ["auth"]
    assert report["imports"]["removed"] == [["auth", "legacy"]]
    assert report["violation_delta"]["removed"] == [
        ["api", "legacy"],
        ["orders", "legacy"],
        ["payment", "legacy"],
    ]
    proof = report["removed_violation_evidence"][-1]
    assert proof["path"] == ["payment", "auth", "legacy"]
    assert proof["imports"][1]["sites"] == [{"path": "auth.py", "line": 1}]
    assert proof["rules"] == [
        "reachability_base",
        "reachability_step",
        "forbidden_reachable",
    ]


def test_git_diff_reads_commits_without_touching_worktree(tmp_path):
    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(tmp_path), *args], text=True
        ).strip()

    git("init", "--quiet")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "GraphInspect Test")
    (tmp_path / "a.py").write_text("import b\n")
    (tmp_path / "b.py").write_text("")
    git("add", ".")
    git("commit", "-qm", "before")
    (tmp_path / "a.py").write_text("")
    git("commit", "-qam", "after")
    (tmp_path / "a.py").write_text("import unexpected\n")
    before = extract(tmp_path, {}, ref="HEAD~1")
    after = extract(tmp_path, {}, ref="HEAD")
    assert set(before.edges) == {("a", "b")}
    assert not after.edges
    assert "unexpected" in (tmp_path / "a.py").read_text()


@pytest.mark.skipif(not NMO, reason="Nemo executable not installed")
def test_nemo_parity_and_native_trace(snapshot, tmp_path):
    nemo = Reasoner(snapshot, nmo=NMO)
    assert nemo.facts == Reasoner(snapshot).facts
    trace = nemo.native_trace("violation", "payment", "legacy")
    assert "forbidden_dependency" in trace["trace"]
    assert "payment" in trace["term_to_module"].values()
    (tmp_path / "a.py").write_text("")
    empty = extract(tmp_path, {})
    assert Reasoner(empty, nmo=NMO).facts == Reasoner(empty).facts
    (tmp_path / "a.py").write_text("import b\n")
    (tmp_path / "b.py").write_text("import a\n")
    cyclic = extract(tmp_path, {("a", "a"): "No cycles"})
    assert Reasoner(cyclic, nmo=NMO).facts == Reasoner(cyclic).facts


def test_export_rdf_and_csv_keep_provenance(snapshot, tmp_path):
    data = graph_data(Reasoner(snapshot))
    export_csv(data, tmp_path / "csv")
    export_rdf(data, tmp_path / "graph.nt")
    rdf = Graph().parse(tmp_path / "graph.nt", format="nt")
    assert len(list(rdf.triples((None, URIRef(NS + "violation"), None)))) == 3
    assert len(list(rdf.triples((None, URIRef(NS + "line"), None)))) == len(
        snapshot.edges
    )
    assert "payment,auth,payment.py,1" in (tmp_path / "csv" / "imports.csv").read_text()


def test_query_validation_and_negative_answer(snapshot):
    names = set(snapshot.modules)
    with pytest.raises(ValueError, match="Unknown module"):
        plan("Does ghost depend on auth?", names)
    with pytest.raises(ValueError, match="exactly"):
        Query.validate(
            {"relation": "direct", "source": "auth", "target": "api", "rule": "custom"},
            names,
        )
    got = answer(Reasoner(snapshot), plan("Does auth depend on api?", names))
    assert got["answer"] is False
    assert got["evidence"] == []


def test_benchmark_and_proof_metrics(snapshot):
    report = evaluate(
        snapshot,
        Reasoner(snapshot),
        ROOT / "evaluation" / "benchmark.json",
        ["symbolic"],
        8,
        "python",
        0,
    )
    assert report["cases"] == 40
    metrics = report["methods"]["symbolic"]["metrics"]
    assert metrics["answer_accuracy"] == metrics["explanation_correctness"] == 1
    assert metrics["unsupported_answer_rate"] == 0


def test_llm_transport_and_all_evaluation_paths(snapshot, tmp_path, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if payload["messages"][0]["content"].startswith("Return a query object"):
                result = {"relation": "direct", "source": "payment", "target": "auth"}
            else:
                context = json.loads(payload["messages"][1]["content"])["context"]
                result = {
                    "answer": True,
                    "evidence": [
                        {
                            "claim": ["direct", "payment", "auth"],
                            "path": ["payment", "legacy" if not context else "auth"],
                        }
                    ],
                }
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"choices": [{"message": {"content": json.dumps(result)}}]}
                ).encode()
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv(
            "GRAPHINSPECT_LLM_URL",
            f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
        )
        monkeypatch.setenv("GRAPHINSPECT_LLM_MODEL", "test")
        assert plan(
            "Does payment directly depend on auth?", set(snapshot.modules), ChatModel()
        ) == (Query("direct", "payment", "auth"))
        data = json.loads((ROOT / "evaluation" / "benchmark.json").read_text())
        benchmark = tmp_path / "small.json"
        benchmark.write_text(json.dumps(data[:1]))
        methods = ["llm-only", "text-rag", "graph-rag", "graphinspect"]
        report = evaluate(
            snapshot, Reasoner(snapshot), benchmark, methods, 8, "python", 0
        )
        assert all(
            report["methods"][method]["metrics"]["answer_accuracy"] == 1
            for method in methods
        )
        assert report["methods"]["llm-only"]["metrics"]["unsupported_answer_rate"] == 1
        assert (
            report["methods"]["graphinspect"]["metrics"]["explanation_correctness"] == 1
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_cli_runs_from_entry_point():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "graphinspect",
            "ask",
            "--engine",
            "python",
            "--repo",
            str(EXAMPLES / "before"),
            "Does api depend on legacy?",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(result.stdout)["answer"] is True
