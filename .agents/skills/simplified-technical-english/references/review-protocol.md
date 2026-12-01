# Review protocol

Use this file when you review or rewrite a text that already exists. The
passes below run in order. Each pass depends on the result of the pass before
it.

## Before you start

1. Decide whether the text is in scope. Marketing copy, blog posts, and talks
   are out of scope. Say so and stop.
2. Decide the mode of each section: procedural or descriptive. Write the
   decision down. The sentence budget depends on it.
3. Read the whole text one time before you change anything. When you read
   paragraph by paragraph, terminology drift stays invisible.

## The eleven passes

Run them in this order. Each pass makes the next one easier.

| # | Pass | Look for | Fix |
|---|---|---|---|
| 1 | Split | Sentences with more than one idea | One idea per sentence `[5.2]` `[6.1]` |
| 2 | Voice | `be` + past participle | Name the agent, use the active voice `[3.6]` |
| 3 | Nominalization | Nouns in `-tion`, `-ment`, `-ance` after a weak verb | Turn the noun back into the verb `[3.7]` |
| 4 | Tense | Perfect, continuous, conditional | Simple present, past, or future `[3.2]` `[3.4]` |
| 5 | Noun groups | Four or more nouns in a row | Three words at most, or hyphenate `[2.1]` `[2.2]` |
| 6 | Conditions | `if`, `when`, `unless` after the main clause | Move the condition to the front `[5.4]` |
| 7 | Pronouns | `it`, `this`, `that`, `they` with more than one referent | Repeat the noun `[GR-3]` `[GR-4]` |
| 8 | Punctuation | Semicolons, Latin abbreviations, contractions | Remove them `[8.1]` `[GR-6]` `[4.2]` |
| 9 | Terminology | The same concept under two names | Choose one and apply it everywhere `[1.11]` |
| 10 | Budget | Sentences over 20 or 25 words | Split or cut `[5.1]` `[6.3]` |
| 11 | Omissions | Missing `that`, missing articles | Restore them `[GR-1]` `[4.5]` |

Pass 1 comes first because a split sentence is easier to fix in every later
pass. Pass 9 comes late because you need to have read the whole text. Pass 10
comes after all the cutting, so you count the final sentence.

If a word-for-word substitution does not produce a correct sentence, rewrite
the whole sentence `[9.1]`.

## Severity

Report each finding with one of three levels. Do not report everything at the
same level. A reviewer who sees thirty equal findings fixes none of them.

**Blocking.** The sentence has more than one possible reading, or it hides
information that the reader needs. Examples: a passive sentence in a
postmortem, an ambiguous pronoun in a runbook step, a missing condition, or
two names for one concept.

**Important.** The sentence has one reading, but the reader works harder than
necessary. Examples: nominalization, a perfect tense, a four-word noun group, a
sentence over the budget, a phrasal verb.

**Minor.** Mechanical and safe to batch. Examples: contractions, Latin
abbreviations, semicolons, and bloat phrases such as "in order to". <!-- ste-disable-line STE011 -->

## Report format

Report concrete edits, never general advice. "Use the active voice" is not a
finding. A finding names the location, quotes the text, and states the
replacement.

```
### Blocking

**L12 — passive voice hides the agent** `[3.6]`
- Now:   The schema was changed and the consumers were not notified.
- Write: The platform team changed the schema. The team did not notify the
         consumers.

**L31 — two names for one concept** `[1.11]`
- The document calls the same entity `tenant` (L4, L18) and `workspace`
  (L31, L44). Choose `tenant`, because the code uses `tenant`.

### Important

**L20 — nominalization** `[3.7]`
- Now:   Perform a validation of the payload.
- Write: Validate the payload.

### Minor

- L7, L22, L40 — remove the semicolon and write two sentences `[8.1]`.
- L15 — write "for example" instead of `e.g.` `[GR-6]`.
```

End the report with a terminology table when pass 9 found drift:

| Concept | Names found | Use |
|---|---|---|
| The billing entity | tenant, workspace, org | tenant |
| The retry unit | job, task | job |

## Self-check

Use this list when you wrote the text yourself. It is the same protocol,
compressed to the questions you can answer without a second reader.

- [ ] Does every sentence carry exactly one idea?
- [ ] Can I name the agent of every verb?
- [ ] Does any sentence run over its budget of 20 or 25 words?
- [ ] Does any paragraph hold more than six sentences?
- [ ] Does every `this` and every `it` point at one noun?
- [ ] Does every condition come before its instruction?
- [ ] Does one concept ever appear under two names?
- [ ] Does every destructive step carry a warning, before the step?
- [ ] Would a reader with basic English reach the same conclusion as me?

The last question is the only one that matters. The others are how you get
there.

## Rewriting rather than reviewing

When the user asks for a rewrite and not a review:

1. Produce the rewritten text first, complete and ready to paste.
2. Then list the changes you made, grouped by rule, in three lines at most per
   group.
3. Flag anything you could not fix because the source text is ambiguous. Ask
   the question that resolves it. Do not guess and do not silently drop it.

Never return a rewrite that is longer than the source without saying why. STE
usually adds words: it restores `that`, it repeats nouns, it splits sentences.
A growth of 10 to 20 percent is normal. A growth of 50 percent means that you
added content that was not there.
