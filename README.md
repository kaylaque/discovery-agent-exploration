# discoveryAgent

Research workspace for exploring **setups** of DiscoveryAgent — an agent orchestrator that helps scientists do discovery work.

A *setup* is one complete configuration of the orchestrator, not a single prompt:

| dimension | what varies |
|---|---|
| topology | one agent; planner + workers; reviewer panel; parallel races; long-running loop |
| roles | which model and reasoning effort fills each seat (planner, worker, critic, synthesizer) |
| tools & memory | literature/database access, code execution, shared notes, handoff format |
| control | how work is decomposed, retried, verified, and stopped |
| evaluation | the task suite and the evidence that proves a setup is better |

The point of the repo is to build several setups, run them against the same scientific tasks, and keep the comparison honest — same tasks, recorded cost, recorded failures — instead of judging orchestration by how good a transcript reads.

### Model routing consideration

For both discovery and evaluation orchestration, consider
`openai-codex/gpt-6.1-terra` at low thinking as the default coding agent. Route
very simple coding tasks to `openai-codex/gpt-6-luna` when appropriate, while
retaining the same verification and independent-evaluation requirements. Record
the task, routing decision, model and reasoning level in each run's trace.
This is a design consideration, not an implemented routing policy or a measured
claim about model quality or cost.

## Status

Synthetic offline pilot in progress. The fixed workflow computes FASTQ summaries and
produces an independently checked report. The OMP/Go adaptive runtime is not verified
or available; confidential execution is not ready. No biological identification is
performed.

The first biological use case is specified but not executable on the current host:
[public ONT community identification](docs/use-cases/public-ont-community.md) records
the protocol, the host admission failure and the unblocking order.

Open questions the first setups must answer:

- Which science tasks can be scored automatically (literature synthesis, data analysis, hypothesis ranking) and which need an expert judge?
- Where does a single strong agent beat any multi-agent topology, and why?
- What is the cheapest topology that still recovers from a wrong branch?

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
```

## Usage

```sh
uv run python -c "import discovery_agent; print(discovery_agent.__version__)"
```

For a bounded synthetic hypothesis cycle using GPT-6.2 Sol at low thinking,
initialize a fresh dummy run and execute:

```sh
uv run discovery-agent dummy-init --root /tmp/discovery-cycle
uv run python scripts/run-ont-hypothesis-loop.py --run /tmp/discovery-cycle \
  --output /tmp/discovery-cycle-evaluator/agent-trace.json
```

The baseline uses bounded host evidence checks. Add `--variant reviewed` to
include an internal reviewer. The trace records calls, evidence, claims and
the stopping reason. This synthetic workflow does not identify organisms or
prove a biological discovery.

### Synthetic pilot protocol

Use only generated dummy inputs; never use confidential data in this pilot.

```sh
uv run discovery-agent dummy-init --root /tmp/discovery-example
uv run discovery-agent preflight --profile public-dummy-hosted --run /tmp/discovery-example
uv run discovery-agent discover --run /tmp/discovery-example --architecture fixed
uv run discovery-agent report --run /tmp/discovery-example
uv run discovery-agent evaluate --run /tmp/discovery-example \
  --oracle /tmp/discovery-example-evaluator/oracle.json --output /tmp/discovery-evaluation.json
```

Choose unused paths; initialization refuses to overwrite existing data. Review the
proposed task, the summary in `artifacts/fastq-summary.json`, each report citation,
and the unresolved organism identity. To check the grader, copy the run to a new
directory, change one report claim to assert an organism identity or change an
evidence path, and evaluate that copy against the original oracle. The relevant
checks must fail. These checks exercise the prototype, not scientific identification
or confidentiality. The oracle is outside the run, but there is no OS-level isolation.

The hosted pilot accepts only the allowlisted synthetic fixture and the configured
GPT-6.2 Sol model. Its tool restrictions are not an OS security boundary.
Confidential preflight returns `confidential execution not ready`.

### Public FASTQ preparation

Preparation is separate from discovery. Once the published FASTQ has been acquired
and sufficient disk reserved, create separate discovery-input and evaluator-only
directories and run:

```sh
uv run python -m discovery_agent.public_data sample \
  --input /acquisition/ERR3152364.fastq.gz \
  --md5 65cb805c21cd478d94e9d7f4c83fa01d --size 14990469480 \
  --reads 100000 --seed 3152364 \
  --output /discovery-input/sample.fastq.gz \
  --evaluator-output /evaluator/sample-provenance.json
```

The command checks the entire compressed file and FASTQ stream before publishing a
neutral-header sample. Its SQLite reservoir uses evaluator-directory scratch space;
the evaluator record contains source identifiers and must not be mounted or exposed
to discovery. This preparation command does not implement filesystem isolation,
provide a database, perform taxonomic analysis, or establish local inference readiness.

## Development

```sh
uv run pytest        # tests
uv run ruff check    # lint
uv run ruff format   # format
```

Layout: library code in `src/discovery_agent/`, tests in `tests/`.

## Skills

Project skills live in `.agents/skills/` and load automatically:

- `show-me-your-work` keeps a `decisions.tsv` trail for long runs. Append rows with
  `.agents/skills/show-me-your-work/scripts/log.sh <log> <phase> <decision> <why> <evidence> <result>`.
- `create-verification-skill` generates `verify-<surface>` skills that drive a real
  entry point and capture evidence.
- `evaluate-agent-setups` guides blinded comparisons of discovery-agent setups.
- `research` investigates questions against primary sources.
- `grill-with-docs` sharpens designs using the `grilling` and `domain-modeling` skills.
- `benchmark-checklist` and `principle-explain-the-number` vet measured results.

- `retro` reviews coding sessions for environment improvements; `writing-for-agents`
  supplies its writing guidance.
- `create-formal-verification-skill`, `maintain-verification-skill`, and
  `maintain-formal-verification-skill` cover verification skill lifecycle.
- `simplified-technical-english` rewrites technical text for clarity; its bundled
  linter is optional.

The evaluation, benchmarking, and number-explanation skills are adapted or copied
from [pstack](https://github.com/cursor/plugins); the research and design skills
are from [mattpocock/skills](https://github.com/mattpocock/skills) (both MIT).
User-level skills also listed for this workspace: `principle-build-the-lever`,
`blast-radius`, `technical-writing`, and `unslop`.

## Conventions (proposed)

- One setup per module under `src/discovery_agent/setups/`, sharing the orchestrator interface; a setup is data (roles, topology, tools) plus the control loop that reads it.
- Every setup records its task suite, per-task cost, and failure modes in `docs/setups/<name>.md` so runs are comparable months later.
- Evaluation harness lives outside the setups: a setup cannot score itself.
