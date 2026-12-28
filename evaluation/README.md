# GraphInspect pilot benchmark

[benchmark.json](benchmark.json) freezes 40 English questions and hand-written structured queries and labels for [examples/before](../examples/before). Each case has an ID, a question, a relation with optional endpoints, the expected boolean or exact pair set, and a multi-hop flag. The benchmark has 12 direct, 14 forward reachability, 6 incoming reachability, and 8 policy questions. The 15 multi-hop cases have at least one expected pair whose minimum path length exceeds one. A positive reachability query can also be satisfied by a direct edge.

## Methods

| Method | Input to the answerer |
|---|---|
| LLM-only | Natural-language question and task instructions |
| Text RAG | Question and lexical retrieval over source files and textual policy documents |
| Graph RAG | Question, direct edges, and forbidden pairs within a bounded local module neighborhood |
| Symbolic | Template-based planner, reasoner, and deterministic witness generator |
| GraphInspect | LLM planner, validated graph query, reasoner, and deterministic witness generator |

Text retrieval ranks document identifiers and word overlap. Graph retrieval seeds from names mentioned in the question, traverses both edge directions up to two hops, and returns the induced direct subgraph with up to the configured number of nodes. The default budget of eight applies to documents in Text RAG and nodes in Graph RAG. These units do not guarantee matched prompt sizes.

## Metrics

- **Answer accuracy** is exact boolean or exact set match over all items. Errors and invalid outputs count as incorrect.
- **Coverage** is the fraction of cases with a scorable answer. Explicit abstentions and malformed responses remain in the denominator.
- **Rule compliance** is the fraction of scorable violation questions containing no false positive violation. A response can satisfy this metric while omitting true violations.
- **Unsupported-answer rate** is the fraction of scorable responses with at least one positive claim lacking a valid witness. Empty and negative responses contribute zero to the numerator.
- **Explanation correctness** is the fraction of predicted positive claims with valid witnesses. The scorer checks path connectivity, endpoints, the one-edge condition for direct claims, and policy membership for violations. It verifies against the extracted graph. This metric is undefined when a method predicts no positive claims.
- **Multi-hop accuracy** is exact answer accuracy restricted to the tagged subset.
- **Plan accuracy** is exact relation and endpoint match for the two planners, counting errors as incorrect. The report also includes the fraction of questions with both a correct answer and a correct plan.
- **Latency** reports mean and median query time, including local model calls, and one shared setup time for parsing and materialization. Query timing excludes setup.

## Reproduce

Run the commands below from the repository root with Nemo 0.10.1 selected. Set `GRAPHINSPECT_NMO` if needed. The first run uses no model. Set `GRAPHINSPECT_LLM_URL` and `GRAPHINSPECT_LLM_MODEL` for the five-method comparison. Each JSON report includes per-question expected and returned values, witnesses, errors, and timing for audit.

```powershell
python -m graphinspect evaluate --repo examples/before --policies examples/policies.json --benchmark evaluation/benchmark.json --output outputs/symbolic.json
python -m graphinspect evaluate --repo examples/before --policies examples/policies.json --benchmark evaluation/benchmark.json --methods llm-only text-rag graph-rag symbolic graphinspect --output outputs/comparison.json
```

## Run configuration

The local five-method pilot uses Nemo 0.10.1, Python 3.11, and Ollama 0.10.1 with `qwen2.5:7b-instruct` (model ID `845dbda0ea48`, Q4_K_M) on an RTX 5070. LLM requests use temperature zero and a 1,024-token generation cap. The warm-up question runs before the timed evaluation. The benchmark file SHA-256 is `3adf07e0716e8089155bce703af3386b88f66223bbad615a5af98f036f467ad8`.

All cases match the documented offline question grammar and are drawn from the same graph. The fixture was used during prompt development. Accuracy therefore measures this development pilot. Compare coverage alongside accuracy to see the effect of abstentions and malformed outputs.

## Measured pilot results

| Method | Exact answers | Coverage | Multi-hop exact | Unsupported answers among scorable responses | Valid witnesses among positive claims | Median query |
|---|---:|---:|---:|---:|---:|---:|
| LLM-only | 1/40 | 2/40 | 0/15 | 0/2 | Undefined | 204.6 ms |
| Text RAG | 9/40 | 27/40 | 2/15 | 11/27 | 0/14 | 416.0 ms |
| Graph RAG | 12/40 | 36/40 | 2/15 | 14/36 | 3/26 | 238.4 ms |
| Symbolic | 40/40 | 40/40 | 15/15 | 0/40 | 42/42 | 0.012 ms |
| GraphInspect | 29/40 | 39/40 | 6/15 | 2/39 | 29/32 | 246.3 ms |

GraphInspect selected the exact intended plan in 22/40 cases. On R01, the model selected a direct-edge check for a question about reachability. On I01, it bound `legacy` as the source and queried its outgoing dependencies. The intended plan bound `legacy` as the target to find potential dependents. On R10 it selected the direct relation and still returned the correct boolean because the expected pair was one edge apart. The LLM-only model abstained on 37 cases and produced no positive claims. Its zero unsupported answers over two scorable responses reflects its low coverage.

Shared parsing and Nemo materialization took 36.9 ms. The raw report includes the five sets of outputs, rule compliance, exact plans, errors, and timing for each question. [Pilot results JSON](pilot-results.json).
