# The linter

`scripts/ste_lint.py` checks a text against the rules that a machine can check.
It needs Python 3.9 or later, and it has no dependencies outside the standard
library.

The linter is a first pass. It cannot decide whether a sentence carries one
idea, and it cannot tell you that a term is wrong for the domain. Run it, fix
what it finds, then read the text.

## Commands

```bash
# Check one file or a whole tree.
python3 scripts/ste_lint.py README.md
python3 scripts/ste_lint.py docs/

# Force the sentence budget instead of the automatic mode.
python3 scripts/ste_lint.py --mode procedural RUNBOOK.md

# Fail the command on a warning, not only on an error.
python3 scripts/ste_lint.py --fail-on warning docs/

# Machine-readable output.
python3 scripts/ste_lint.py --format json docs/
python3 scripts/ste_lint.py --format github docs/

# Apply the substitutions that are always safe.
python3 scripts/ste_lint.py --fix README.md

# Sentence statistics for one file.
python3 scripts/ste_lint.py --stats docs/api.md

# The rule table, and one rule in full.
python3 scripts/ste_lint.py --list-rules
python3 scripts/ste_lint.py --explain STE005
```

Exit codes: `0` for a clean run, `1` when a finding reaches the fail level,
`2` for a usage error or an unreadable file.

## Rules

| Code | Name | Severity | Tags |
|---|---|---|---|
| STE001 | sentence-length | error | `[5.1]` `[6.3]` |
| STE002 | passive-voice | warning | `[3.6]` |
| STE003 | nominalization | warning | `[3.7]` |
| STE004 | complex-verb | warning | `[3.2]` `[3.4]` |
| STE005 | noun-cluster | warning | `[2.1]` |
| STE006 | semicolon | error | `[8.1]` |
| STE007 | latin-abbreviation | error | `[GR-6]` |
| STE008 | contraction | error | `[4.2]` |
| STE009 | phrasal-verb | warning | `[9.3]` |
| STE010 | ambiguous-word | warning | `[1.11]` |
| STE011 | bloat | warning | `[4.1]` |
| STE012 | vague-verb | info | `[1.11]` |
| STE013 | double-negative | warning | `[4.1]` |
| STE014 | paragraph-length | warning | `[6.6]` |
| STE015 | condition-order | warning | `[5.4]` |
| STE016 | ambiguous-this | warning | `[GR-4]` |
| STE017 | omitted-that | warning | `[GR-1]` |
| STE018 | gendered-language | warning | `[GR-7]` |
| STE019 | terminology-drift | info | `[1.11]` `[9.4]` |

## The two modes

The sentence budget depends on the mode. In `--mode auto`, which is the
default, the linter reads the mode from the structure:

- A section whose heading names an action, such as "Install", "Usage", or
  "Troubleshooting", is procedural.
- A list item that starts with an imperative verb is procedural.
- Everything else is descriptive.

To set the mode by hand, write a comment in the file:

```markdown
<!-- ste: procedural -->
1. Stop the service.
2. Copy the database.

<!-- ste: descriptive -->
The service reads the queue every 5 s.
```

## What the linter skips

- Fenced code blocks, and the text inside them
- Inline code, links, URLs, e-mail addresses, and HTML tags
- YAML frontmatter
- Table separator rows and horizontal rules
- Headings, for the sentence rules. A heading counts as one word `[8.7]`

A link keeps its label, so `[the runbook](docs/run.md)` still obeys the word
rules.

## Suppression

Three comments turn rules off. Each one accepts a list of codes. With no code,
the comment turns off every rule.

```markdown
<!-- ste-disable-file STE002,STE010 -->

The next line quotes bad English on purpose. <!-- ste-disable-line STE011 -->

<!-- ste-disable-next-line STE001 -->
A very long sentence that must stay as it is.
```

`ste-disable-line` applies to the line that holds the comment. A finding is
reported on the line where the match starts, so put the comment on that line.

## Configuration

The linter reads `.ste.json` or `.ste.toml`. It looks in the directory of the
first path, then in each parent directory. The `.ste.toml` form needs Python
3.11 or later.

```json
{
  "mode": "auto",
  "max_words_procedural": 20,
  "max_words_descriptive": 25,
  "max_sentences_per_paragraph": 6,
  "max_noun_cluster": 3,
  "fail_on": "error",
  "disable": ["STE012"],
  "exclude": ["CHANGELOG.md", "vendor/*"],
  "allow_words": ["via"],
  "glossary": {
    "tenant": ["org", "workspace", "account"],
    "job": ["task"]
  }
}
```

| Key | Effect |
|---|---|
| `mode` | `auto`, `procedural`, or `descriptive` |
| `max_words_procedural` | Word budget for a procedural sentence |
| `max_words_descriptive` | Word budget for a descriptive sentence |
| `max_sentences_per_paragraph` | Paragraph limit for STE014 |
| `max_noun_cluster` | Longest noun group that STE005 accepts |
| `fail_on` | `error`, `warning`, `info`, or `never` |
| `disable` | Rule codes to skip |
| `enable` | Rule codes to run alone. It overrides `disable` |
| `exclude` | Glob patterns to skip |
| `allow_words` | Words that the word tables must not report |
| `glossary` | Preferred term, then the names to report as an error |

The glossary is the highest-value setting. It turns rule `[1.11]` from advice
into a check. Write the terms of the project in it, then every synonym becomes
an error.

## The `--fix` flag

`--fix` applies only the substitutions that are correct without context:

- Latin abbreviations
- Contractions
- Bloat phrases, such as "in order to" <!-- ste-disable-line STE011 -->
- The fixed nominalization phrases, such as "make use of" <!-- ste-disable-line STE003 -->

It never touches a fenced code block. It never rewrites a sentence, because a
rewrite needs a reader. Run `--fix` first, then work through what remains.

## Continuous integration

```yaml
- name: Check the documentation
  run: |
    python3 skills/simplified-technical-english/scripts/ste_lint.py \
      --format github --fail-on error docs/ README.md
```

The `github` format writes annotations, so the findings appear on the diff of
the pull request.

To adopt the linter on a large repository that was never checked, start with
`fail_on: "error"`. The error rules are mechanical and safe. Move to
`"warning"` when the count reaches zero.

## Known limits

The linter has no part-of-speech tagger. It uses word lists and patterns, so
three rules report a false positive from time to time:

- STE002 reads a participial adjective as a passive verb.
- STE005 reads a run of nouns and unknown verbs as one noun group.
- STE015 reads a noun clause that starts with "if" as a late condition.

Report the false positive as an issue, or suppress the line. Do not disable
the rule for the whole repository, because the true positives are worth more
than the noise.
