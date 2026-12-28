import csv
import json
import os
from pathlib import Path
from urllib.parse import quote

from .reasoning import Reasoner

NS = "https://w3id.org/graphinspect/vocab#"


def graph_data(reasoner: Reasoner) -> dict:
    snapshot = reasoner.snapshot
    return {
        "snapshot": snapshot.fingerprint,
        "modules": [
            {"name": name, "path": path}
            for name, path in sorted(snapshot.modules.items())
        ],
        "imports": [
            {
                "source": a,
                "target": b,
                "sites": [{"path": site.path, "line": site.line} for site in sites],
            }
            for (a, b), sites in sorted(snapshot.edges.items())
        ],
        "reachable": [
            {"source": a, "target": b} for a, b in sorted(reasoner.facts.reachable)
        ],
        "policies": [
            {"source": a, "target": b, "reason": reason}
            for (a, b), reason in sorted(snapshot.policies.items())
        ],
        "violations": [
            {"source": a, "target": b} for a, b in sorted(reasoner.facts.violations)
        ],
        "diagnostics": list(snapshot.diagnostics),
    }


def export_csv(data: dict, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    tables = {
        "modules": (["name", "path"], data["modules"]),
        "imports": (
            ["source", "target", "path", "line"],
            [
                {"source": row["source"], "target": row["target"], **site}
                for row in data["imports"]
                for site in row["sites"]
            ],
        ),
        "policies": (["source", "target", "reason"], data["policies"]),
        "reachable": (["source", "target"], data["reachable"]),
        "violations": (["source", "target"], data["violations"]),
    }
    for name, (fields, rows) in tables.items():
        with (directory / f"{name}.csv").open(
            "w", newline="", encoding="utf-8"
        ) as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)


def export_rdf(data: dict, file: Path) -> None:
    base = f"urn:graphinspect:{data['snapshot']}:"
    triples = []

    def module(name: str) -> str:
        return f"<{base}module:{quote(name, safe='')}>"

    def literal(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    def emit(subject: str, predicate: str, obj: str) -> None:
        triples.append(f"{subject} <{NS}{predicate}> {obj} .")

    for item in data["modules"]:
        node = module(item["name"])
        emit(node, "moduleName", literal(item["name"]))
        emit(node, "sourcePath", literal(item["path"]))
    for table, predicate in (
        ("imports", "dependsOn"),
        ("reachable", "reachable"),
        ("policies", "forbiddenDependency"),
        ("violations", "violation"),
    ):
        for index, row in enumerate(data[table]):
            source, target = module(row["source"]), module(row["target"])
            emit(source, predicate, target)
            if table == "policies":
                policy = f"<{base}policy:{index}>"
                emit(policy, "source", source)
                emit(policy, "target", target)
                emit(policy, "reason", literal(row["reason"]))
            if table == "imports":
                for site_index, site in enumerate(row["sites"]):
                    evidence = f"<{base}import:{index}:{site_index}>"
                    emit(evidence, "source", source)
                    emit(evidence, "target", target)
                    emit(evidence, "sourcePath", literal(site["path"]))
                    emit(
                        evidence,
                        "line",
                        f'"{site["line"]}"^^<http://www.w3.org/2001/XMLSchema#integer>',
                    )
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("\n".join(triples) + "\n", encoding="utf-8")


def publish_neo4j(data: dict, project: str) -> None:
    if not project.strip():
        raise ValueError("Neo4j project name cannot be empty")
    uri, user, password = (
        os.environ.get(f"GRAPHINSPECT_NEO4J_{name}")
        for name in ("URI", "USER", "PASSWORD")
    )
    if not uri or not user or not password:
        raise ValueError(
            "Set GRAPHINSPECT_NEO4J_URI, GRAPHINSPECT_NEO4J_USER and GRAPHINSPECT_NEO4J_PASSWORD"
        )
    try:
        from neo4j import GraphDatabase
    except ImportError as error:
        raise ValueError("Install graphinspect[neo4j] to publish a snapshot") from error

    snapshot = json.dumps([project, data["snapshot"]], separators=(",", ":"))
    paths = {module["name"]: module["path"] for module in data["modules"]}
    names = paths.keys() | {
        row[key] for row in data["policies"] for key in ("source", "target")
    }
    nodes = [{"name": name, "path": paths.get(name)} for name in sorted(names)]

    def write(tx):
        tx.run(
            """
            MERGE (s:GraphInspectSnapshot {id: $snapshot})
            SET s.project = $project, s.fingerprint = $fingerprint
            WITH s UNWIND $nodes AS row
            MERGE (n:GraphInspectModule {snapshot: $snapshot, name: row.name})
            SET n.path = row.path
            MERGE (s)-[:CONTAINS]->(n)
        """,
            snapshot=snapshot,
            project=project,
            fingerprint=data["snapshot"],
            nodes=nodes,
        ).consume()
        for table, relation, properties in (
            (
                "imports",
                "DEPENDS_ON",
                "SET r.paths = [site IN row.sites | site.path], "
                "r.lines = [site IN row.sites | site.line]",
            ),
            ("reachable", "REACHABLE", ""),
            ("policies", "FORBIDDEN", "SET r.reason = row.reason"),
            ("violations", "VIOLATES", ""),
        ):
            tx.run(
                f"""
                UNWIND $rows AS row
                MATCH (a:GraphInspectModule {{snapshot: $snapshot, name: row.source}})
                MATCH (b:GraphInspectModule {{snapshot: $snapshot, name: row.target}})
                MERGE (a)-[r:{relation}]->(b)
                {properties}
            """,
                snapshot=snapshot,
                rows=data[table],
            ).consume()

    try:
        with GraphDatabase.driver(uri, auth=(user, password)) as driver:
            with driver.session(
                database=os.environ.get("GRAPHINSPECT_NEO4J_DATABASE")
            ) as session:
                session.run(
                    "CREATE CONSTRAINT graphinspect_snapshot_id IF NOT EXISTS "
                    "FOR (s:GraphInspectSnapshot) REQUIRE s.id IS UNIQUE"
                ).consume()
                session.run(
                    "CREATE CONSTRAINT graphinspect_module_id IF NOT EXISTS "
                    "FOR (n:GraphInspectModule) REQUIRE (n.snapshot, n.name) IS UNIQUE"
                ).consume()
                session.execute_write(write)
    except Exception as error:
        raise ValueError(f"Neo4j publication failed: {error}") from error
