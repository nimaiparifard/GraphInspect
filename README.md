# GraphInspect

GraphInspect inspects the architecture of Python repositories. It extracts a directed dependency graph from static imports, runs Datalog rules in Nemo, and links inferred dependencies and policy violations to source locations. It can compare snapshots and translate natural-language questions into validated graph queries.

```mermaid
flowchart LR
    A["Python working tree or Git commit"] --> B["AST extraction"]
    B --> C["Modules, imports, file and line evidence"]
    D["Architecture policies"] --> E["Nemo Datalog"]
    C --> E
    Q["Question"] --> P["Template or LLM query planner"]
    P --> V["Validate relation and module names"]
    V --> R["Query entailed relations"]
    E --> R
    C --> R
    R --> X["Answer, path, source lines, policy"]
    E --> Y["Snapshot diff, CSV, RDF, Neo4j"]
```

## Run the demo

Use Python 3.11 or later. Download and unpack Nemo 0.10.1 for your platform and set `GRAPHINSPECT_NMO` to the executable if it is outside your PATH. PowerShell defines `nmo` as an alias, so invoke Nemo as `nmo.exe` when calling it directly. [Nemo releases](https://github.com/knowsys/nemo/releases/tag/v0.10.1), [Nemo CLI documentation](https://knowsys.github.io/nemo-doc/installation/cli/).

```powershell
python -m pip install -e .
$env:GRAPHINSPECT_NMO = 'C:\path\to\nmo.exe'
```

The CLI also runs as `python -m graphinspect`. Use `--engine python` for offline execution without the Nemo binary. The Python engine implements the same positive-length reachability and policy join. Native proof traces require Nemo.

## Example runs

These examples were run with Nemo 0.10.1 against the included fixtures. The JSON excerpts show selected fields from the actual CLI output.

### List architecture violations

```powershell
graphinspect inspect --repo examples/before --policies examples/policies.json
```

```json
{
  "answer": [
    ["api", "legacy"],
    ["orders", "legacy"],
    ["payment", "legacy"]
  ],
  "summary": "3 matching pair(s) in this snapshot."
}
```

### Explain one violation

```powershell
graphinspect ask --repo examples/before --policies examples/policies.json "Does payment violate the policy against legacy?"
```

```json
{
  "answer": true,
  "evidence": [
    {
      "path": ["payment", "auth", "legacy"],
      "imports": [
        {"source": "payment", "target": "auth", "sites": [{"path": "payment.py", "line": 1}]},
        {"source": "auth", "target": "legacy", "sites": [{"path": "auth.py", "line": 1}]}
      ],
      "policy": {
        "source": "payment",
        "target": "legacy",
        "reason": "Payment must stay independent of the legacy authentication bridge."
      }
    }
  ]
}
```

### View the native Nemo trace

```powershell
graphinspect trace --repo examples/before --policies examples/policies.json violation payment legacy
```

The decoded `trace` field uses the IDs `7 = payment`, `2 = auth`, and `4 = legacy` from `term_to_module`.

```text
violation(7, 4) :- reachable(7, 4), forbidden_dependency(7, 4) .
 ├─ reachable(7, 4) :- reachable(7, 2), depends_on(2, 4) .
 │  ├─ reachable(7, 2) :- depends_on(7, 2) .
 │  │  └─ depends_on(7, 2)
 │  └─ depends_on(2, 4)
 └─ forbidden_dependency(7, 4)
```

### Find modules potentially affected by a change

```powershell
graphinspect ask --repo examples/before --policies examples/policies.json "What would a change to legacy impact?"
```

```json
{
  "answer": [
    ["api", "legacy"],
    ["auth", "legacy"],
    ["orders", "legacy"],
    ["payment", "legacy"]
  ],
  "summary": "4 matching pair(s) in this snapshot."
}
```

### Compare two snapshots

```powershell
graphinspect diff --repo examples/before --after-repo examples/after --policies examples/policies.json
```

```json
{
  "changed_modules": ["auth"],
  "imports": {
    "removed": [
      ["auth", "legacy"]
    ]
  },
  "violation_delta": {
    "added": [],
    "removed": [
      ["api", "legacy"],
      ["orders", "legacy"],
      ["payment", "legacy"]
    ]
  }
}
```

Removing the `auth → legacy` import resolves all three findings. The full diff includes the earlier witness for each resolved violation.

## Check architecture in CI

Use `check` to turn a policy violation into a failing build. With a baseline, the gate blocks newly violated module pairs and reports existing and resolved pairs separately. A full check blocks every violation in the candidate. A parse failure or an invalid relative import in either snapshot marks the check incomplete.

```powershell
graphinspect check --repo examples/before --baseline-repo examples/after --policies examples/policies.json --sarif outputs/regression.sarif
$LASTEXITCODE
```

In the fixture run, the process exits with `1`. The output contains these fields.

```json
{
  "status": "failed",
  "mode": "regression",
  "blocking_violations": [
    ["api", "legacy"],
    ["orders", "legacy"],
    ["payment", "legacy"]
  ]
}
```

SARIF assigns each blocking pair a stable fingerprint and records a file and line for each edge of its witness. The JSON report also includes every observed import site on that path. [OASIS SARIF 2.1.0 specification](https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/sarif-v2.1.0-os.html).

| Exit code | Meaning |
|---|---|
| `0` | Policy gate passed |
| `1` | One or more violations block the gate |
| `2` | The analysis is incomplete or the command could not finish |

For pull requests, provide a base commit available in the checkout. The default candidate is the working tree. Set `--ref` to analyze a specific candidate commit. Both snapshots use the supplied policies unless you provide `--baseline-policies` to compare policy revisions. A pair that remains forbidden and reachable in both snapshots counts as existing, even if its witness changes.

```powershell
graphinspect check --repo . --engine python --baseline-ref origin/main --policies .github/architecture-policy.json --output outputs/architecture.json --sarif outputs/architecture.sarif
```

The [GitHub Actions workflow](.github/workflows/ci.yml) tests the package on Ubuntu and Windows and runs a full check against [GraphInspect's architecture policies](.github/architecture-policy.json). The architecture job attaches JSON and SARIF as workflow artifacts.

## Simulate a dependency change

Use `simulate` to remove one or more directed edges from an in-memory copy of the snapshot and recompute reachability. Each removal models eliminating all observed import sites for that pair. Repeat `--remove-import SOURCE TARGET` to evaluate a group of edits together.

```powershell
graphinspect simulate --repo examples/before --policies examples/policies.json --remove-import auth legacy
```

```json
{
  "hypothetical": true,
  "violation_delta": {
    "added": [],
    "removed": [
      ["api", "legacy"],
      ["orders", "legacy"],
      ["payment", "legacy"]
    ]
  },
  "remaining_violations": [],
  "rerouted_violations": []
}
```

If a previous witness used a removed edge and the violation remains reachable, `rerouted_violations` shows the previous path and a surviving witness with source locations. The result estimates graph-level effects under the proposed changes.

## Inspect your repository

- Set `--repo` to a repository directory. Use `--source-root src` for a source-layout package or `--ref <commit-ish>` to read a Git tree without switching the working copy. A Git inspection uses the repository root and honors committed Python files, while a directory inspection reads files on disk.
- Copy [the example policies](examples/policies.json) and name exact modules in each `source` and `target` field. Omitting `--policies` gives an empty policy set. Each policy needs a `reason`.
- Use `--output outputs/result.json` to save a JSON result. Diagnostics surface parse failures and policy endpoints missing from the snapshot.

```powershell
graphinspect query --repo . --source-root src reachable --target my_package.storage
graphinspect diff --repo . --source-root src --ref HEAD~1 --after-ref HEAD --policies policies.json
```

| Relation | Meaning |
|---|---|
| `direct` | An explicit local import from one module to another |
| `reachable` | A path of at least one import, including direct edges and paths through cycles |
| `violation` | A reachable pair declared forbidden in the policy file |

Bind both endpoints for a boolean, just the source for outgoing pairs, just the target for incoming pairs, or neither for all matching pairs. Impact binds the target to the changed module, thereby returning its potential dependents. Offline English templates include “Does api depend on legacy?”, “What does api directly depend on?”, “What would a change to legacy impact?”, and “List all architecture violations.” A positive result includes one deterministic shortest witness and all observed import sites along that path. The Nemo trace may choose a different valid derivation.

## Optional LLM planner

Set the endpoint to a chat-completions API and choose its model ID. Set `GRAPHINSPECT_LLM_KEY` through your environment if authentication is required. The planner transmits the question and module names to the endpoint, then validates the resulting relation and endpoints before querying the reasoner. Evaluation with Text RAG or Graph RAG sends relevant source or graph context to the configured endpoint.

```powershell
$env:GRAPHINSPECT_LLM_URL = 'http://127.0.0.1:8080/v1/chat/completions'
$env:GRAPHINSPECT_LLM_MODEL = 'your-model-id'
graphinspect ask --repo examples/before --policies examples/policies.json --planner llm "Does payment violate the policy against legacy?"
```

## Export the graph

```powershell
graphinspect export --repo examples/before --policies examples/policies.json --format json --output outputs/graph.json
graphinspect export --repo examples/before --policies examples/policies.json --format csv --destination outputs/csv
graphinspect export --repo examples/before --policies examples/policies.json --format rdf --destination outputs/graph.nt
python -m pip install -e '.[neo4j]'
graphinspect export --repo examples/before --policies examples/policies.json --format neo4j --project demo
```

Neo4j export uses `GRAPHINSPECT_NEO4J_URI`, `GRAPHINSPECT_NEO4J_USER`, `GRAPHINSPECT_NEO4J_PASSWORD`, and optionally `GRAPHINSPECT_NEO4J_DATABASE`. The user must have permission to create the two uniqueness constraints and write snapshot data. Publication is keyed by project name and snapshot fingerprint. Retrying an export with the same project and snapshot reuses its nodes and relationships.

```cypher
MATCH (s:GraphInspectSnapshot {project: 'demo'})-[:CONTAINS]->(a)-[:VIOLATES]->(b)
RETURN s.fingerprint AS snapshot, a.name AS source, b.name AS forbiddenTarget
ORDER BY source, forbiddenTarget
```

CSV records each import site separately. RDF uses the N-Triples format and includes import sites and policy reasons. [W3C N-Triples](https://www.w3.org/TR/n-triples/).

## Evaluation and documentation

```powershell
python -m pip install -e '.[dev]'
python -m pytest -q
graphinspect evaluate --repo examples/before --policies examples/policies.json --benchmark evaluation/benchmark.json --output outputs/symbolic.json
graphinspect evaluate --repo examples/before --policies examples/policies.json --benchmark evaluation/benchmark.json --methods llm-only text-rag graph-rag symbolic graphinspect --output outputs/comparison.json
```

The 40-question fixture includes direct dependencies, reverse lookup, multi-hop paths, and forbidden-pair checks. In the local pilot, the template planner with Nemo answered 40/40 questions correctly. The Qwen planner with Nemo answered 29/40 correctly and selected the exact intended query in 22/40 cases. All questions come from a single synthetic development snapshot. The five-method run requires an LLM endpoint. Nemo coverage in the tests requires the binary on PATH or `GRAPHINSPECT_NMO`.

- [PhD and research applications](docs/APPLICATION.md)
- [Paper outline and follow-up experimental design](docs/PAPER.md)
- [Benchmark protocol and results](evaluation/README.md)

## Scope

A finding is an entailment over the extracted graph and configured policies. Python imports found inside conditionals or functions count as potential dependencies. Dynamic imports, namespace package initialization chains, runtime call graphs, and deployment-level dependencies are outside the current model. A missing entailment means the extracted data and rules produced no matching pair. The analysis materializes the full reachability relation, which can grow quadratically with module count.
