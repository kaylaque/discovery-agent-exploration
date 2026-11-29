---
name: show-me-your-work
description: "Keep a reviewable decision trail for long or unattended analysis work: one TSV row per decision with evidence a reviewer can resolve. Use for multi-panel runs, overnight jobs, or any result someone else must trust."
---

# Show me your work

Keep one canonical log. Adapted from pstack's `show-me-your-work` (MIT) for this harness and for research runs.

## Format

A single TSV file, one row per decision. Cells stay on one line. Evidence is a pointer, not prose.

Columns:

- **ts.** ISO8601 UTC timestamp.
- **phase.** Workstream: `start`, `data`, `analysis`, `figure`, `review`.
- **decision.** What was chosen or done, one line.
- **why.** The reason in plain words. If a principle drove it, say it plainly.
- **evidence.** A path, commit SHA, row count, checksum, or artifact. Never a paragraph.
- **result.** The outcome: `VERIFIED`, `NOT VERIFIED`, `INCONCLUSIVE`, `reverted`, `open`.

```
ts	phase	decision	why	evidence	result
2026-11-28T04:10:00Z	data	pinned the Census vintage to 2023 ACS 1-year	paper's E6 uses 2023 premiums	inputs/economics/acs2023.csv sha256:9f3c…	VERIFIED
2026-11-28T05:02:00Z	analysis	used a 15-bin PIT histogram	matches the paper's bin count	outputs/A12/pit.json 15 bins	VERIFIED
2026-11-28T06:44:00Z	analysis	dropped galaxies with z_err > 0.5	otherwise PIT is dominated by fits that did not converge	reports/upstream-filter.md 1,204 of 48,912 removed	INCONCLUSIVE
```

## Logging a row

Write each entry as you would tell a colleague what you did. Concrete action, plain words.

Use `scripts/log.sh <logfile> <phase> <decision> <why> <evidence> <result>`. It stamps `ts`, writes the header on first use, strips stray tabs and newlines, and prefixes cells starting with `=`, `+`, `-`, or `@` so a spreadsheet does not run them as formulas.

Log decision points and checkpoints, not every action: a fork chosen, a unit completed with its verification result, a pivot or revert with its trigger, a blocker surfaced. For iteration loops, one row per iteration.

A run is one agent conversation. When a run adds to an existing log, its first row has phase `start` and names the rows it did not write.

## Evidence rules for research runs

Rows that support a reported number carry the inputs to reproduce it:

- data: file path plus row count, and a checksum or mtime when the producer is not versioned
- analysis: command line, seed, and output path
- figure: panel ID, source table, and rendered artifact path

A row whose evidence is only a claim is not evidence. Replace it or mark the result `INCONCLUSIVE`.

## Where it lives

Default to `decisions.tsv` in the work directory; use `.audit/<task-slug>.tsv` when several efforts run at once. Keep it out of git unless a reviewer needs the trail to trust the result.

## Rules

- Append-only. A wrong call gets a new row that supersedes it. Never edit or delete history.
- Prefer evidence produced by committed scripts over hand-made one-offs.

## Audit the log before handing back

Walk this run's rows against what actually happened, using `history://` for the session transcript and the artifacts on disk. Check that:

- every row maps to a real decision or action
- every evidence pointer resolves and shows what the row claims
- a fork, pivot, or abandoned approach that shaped the work is logged

Correct the log, not the story. A row that records neither a real decision nor a real action gets a superseding row with what happened.

## Cross-model review of the trail

Before handing back, spawn a reviewer subagent that did not do the work. If the harness exposes more than one model, pick a different family; otherwise use a fresh subagent with no memory of the run and say that the model check did not run.

The reviewer reads the log and the session history, then flags:

- decisions logged with weak or absent evidence
- verification steps claimed without proof
- choices that look risky in hindsight
- gaps a reader would miss on a casual skim

Every reply for a run that produced a trail ends with an **Attention** section. Name the reviewer, then list each flag with its row. `No flags` is valid; omitting the reviewer is not.

## Reviewing the trail

Read top to bottom, follow the evidence pointers, spot-check. GitHub renders a committed TSV as a table. `column -s$'\t' -t decisions.tsv` renders it in a terminal.
