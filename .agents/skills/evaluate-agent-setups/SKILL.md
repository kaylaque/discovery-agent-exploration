---
name: evaluate-agent-setups
description: Design and run a blinded, evidence-backed comparison of discovery-agent setups, prompts, or models. Use when evaluating agent behavior or comparing orchestrator configurations.
---

# Evaluate agent setups

Adapted from [pstack's eval playbook](https://github.com/cursor/plugins/blob/main/pstack/skills/poteto-mode/playbooks/eval.md) for this repository. This is an experiment procedure, not an evaluator or an isolation boundary. Follow the project's execution and data policies; the current pilot uses synthetic inputs and is not confidential execution or biological identification.

## Design before running

1. Define the decision, variants, task suite, success criteria, and 3–6 concrete scoring criteria. Fix the rubric before examining candidate outputs. Identify which criteria can be checked against an independent oracle and which need expert judgment.
2. Use the same tasks, inputs, tool access, budgets, and stopping conditions for each setup except for the intended variant. Record model, reasoning effort, versions, seeds, task inputs, costs, failures, and stopping reasons. Plan repeated trials when variability matters; report the sample size and spread.
3. Keep the evaluator, rubric, reference answers, and oracle outside candidate-visible inputs. Separate output directories per run. Directory separation alone is not security isolation; do not claim confidentiality or isolation without an enforced boundary.
4. Candidate prompts should resemble ordinary user requests. Do not tell candidates they are being compared or ask them to self-report which skills they used. Avoid evaluation-revealing names in candidate-visible paths and prompts where doing so does not interfere with the real task.

## Run and judge

1. Run each variant on the same tasks using the project's real entry points and permitted data. Save output artifacts and traces, including failed or incomplete runs; never silently discard them. If a required runtime, model, input, or independent evaluator is unavailable, report the comparison as blocked rather than substituting a stand-in without disclosure.
2. Apply independent deterministic checks where available. For judgment-based criteria, blind outputs and labels so the judge cannot see variant or model identity; score all variants on the same rubric in one pass. Use an independent judge, preferably from a different model family when available, and disclose when it is not. Inspect the outputs and evidence yourself; investigate disagreements without changing the rubric after seeing results.
3. Verify actual behavior from traces and artifacts rather than candidate self-report. Check evidence paths and citations against their sources. Record the evidence supporting each score, including uncertain or unsupported scientific claims. Do not infer biological identity from the synthetic pilot.

## Report

State the variants, task suite, rubric, per-task outcomes, failure counts, costs, repetitions and spread, judge and blinding method, and links to the underlying artifacts. Separate measured results from interpretation and flag missing evidence, possible contamination, judge limitations, and any unequal conditions. Recommend a setup only when the evidence supports the decision; otherwise report the comparison as inconclusive. For measured numbers, also use `principle-explain-the-number`.
