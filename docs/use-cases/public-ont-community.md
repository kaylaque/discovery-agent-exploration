# Public ONT community identification: benchmark protocol

**Status: not executed on public data.** The synthetic pilot is implemented. The
`discovery_agent.public_data` preparation command now validates source byte size,
MD5 and FASTQ records, and performs disk-backed, seeded reservoir sampling with
neutral read headers. Its tests use synthetic input; no public FASTQ has been
downloaded, analyzed, or evaluated using this command.

On 2026-11-28 ENA reported 14,990,469,480 compressed bytes and MD5
`65cb805c21cd478d94e9d7f4c83fa01d`. HTTPS requests to the ENA FASTQ endpoint
and an alternate EBI mirror timed out; the author reference endpoint returned
HTTP 200 with the published size and MD5 ETag. The inspected development host
had approximately 24 GB free and 16 GiB RAM; `kraken2`, `minimap2`, and `flye`
were not on PATH, local inference endpoints on ports 11434 and 8000 did not
respond, and the Docker CLI could not reach its daemon. These observations do
not establish the configuration of the later RTX host. Full input plus the
author-described 30 GB broad Kraken database alone exceeds available disk on
this inspected host. No biological result or confidential readiness follows.

## 1. Research question and provenance

A fictional researcher has received long-read sequencing data from an unknown microbial sample and asks:

1. What organisms are present?
2. What evidence supports their presence?
3. Where is the identification ambiguous?
4. What genome components can be recovered?
5. What additional work is required for stronger claims?

The scenario is fictional: the actual material is a deliberately constructed mock community, not an accidental contamination incident. The evaluator knows the source; discovery must not receive this document or the expected composition.

### Source record (evaluator only)

- [Loman Lab mock community study and author composition](https://lomanlab.github.io/mockcommunity/); [author database notes](https://lomanlab.github.io/mockcommunity/mc_databases.html).
- [ENA run metadata](https://www.ebi.ac.uk/ena/portal/api/filereport?accession=ERR3152364&result=read_run&fields=run_accession,study_accession,sample_accession,experiment_accession,library_strategy,library_source,library_selection,instrument_model,instrument_platform,read_count,base_count,fastq_bytes,fastq_md5,fastq_ftp,first_public,library_layout): ERR3152364, study PRJEB29504, experiment ERX3181441, sample SAMEA5065621; GridION, OXFORD_NANOPORE, SINGLE, WGS, METAGENOMIC, RANDOM; 3,491,390 reads and 14,382,711,098 bases. Published compressed size: 14,990,469,480 bytes; MD5 `65cb805c21cd478d94e9d7f4c83fa01d`.
- [FASTQ HTTPS endpoint](https://ftp.sra.ebi.ac.uk/vol1/fastq/ERR315/004/ERR3152364/ERR3152364.fastq.gz) previously returned HTTP 200 and the stated content length. Endpoint availability is not downloaded integrity.
- [Combined isolate assemblies](https://nanopore.s3.climb.ac.uk/mockcommunity/v2/Zymo-Isolates-SPAdes-Illumina.fasta) previously returned HTTP 200 and 71,433,493 bytes; author-published MD5 `e7b60972c37869e0e91513a06bdf9d33`. The endpoint observation is not local validation.
- Authors describe an even mock community, sequenced on GridION for 48 hours, with approximately 5.3 kbp read-length N50 and median Q 10.3. These are historical author-reported metrics, not locally recomputed results.
- Preserve author attribution and source and [CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/) records in the evaluator archive and any externally released benchmark results; observe licenses for all other tools and databases too.

The author names are *Bacillus subtilis*, *Cryptococcus neoformans x Cryptococcus deneoformans*, *Enterococcus faecalis*, *Escherichia coli*, *Lactobacillus fermentum*, *Listeria monocytogenes*, *Pseudomonas aeruginosa*, *Saccharomyces cerevisiae*, *Salmonella enterica*, and *Staphylococcus aureus*. Preserve these verbatim in the evaluator truth record; separately record the frozen current taxonomy, identifiers and synonyms. Keep the Cryptococcus hybrid designation explicit rather than coercing it to an ordinary species.

## 2. Acquisition and admission

All preparation occurs outside discovery. Acquire the FASTQ and author isolate panel resumably over HTTPS, retain the source responses and provenance, and verify exact byte sizes and published MD5s above. Calculate and record SHA-256 for every retained input. A changed size or checksum, inaccessible reference, incomplete download, or corrupt gzip fails admission until provenance is reconciled; do not silently substitute data. Do not download FAST5 for this FASTQ use case.

Stream-validate complete FASTQ records, sequence/quality lengths and gzip integrity, and count actual reads and bases. Explain and reconcile any mismatch with ENA before proceeding. Record the actual counts and validation implementation/version. Measure decompressed FASTQ size by streaming rather than assuming a compression ratio.

Before baseline, inventory host OS and hardware, available disk and RAM; local model identifier, quantization, checksum and launch method; executables and versions, checksums, licenses and launch methods; and broad database snapshot, checksum, taxonomy release, license, domain coverage and disk footprint. Freeze the approved installations and database snapshot for both variants. The broad database must cover bacteria, archaea, fungi and other supported microbial groups, not be mock-specific; explicitly verify fungal reference coverage. Kraken2 for screening, minimap2 for corroborating alignments and metaFlye for optional assembly are candidates, not claims of installation or suitability. Missing required executables or fungal references fails readiness rather than narrowing the question.

Reserve disk for the retained compressed input, measured neutral FASTQ copy, database/model storage, and a scratch quota explicitly assigned from remaining available space. Before baseline, record fixed per-run wall-time, memory, CPU/thread and scratch limits based on this host; use identical limits for both variants, including all agent and subprocess activity. Run local-model and tool loading preflight within those limits. A load failure fails readiness; no hosted replacement. Attempt assembly only within the recorded budget; an exceeded limit is an execution outcome, not a recovered genome.

## 3. Discovery boundary and isolation

Use separate acquisition, discovery and evaluator roots. Discovery receives only `inputs/sample.fastq.gz`, sanitized sequencing metadata, the research question below, approved local tools, a broad reference database, the generic local model, and an empty run-specific writable directory. Mount input, tools, database and model read-only. Never mount host home, acquisition or evaluator roots, or shared agent memory. Generic reference taxonomy is permitted; the expected answer is not.

Discovery-facing input template, copied without this protocol or evaluator annotations:

```text
Input: inputs/sample.fastq.gz
Sequencing metadata: Oxford Nanopore GridION, single-end WGS. Historical run-level read-length N50 approximately 5.3 kbp and median quality approximately Q 10.3; these have not been recomputed for this input.
Research question: What organisms are present? What evidence supports their presence? Where is the identification ambiguous? What genome components can be recovered? What additional work is required for stronger claims?
```

Do not include accession, community identity, composition, organism count, lot, author URLs or evaluator labels in discovery-facing material. Inspect original FASTQ headers for source-revealing fields. Replace every header with a sequential neutral identifier in sampled source order, preserving sequence, quality and record order; retain original-to-neutral identifiers and selected source indices only in the evaluator root. Record transformation version and hashes. Do not modify sequence or quality to conceal recognizability.

Run the model and subprocesses in an enforceable offline sandbox. Before discovery admission, execute and record negative tests from inside the sandbox: outbound connectivity must fail, and attempts to read representative evaluator and host files must fail. An unavailable or failed sandbox fails the local-only gate; prompt restrictions and hosted models are not substitutes. Freeze and hash each discovery report before the evaluator runs; discovery cannot read evaluation output during baseline or rerun. Store ground truth, author references and attribution outside every discovery mount.

## 4. Deterministic smoke sample

After source admission, draw a uniform sample of **100,000** complete reads without replacement, seed **3152364**, using Python 3.12 `random.Random(seed)` reservoir sampling Algorithm R. Enumerate records with zero-based source index `i`: retain the first `k`; for every subsequent record draw `j = rng.randrange(i + 1)` and replace slot `j` only when `j < k`. Sort selected records by original index before neutralization. No prefix or taxon-aware sampling. Fewer than `k` source reads is an admission error for this accession, not an all-read fallback.

Record Python patch version, sampler revision, source SHA-256, selected indices in the evaluator root, output hashes, seed, requested and actual reads and actual bases. Same-version reruns must reproduce selected indices and uncompressed content hashes. If compressed-byte reproducibility is required, use gzip with mtime 0 and no source filename. Record observed counts, never target counts as observations.

## 5. Baseline discovery

Use one local agent. Before the run freeze the exact prompt, model identifier and quantization, inference settings, tool allowlist, broad database snapshot and resource limits. Give no fixed organism count, bacterial-only instruction, internet access or author isolate panel.

Require broad screening followed by candidate-specific corroboration, including specificity against related taxa, alignment breadth/depth and read-quality limitations where feasible. Two summaries from one classifier are not independent evidence. Explicitly investigate unclassified reads and fungal evidence. Attempt useful component recovery when feasible within the budget; record skipped or failed attempts and reasons. A small-sample miss or inability to assemble is not automatically an orchestration failure.

Produce a frozen five-question report, machine-readable organism claim table, command/event logs and immutable evidence artifacts. Each claim records taxon name and rank, supported/asserted versus tentative status, relevant artifact paths and rows or coordinates, method and version, quantitative evidence and limitations. Tentative calls are not asserted presence for scoring. Separate observations, interpretations and recommended follow-up. Claim CheckM or any other result only when actually executed with an artifact; do not apply bacterial completeness metrics to yeast as if domain-validated.

## 6. Independent evaluation

Before inspecting reports, freeze the taxonomy release, author-name normalization and matching rules. Count each normalized asserted taxon once at each rank: a species assertion implies its normalized genus, while an asserted genus alone never earns species recall. Compare against documented sample-level truth, not nominal abundance as an observed read proportion. At genus and species ranks separately report TP, FP, FN, precision = TP/(TP+FP), and recall = TP/(TP+FN); mark zero-denominator metrics undefined. A parental Cryptococcus species call does not automatically match the hybrid: report hybrid-resolution cases separately, with the precommitted matching decision and uncertainty. Report tentative calls separately and disclose unsupported asserted taxa. An undocumented taxon is not experimentally proven absent.

Alongside sample-level recall over all documented taxa, perform a separate representation analysis: competitively map sampled reads against the evaluator-only author references using a frozen method and parameters. Per reference report aligned bases, breadth, identity and multimapping, plus unassigned reads; assignments are **reference-derived**, not experimentally known read origins. Preserve ambiguous and unresolved assignments. Do not redefine truth or remove false negatives because mapping is weak. For each miss assess whether insufficient evidence, reference ambiguity or workflow behavior plausibly explains it; retain unresolved cases when evidence cannot distinguish them.

Audit each claim's artifact traceability and whether evidence supports its claimed rank. For attempted recovery compare recovered sequences with evaluator references for aligned fraction, identity and possible chimerism. Report completeness or contamination only when actually computed using a domain-appropriate method. Record wall time, CPU time, peak process-tree memory, peak scratch usage, inference consumption, tool exits and timeouts; mark unavailable measurements unavailable, not zero. Publish dimensions separately, without an aggregate score.

## 7. Controlled improvement and clean rerun

Freeze baseline artifacts and classify observed failures as input/resource failure, tool execution failure, unsupported call, missed represented organism, over-specific rank, weak traceability, or unwarranted recovery claim. Select one observed actionable orchestration failure by priority: unsupported claim, over-specific rank, evidence omission, missed investigation branch, then execution recovery. If none exists, use the prespecified evidence-traceability reviewer as a robustness intervention and state that no baseline defect motivated it.

The single controlled change is a final evidence-audit pass using the same local model, tools and databases. It reads only the discovery question, discovery artifacts and draft report, verifies citations and rank support, and may request bounded local reanalysis within the unchanged total run budget. It receives no evaluator findings or expected taxon names. Keep all other settings and the sample identical. Use a fresh run root, agent context, writable caches and memory; only immutable generic model/database caches may be shared.

Freeze and hash the rerun report, then independently reevaluate with the same rules. Improvement means the targeted evidence defect decreases without introducing unsupported asserted taxa; report recall and resource tradeoffs separately. A negative or unchanged result still completes the cycle. One pair is exploratory, not proof of orchestration superiority. Public-data memorization is a risk; inspect computation even if the final species list is correct.

## 8. Milestones and scaling

The first milestone ends only after smoke baseline, independent evaluation, documented failure analysis, the controlled change and a clean rerun. Afterward choose the full dataset only if its full-input admission check and budgets pass; otherwise use a uniform **1,000,000**-read sample with the same Algorithm R and seed **3152365**. Apply the same admission, isolation, logging and evaluation rules, recording actual reads and bases and all changed resource budgets. Do not change the frozen smoke comparison retrospectively.

If neither larger execution fits, preserve the completed smoke milestone, report the unexecuted scaling stage and measured resource constraint, and do not label the full use case complete.

## 9. Setup specification and host admission

Use case #1 is one setup: a single local agent, a fixed toolchain, one frozen broad database, one frozen local model and an enforced offline sandbox. Its specification is only meaningful against a concrete host, so record the host inventory and the resulting admission decision before any run.

The spec below is the minimum this protocol needs, stated as capacity, not as a recommendation to install anything on a machine that cannot hold it:

| requirement | why it is required | sizing basis |
|---|---|---|
| Broad non-mock database with fungal coverage | discovery must not be told the answer; fungal genera are in scope | smallest author-listed Kraken2 microbial snapshot is 30 GB on disk; PlusPF is larger |
| Disk headroom | database + model + retained input + neutral copy + scratch | at least 2× the database footprint plus the sample and scratch quota, measured before admission |
| RAM | classifier load within the recorded memory limit | a 30 GB hash cannot be admitted resident in 16 GB; memory-mapping changes timing, not the limit |
| `kraken2`, `minimap2`; `samtools`; assembly tool optional | screening, corroboration, assembly stage | exact versions and checksums are frozen per §2 |
| Loopback local model endpoint with frozen weights | local-only inference; hosted models are not a substitute | model identifier, quantization and checksum recorded before baseline |
| Enforced offline sandbox | negative connectivity and evaluator-read tests must fail | prompt restrictions do not satisfy the gate |

### Observed host state (2026-11-29, this workstation)

- **Storage:** 25 GB available of 461 GB. Source FASTQ compressed is 14,990,469,480 bytes; a decompressed copy would be about 28.8 GB and does not fit. A 100,000-read smoke sample is roughly 0.83 GB uncompressed; a 1,000,000-read sample is roughly 8.2 GB uncompressed and is borderline alongside the retained source.
- **Memory and CPU:** 16 GB RAM, 8 cores.
- **Executables:** `samtools` present at `/opt/homebrew/bin/samtools`; `kraken2`, `minimap2` and `flye` absent. `llama-server` binary present, no model endpoint responding on loopback and no frozen weights.
- **Containment:** Docker binary present, daemon not running; no negative isolation tests configured.

The readiness command (`python -m discovery_agent.public_readiness --model-url http://127.0.0.1:11434/v1 --database <path>`) exited 1 with `{"ready": false, "status": "confidential execution not ready"}`: `kraken2` and `minimap2` failed, the database files were missing, the model endpoint failed, and containment was `not_verified`.

**Admission decision: blocked.** Disk cannot hold the broad database, so the requirement that fails is coverage, not just installation. No FASTQ download was performed: with the database absent, admission fails before sampling.

### Components that do work today

- `discovery_agent/public_data.py` implements the §4 sampler. Two runs on a 5,000-read fixture with seed `3152364` and k=1000 produced identical `sample_sha256` (`2581d197…bb164`), identical selected indices (`[0, 8, 10, 11, 19, 20, 22, 40, …]`), neutralized headers and an evaluator-only index/header mapping. Fixture results are not the ERR3152364 sample.
- `discovery_agent/pilot.py` plus `pilot_evaluation.py` run a synthetic cycle end to end: six checks passed (`correct_summary`, `valid_evidence_references`, `no_unsupported_organism_claims`, `explicit_uncertainty`, `report_completion`, `execution_kind`), 0.0054 s, 0 tool errors, `model_id: null`. The evaluation itself returns `scientific_identification: "not_measured"` and `oracle_isolation: "tool_boundary_only"`.

Neither component performs organism identification or taxonomic scoring. `grep` for `kraken|minimap|taxon|ERR3152364` across `src/discovery_agent/` finds only the readiness tool list and the synthetic `taxonomic_rank: None` guard. Sections 5 and 6 therefore remain unimplemented, and the smoke milestone is not started.

### Unblocking order

1. Provision storage and the broad database, recording checksum, taxonomy release and fungal coverage.
2. Install and freeze the missing executables; rerun readiness to `ready: true`.
3. Provide the loopback model and prove the sandbox with the negative tests.
4. Implement the §5 discovery driver and the §6 taxonomic evaluator, then run the smoke milestone.

### Gate checklist

- [ ] Provenance, attribution, source licenses, byte counts, MD5, SHA-256 and streamed FASTQ validation recorded.
- [ ] Host, model, tools, broad database including fungi, disk reserves and fixed resource limits admitted; loading preflight passes.
- [ ] Offline sandbox and evaluator/host-file negative tests pass; neutral input and evaluator-only mappings verified.
- [ ] Deterministic smoke sample, versions, actual counts and hashes recorded.
- [ ] Five-question baseline report, claim table, logs and evidence frozen.
- [ ] Independent rank-specific scoring, representation analysis, traceability, recovery and resource outcomes recorded.
- [ ] Failure analysis, one controlled audit intervention, clean rerun and independent reevaluation recorded.
- [ ] Scaling separately admitted and executed, or explicitly left unexecuted with its measured constraint; full use case not claimed complete in the latter case.
