---
name: create-verification-skill
description: "Generate a project-local verification skill that drives a real surface end to end (CLI, analysis pipeline, service, or app) and captures evidence. Use when a repo has no scripted way to prove behavior, or when asked to make a verify skill."
---

# Create a verification skill

Every serious project needs a scripted way to drive the real surface and prove behavior: launch it, exercise a path a user would take, and capture evidence a reviewer can inspect. This skill generates that as a project-local skill at `.agents/skills/verify-<surface>/`. Write it for an agent that reads it cold, mid-task, with no context on the project.

Adapted from pstack's `create-verification-skill` (MIT) for this harness.

## 1. Interview the repo, not the user

Answer from the codebase; ask only what you cannot observe:

- **Surface:** what does a user touch? A CLI, an analysis pipeline, a library API, a service, a web UI, or several. Pick the primary one and note the rest.
- **Run:** how does it start or execute locally? Prefer the repo's documented command (`uv run`, `make`, `scripts/*`, README quickstart). Note required env vars, inputs, seeds, and data roots.
- **Drive:** how can an agent invoke it? Real entry points first (`python -m pkg`, console scripts, HTTP), then a generic harness (subprocess with fixed args and cwd).
- **Observe:** what evidence exists? Exit code, stdout and stderr, output files, row counts, checksums, rendered images, log lines.
- **Isolate:** can two runs share the same output directory or database file? If not, say so in the generated skill and require a per-run scratch directory.

If the checkout does not run as-is, fix that first or report the exact failure. A skill written against a broken base teaches wrong steps. If a missing fixture blocks startup, the generated skill may create it, mark it as verification scaffolding, and remove it in cleanup.

## 2. Generate the skill

Write `.agents/skills/verify-<surface>/SKILL.md` with YAML frontmatter (`name: verify-<surface>`, plus a description that names the surface and when to use it) and these sections, grounded in the interview with no placeholders:

- **Run:** the exact command, required env, and how to tell it finished successfully. For a pipeline stage, the success signal is the output artifact, not the exit code alone. Include teardown and scratch-directory cleanup.
- **Doctor:** one read-only check that answers "is this checkout worth driving?" Wrong Python version, missing inputs, stale data, unwritable output. An agent runs it first when anything looks off.
- **Drive:** the harness recipe with real commands from this repo, not examples. Use stable handles: module paths, documented flags, fixed output paths.
- **Evidence:** what to capture and where. Proof standards: exercise the real entry point, not an internal helper or a test-only path; capture the action and the resulting state; verify side effects (files written, rows inserted, figures rendered) alongside exit codes. Pin what makes a result comparable: seed, input checksum, row count. A dry-run or a cache hit is not a pass unless the skill names how to tell them apart.
- **Cleanup:** how to tear down scratch state. Never delete evidence. Never kill by process name; kill what you started.
- **Helpers:** every shipped script is executable and its invocation appears in the body.

## 3. Seed the feature map

Create `.agents/skills/verify-<surface>/features/README.md` plus one file per user-facing capability, starting with the top 3 to 5 from commands, docs, or the README. Each feature file answers, from the user's point of view: what it is, how to reach it, how to drive it, and what observable end state proves it works. The four H2 sections are `Sub-features`, `How to get to it (user POV)`, `Driving it with <harness>`, and `Gotchas`. Follow `references/feature-map-example/` for shape.

If a precondition is missing from the fixtures, the journey reports a failure and the reason goes in `Gotchas`. Never weaken the journey to make the map look complete.

For analysis pipelines, a feature is a stage plus its artifact contract: input, command, output path, expected shape (rows, columns, checksum), and the tolerance for numeric drift against a baseline.

## 4. Prove the generated skill

Run its instructions end to end once: run, doctor, drive one mapped feature, capture evidence, clean up. After cleanup, confirm the evidence still exists where the skill says it does. Fix what fails and rerun cleanup after every failed attempt so scratch state does not accumulate. A generated skill that was never executed is a draft.

If you proved it against a stand-in (bundled sample data instead of the full dataset), list every setup step the stand-in skipped. Those stay unverified.

## 5. Keep it honest

When a command, flag, or output path changes, the map drifts. Re-run the doctor before trusting the map, and update the affected feature file in the same change that moved the interface.
