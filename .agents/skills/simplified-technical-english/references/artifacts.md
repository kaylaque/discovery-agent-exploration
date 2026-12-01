# Artifact playbooks

One section per artifact. Each section gives the mode, the rules that matter
most for that artifact, and a worked example.

Read the section that matches what you write. Do not read all of them.

## Commit message

**Mode:** descriptive. **Budget:** 25 words per sentence.

- The subject line states what the change does, in the simple present, in the
  imperative of the codebase convention. Keep it under 72 characters.
- The body states what changed and why. One topic per paragraph `[6.5]`.
- Never write "various fixes", "cleanup", or "misc". Name the change.
- Do not describe the diff line by line. The diff is already there.

```
Avoid: Refactoring of the auth module and some fixes; this was needed because
       things were getting messy.

Write: Split the auth module into a token reader and a session store.

       The module held both concerns in one file of 900 lines. Tests could not
       mock the session store without a live token. This change makes each
       part testable on its own.
```

## Pull request description

**Mode:** descriptive for the summary and the rationale. Procedural for the
test instructions.

- The summary must be readable by a person who did not read the diff.
- Name the agent in every sentence of the rationale `[3.6]`. "The scheduler
  drops the job" tells more than "the job is dropped". <!-- ste-disable-line STE002 -->
- The test section is a procedure. Use the imperative, one action per step,
  and put conditions first `[5.3]` `[5.4]`.
- State what you did not do. A reviewer cannot see an absence.

```
## Summary
The scheduler retries a failed job three times. After the third failure it
writes the job to the dead-letter queue. Before this change the scheduler
dropped the job and logged nothing.

## How to test
1. Start the stack with `make dev`.
2. Post a job that fails validation.
3. Check the dead-letter queue. It must hold one job.

## Not in this change
The dead-letter queue has no retention policy yet. See PR-4822.
```

## Architecture decision record

**Mode:** descriptive. **Budget:** 25 words per sentence.

The active voice is critical here `[3.6]`. An ADR exists to record who decided
what, and why. The passive voice removes exactly that information.

- Name the decider. Write "The platform team chose Postgres".
  Do not write "Postgres was selected". <!-- ste-disable-line STE002 -->
- Name the rejected options and the reason for each rejection.
- State the consequences, including the bad ones.
- Use one term per concept `[1.11]`. An ADR that calls the same thing a
  "service", a "component", and a "module" does not work as a reference.

```
Avoid: It was decided that Postgres would be used, as DynamoDB was considered
       to be not a good fit.

Write: The platform team chose Postgres. The team rejected DynamoDB because the
       query pattern needs joins across four tables. DynamoDB does not support
       joins, so the application would have to join in memory.
```

## Runbook and operational procedure

**Mode:** procedural. **Budget:** 20 words per sentence.

- One action per step `[5.2]`.
- Imperative for every step `[5.3]`.
- The condition comes before the action `[5.4]`.
- A warning comes before the step it applies to, never after `[7.2]`.
- If the reader cannot see the result of a step, state the expected result.
- Never write "simply", "just", or "obviously". <!-- ste-disable-line STE010 -->
  A step that needs no explanation needs no runbook.

```
WARNING: Before you scale the cluster to zero, drain the queue. Scaling to zero
         deletes the in-flight messages and you cannot recover them.

1. Read the queue depth with `make queue-depth`.
2. If the depth is more than zero, wait until the depth is zero.
3. Scale the cluster to zero with `make scale-zero`.
4. Check that no pod is in the Running state.
```

## Error and log messages

**Mode:** procedural.

The pattern is: state the fact, then state the action.

- Never a bare noun phrase. "Invalid configuration" tells the reader nothing.
- Never an ellipsis. The reader cannot know what the ellipsis hides.
- Never a stack trace as the message. Put the trace in a separate field.
- Name the thing that failed and the value that caused the failure.
- Do not apologize, and do not blame the reader.

```
Avoid: Error: invalid input.
Avoid: Oops! Something went wrong :(
Avoid: Failed to process request due to an unexpected condition...

Write: Cannot connect to the database. Check that DATABASE_URL is set.
Write: The field "retries" holds -1. Set "retries" to 0 or more.
Write: The token expired at 2026-01-04T10:00:00Z. Request a new token.
```

For log lines, keep the same pattern and add the context as structured fields.
Do not build a sentence out of concatenated variables.

## README

**Mode:** both. Switch per section, not per sentence.

| Section | Mode |
|---|---|
| What it is, why it exists | Descriptive |
| Install, quick start, usage | Procedural |
| Configuration reference | Descriptive |
| Troubleshooting | Procedural |

- The first paragraph says what the software does, for whom, in two sentences.
- The quick start is a procedure that works when the reader copies it.
- State the prerequisites before the first command, not after it.
- Do not write "simply run". Write "run". <!-- ste-disable-line STE010 -->

## Changelog and release notes

**Mode:** descriptive.

- One entry per change. One sentence per entry, in the simple present.
- Start with the verb: "Add", "Fix", "Remove", "Change".
- Name the user-visible effect, not the internal refactor.
- For a breaking change, state the action the reader must take, and put the
  warning first `[7.2]`.

```
Avoid: Fixed an issue where in some cases the cache would not be invalidated
       correctly under certain conditions.

Write: Fix the cache. The cache now drops an entry when the source row changes.

Avoid: BREAKING: config format changed.
Write: WARNING: The configuration format changed. Rename `retries` to
       `max_retries` before you upgrade.
```

## Migration guide

**Mode:** procedural, with a descriptive summary at the top.

- State the destination first: what the reader has after the migration.
- Give the steps in the order the reader runs them.
- Put every irreversible step behind a WARNING `[7.1]`.
- Give a rollback procedure, or state that no rollback exists.

## Code comments

**Mode:** descriptive, with one exception. A comment that tells the next
developer to do something is procedural.

- Explain why, not what. The code already says what.
- One idea per comment. A six-line comment is a paragraph, so it obeys the
  six-sentence limit `[6.6]`.
- No contractions `[4.2]`, no Latin abbreviations `[GR-6]`.
- A `TODO` names an owner and a condition: `TODO(alice): remove after the v3
  rollout ends.`

```
Avoid: # this is a bit hacky but it works, i.e. we skip validation here
Write: # Skip validation here. The upstream service validated the payload
       # already, and a second pass costs 40 ms per request.
```

## API reference

**Mode:** descriptive for the concepts, procedural for the examples.

- One term per concept, and the term matches the code `[1.11]`.
- Describe each parameter with its type, its default, and its effect.
- State what happens on the error path, not only on the happy path.
- Do not write "should". <!-- ste-disable-line STE010 -->
  Write "must" for a requirement, and "can" for an ability.

## Incident postmortem

**Mode:** descriptive.

- Active voice, and name the system, not the person `[3.6]` `[GR-7]`.
- Give the timeline as a vertical list `[4.3]`, one event per line, with times.
- State the impact in numbers: how many users, for how long, what they lost.
- Each action item names an owner and a date.
- Do not use "unfortunately", "somehow", or "mysteriously".
