# GraphInspect research paper outline

## Working title

**Evidence-Backed Question Answering over Versioned Software Dependency Graphs**

## Draft abstract

Software architecture inspection can require combining dependency information across several modules and explaining how changes affect compliance with documented policies. GraphInspect extracts a directed dependency graph from Python source and records the location of each import. A Datalog reasoner materializes transitive dependencies and identifies forbidden reachable pairs. Natural-language questions are translated into validated queries, and positive answers are accompanied by a path linked to source lines and, where applicable, a policy. The prototype supports Git snapshot comparison and provides a pilot benchmark for comparing symbolic execution with language-model baselines. A larger study will examine answer accuracy, witness validity, and failure modes across repositories and versions.

## Research questions

| Question | Comparison and outcome |
|---|---|
| RQ1. How does symbolic execution affect answer reliability under a shared language model? | Compare GraphInspect with graph retrieval under the same model configuration. Measure paired exact accuracy, coverage, and unsupported-answer rate. |
| RQ2. How do errors vary with dependency distance and snapshot changes? | Stratify by shortest witness length, direction, cycles, and whether a policy violation appears or disappears across commits. |
| RQ3. How often do explanation paths survive independent verification? | Replay stated edges against independently reviewed source facts and, for violations, verify the policy endpoints. Measure source-location correctness separately. |

## Method

Represent a snapshot as observed imports `E ⊆ M × M` over modules `M`, and policy pairs `F ⊆ M × M`. Reachability is the least fixed point of the base rule `reachable(x,y) ← depends_on(x,y)` and the step rule `reachable(x,z) ← reachable(x,y) ∧ depends_on(y,z)`. Violations are pairs in `reachable ∩ F`. An impact query returns the incoming reachable pairs for the changed module. A snapshot delta is the set difference of each relation across two independently analyzed Git trees.

The answerer checks that the relation and endpoints returned by the planner belong to the supported vocabulary and snapshot. For a positive answer it reconstructs one shortest witness from observed imports and attaches the original evidence. The reported answer remains conditional on the correctness of the plan and coverage of the extractor. Nemo's native proof is a separate derivation that can be inspected with the `trace` command.

To evaluate a proposed repair, GraphInspect removes a chosen edge set from the extracted graph and recomputes the fixed point. If an earlier witness used one of those edges but the violation persists, the tool returns a surviving witness. A follow-up study could compare these predicted violation deltas with deltas extracted from real commits and measure how often removing a reported import leaves an alternative dependency path.

## Evaluation design

1. Select multiple licensed Python repositories with traceable policies or derive explicit policies with maintainers. Record commit SHAs, source roots, policy origins, and reasons for inclusion. Include sparse and dense graphs, cyclic dependencies, and pairs of commits that change compliance.
2. Freeze prompts, extraction settings, model identifier and settings, retrieval budget, and primary metrics on development repositories. Hold out entire repositories for testing to reduce repeated-module and related-commit leakage.
3. Have reviewers label the intended query, expected answer, and minimum witness length from source and policies independently of GraphInspect. Resolve disagreements and report agreement before adjudication. Include paraphrased questions and ambiguous or unsupported requests.
4. Compare the five pilot methods and add two ablations. Execute independently labeled structured queries as a planner oracle, then hold retrieval context constant while switching between model-generated and symbolic answers. Add a plain BFS variant to isolate engine costs from the semantics of reachability.
5. Report paired accuracy differences with uncertainty intervals suited to repository-level clustering. Show coverage, failure counts, and per-repository estimates alongside aggregate metrics. Separate graph construction and rule materialization from per-query execution. Record total model calls and token cost or local inference settings.
6. Publish the exact dataset, repository commit IDs, policies, prompts, executable version, per-question responses, and validation rules in a versioned artifact where the licenses allow it.

## Reading the pilot

The checked-in benchmark uses one synthetic snapshot with eight modules. Questions are manually specified and the answer labels are stored independently of the reasoner. Some questions share paths, policies, and surface templates, so the 40 items are correlated. The pilot measures behavior on its fixture. Preserve cases where the planner bound the wrong endpoints or the graph retrieval response omitted evidence, even when the response happened to match a boolean label. See the [benchmark protocol and measured results](../evaluation/README.md).

## Threats to validity

- **Construct validity.** A verified path establishes entailment given the extracted graph. It gives limited evidence about runtime behavior, impact severity, or the absence of undocumented dependencies.
- **Internal validity.** The current graph retriever exposes policy pairs and direct edges in a structured form. Text RAG retrieves textual policy documents and code snippets. These inputs differ in representation and coverage. Log retrieved evidence and add the context-matched ablation before attributing differences to symbolic execution.
- **External validity.** The fixture contains English questions about static Python imports. Assess other repositories, repeated versions, unsupported queries, mixed-language systems, and error-prone AST cases before generalizing.
- **Measurement validity.** Current witness evaluation checks asserted edges and policy endpoints. Independent scoring of file and line evidence, review of alternate paths, and human ratings of explanation clarity are separate study outcomes.

## Related work

- Ivliev et al. introduced Nemo as a Datalog rule engine for data-centric reasoning. GraphInspect uses it to run explicit software dependency rules. [Nemo paper](https://doi.org/10.4204/EPTCS.385.35).
- Edge et al. use graph-based retrieval with community summaries for query-focused summarization. The GraphInspect pilot uses a smaller neighborhood retriever over an AST-derived graph. Describe the pilot comparator as graph retrieval and cite the GraphRAG paper for the broader approach. [From Local to Global](https://arxiv.org/abs/2404.16130).
- ArchUnit checks architecture constraints over Java bytecode. It provides a software architecture-testing comparison point for the broader related-work section. [ArchUnit](https://www.archunit.org/).
- The E3 project proposes active rule reasoning that interleaves reasoning with expert corrections to preliminary logical models. A follow-up study could measure how analyst corrections change GraphInspect's answers and evidence over successive inspection rounds. [E3 project description](https://www.perspicuous-computing.science/projects/E3/).
