<!-- ste-disable-file -->
<!-- This file quotes the words it tells you to avoid. The checker is off. -->
# Word substitutions for software documentation

An original substitution table built for developer writing. It is not the
ASD-STE100 dictionary, which is copyrighted and much larger. It covers the terms
that most often cause ambiguity, translation failure, or bloat in software
documentation.

The rule behind every row: one short common word, one meaning.

## Nominalizations — turn the noun back into a verb

| Instead of | Write |
|---|---|
| perform a validation of | validate |
| perform an analysis of | analyze |
| do a comparison of | compare |
| make a decision about | decide |
| provide a description of | describe |
| carry out the deployment of | deploy |
| effect a change to | change |
| take into consideration | consider |
| give consideration to | consider |
| make use of | use |
| the invocation of X | when you call X |
| the initialization of X | when X starts |
| the implementation of X | X |

## Bloat — cut or shorten

| Instead of | Write |
|---|---|
| in order to | to |
| due to the fact that | because |
| in the event that | if |
| at this point in time | now |
| prior to | before |
| subsequent to | after |
| in the vicinity of | near |
| with regard to / with respect to | about, for |
| a large number of | many |
| the majority of | most |
| in a timely manner | quickly, on time |
| it should be noted that | (delete) |
| please note that | (delete) |
| basically, essentially, simply, just | (delete) |
| as previously mentioned | (delete, or name the section) |

## Vague verbs — say what actually happens

| Instead of | Write |
|---|---|
| handle | validate, retry, log, reject, transform (be specific) |
| process | read, parse, write, transform (be specific) |
| manage | create, update, delete, monitor (be specific) |
| leverage | use |
| utilize | use |
| facilitate | help, allow |
| enable (as a verb for capability) | allow, let |
| support (as "we support X") | accept X, work with X |
| ensure | make sure that |
| attempt | try |
| terminate | stop, end |
| commence / initiate | start |
| obtain / acquire | get |
| require | need |
| indicate | show |
| assist | help |
| modify | change |
| generate | make, create, write |
| implement | write, build, add |

## Phrasal verbs — replace with one word

Phrasal verbs are unpredictable for non-native readers and machine translation.
The particle changes the meaning entirely `[9.3]`.

| Instead of | Write |
|---|---|
| set up | configure, install, prepare |
| tear down | remove, stop |
| spin up | start, create |
| roll out | deploy, release |
| roll back | revert, restore |
| back up | copy, save (as a verb) |
| fill in | complete |
| carry out | do |
| check out (a branch) | switch to |
| look up | find, search for |
| turn on / turn off | enable / disable |
| shut down | stop |
| bring up (a service) | start |
| take down | stop, remove |
| figure out | find, determine |
| end up | become, result in |

## Ambiguous words — pick one meaning and keep it

| Word | Problem | Do this |
|---|---|---|
| should | Obligation, expectation, or condition? | Use "must" for a requirement, "we recommend that you" for advice |
| may | Permission or possibility? | Use "can" for ability, "is permitted to" for permission |
| once | "One time" or "after"? | Use "after" or "when" |
| since | "Because" or "from that time"? | Use "because" or "from" |
| while | "During" or "although"? | Use "when" or "although" |
| as | "Because", "while", or "like"? | Use "because", "when", or "like" |
| where | Location or condition? | Use "if" or "when" for a condition |
| with | Association, tool, or accompaniment? | Rewrite the sentence and name the relation `[GR-2]` |
| currently | Vague and rots fast | Delete it, or give a version |
| simply / just | Implies the reader should already know | Delete |
| obviously / clearly | Same problem | Delete |
| etc. | Reader cannot infer the rest | List the items, or write "and other <things>" |
| and/or | Neither reads well nor translates | Write "A, B, or both" |
| N/A | Ambiguous abbreviation | Write "not applicable" or "none" |

## Latin and symbols

| Instead of | Write |
|---|---|
| e.g. | for example |
| i.e. | that is |
| etc. | and other <things> |
| vs. | compared with |
| via | through, with |
| per | for each |
| N.B. | Note |
| & | and |
| / (as "and/or") | or, and, or both |

## Negation — state the positive

Double negatives and negated conditions cost the reader a step.

| Instead of | Write |
|---|---|
| do not fail to check | check |
| it is not uncommon | it happens often |
| unless the flag is not set | if the flag is set |
| no changes are permitted | you cannot change this |
| not enabled | disabled |

## Software terms to keep consistent

Choose one per project and never alternate. Common pairs that drift:

- user / customer / account / tenant / org / workspace
- endpoint / route / URL / API
- job / task / worker / process
- config / configuration / settings / options
- environment / stage / tier
- error / failure / exception / fault
- delete / remove / destroy / purge
- fetch / get / retrieve / load / pull

Write the chosen terms into the project glossary. Then apply rule `[1.11]`:
one term per concept, one concept per term, in code and in prose.
