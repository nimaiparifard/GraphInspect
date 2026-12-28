# GraphInspect for research applications

## CV entry

**GraphInspect — Evidence-Backed Software Architecture Inspection**

Python, Nemo, Datalog, knowledge graphs, LLM query planning

- Built a Python AST pipeline that extracts a software dependency graph with file- and line-level provenance.
- Used recursive Datalog rules in Nemo to derive transitive dependencies and architecture violations, and linked each finding to a source-backed witness.
- Implemented Git snapshot comparison and a validated LLM query planner for dependency, impact, and policy questions.
- Built a regression gate that detects newly introduced architecture violations and exports source-linked dependency witnesses in SARIF.
- Implemented counterfactual dependency analysis to evaluate proposed import removals and explain violations that survive through alternate paths.
- Built a 40-question evaluation harness for symbolic reasoning, LLM-only, Text RAG, graph retrieval, and LLM-planned symbolic execution.

Use two or three bullets where space is limited. Link the repository once it has a public URL. Use the benchmark report for any numerical claim.

## Statement of purpose paragraph

My work with language models and knowledge graphs has led me to ask how an assistant can justify answers about a changing software system. I developed GraphInspect, a prototype that extracts a dependency graph from Python source and uses Nemo to evaluate recursive Datalog rules over that graph. It translates supported questions into a small query language and returns a witness whose steps can be checked against specific import statements and architecture policies. On a synthetic example, the prototype traces three violations to a shared import and shows how removing that import changes both the derived relations and the findings. I would like to study how graph coverage, project evolution, and errors in language-model query planning affect the reliability of this workflow across real repositories.

## Positioning for Knowledge-Driven Inspection

GraphInspect is an independent implementation. In your application, connect your use of a software dependency graph and explicit reasoning to the project's interest in explainable inspection. Use the snapshot comparison to illustrate what a version-aware question looks like. [E3 project description](https://www.perspicuous-computing.science/projects/E3/).

## Interview demo

1. Show the policy that forbids `payment → legacy`, then open `payment.py:1` and `auth.py:1` in the initial fixture.
2. Ask the natural-language violation question. Explain how the planner binds the relation and endpoints and how Nemo evaluates the resulting query over the materialized relations.
3. Show the native trace alongside the source-level witness. Explain why two valid proofs can use different paths when the graph contains alternatives.
4. Simulate removing `auth → legacy` before editing the code. Show the predicted disappearance of four reachable pairs and three violations, then compare the two fixture versions to confirm the same changes.
5. Run the CI gate with the clean snapshot as the baseline and show the three newly detected violations and their source locations in the SARIF report.
6. Open the benchmark report. Describe the pilot as a check of the implementation and evaluation pipeline. Discuss dynamic imports and independent label review when asked about generalization.

## خلاصهٔ فارسی

در اپلای توضیح بده که وابستگی‌ها از خود کد استخراج می‌شوند، قواعد Nemo روی آن‌ها اجرا می‌شوند و هر نتیجهٔ مثبت را می‌توان از روی فایل و شمارهٔ خط بررسی کرد. در دمو نشان بده حذف یک import در نسخهٔ بعد چه اثری بر مسیرهای وابستگی و نقض سیاست‌ها می‌گذارد. برای آمار ارزیابی، دامنهٔ پایلوت و محدودیت‌های آن را از گزارش بنچمارک ذکر کن.
