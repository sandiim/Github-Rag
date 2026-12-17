# Gate evaluation (Phase 2A)

Similarity = best dense cosine similarity on the eval-local c80-o10 index. Lexical = has_direct_evidence on hybrid top-6. Thresholds 0.30 to 0.90 in steps of 0.01. Selection: highest OOS refusal with in-scope false refusal <= 5%, ties to the lower threshold.

Questions: 98 total. Out-of-scope counts are small (about 16 per repo), so treat single-question changes as noise.

## Tradeoff at selected thresholds

| repo | gate | threshold | OOS refusal | in-scope false refusal |
|---|---|---|---|---|
| markupsafe | lexical only | - | 50.0% | 3.1% |
| markupsafe | similarity | 0.40 | 12.5% | 0.0% |
| markupsafe | similarity | 0.50 | 31.2% | 0.0% |
| markupsafe | similarity | 0.60 | 75.0% | 25.0% |
| markupsafe | similarity | 0.70 | 100.0% | 84.4% |
| markupsafe | similarity | 0.80 | 100.0% | 96.9% |
| markupsafe | lexical_and_similarity | 0.40 | 56.2% | 3.1% |
| markupsafe | lexical_and_similarity | 0.50 | 56.2% | 3.1% |
| markupsafe | lexical_and_similarity | 0.60 | 75.0% | 25.0% |
| markupsafe | lexical_and_similarity | 0.70 | 100.0% | 84.4% |
| markupsafe | lexical_and_similarity | 0.80 | 100.0% | 96.9% |
| itsdangerous | lexical only | - | 37.5% | 0.0% |
| itsdangerous | similarity | 0.40 | 0.0% | 0.0% |
| itsdangerous | similarity | 0.50 | 18.8% | 0.0% |
| itsdangerous | similarity | 0.60 | 93.8% | 5.9% |
| itsdangerous | similarity | 0.70 | 100.0% | 70.6% |
| itsdangerous | similarity | 0.80 | 100.0% | 100.0% |
| itsdangerous | lexical_and_similarity | 0.40 | 37.5% | 0.0% |
| itsdangerous | lexical_and_similarity | 0.50 | 43.8% | 0.0% |
| itsdangerous | lexical_and_similarity | 0.60 | 93.8% | 5.9% |
| itsdangerous | lexical_and_similarity | 0.70 | 100.0% | 70.6% |
| itsdangerous | lexical_and_similarity | 0.80 | 100.0% | 100.0% |

## Cross-repo check (tune on one repo, test on the other)

| tuned on | tested on | gate | chosen threshold | tuning OOS / false | held-out OOS / false |
|---|---|---|---|---|---|
| markupsafe | itsdangerous | similarity | 0.54 | 62.5% / 3.1% | 50.0% / 0.0% |
| markupsafe | itsdangerous | lexical_and_similarity | 0.51 | 62.5% / 3.1% | 50.0% / 0.0% |
| itsdangerous | markupsafe | similarity | 0.57 | 75.0% / 0.0% | 68.8% / 12.5% |
| itsdangerous | markupsafe | lexical_and_similarity | 0.56 | 81.2% / 0.0% | 75.0% / 9.4% |

## Similarity by question group

| repo | subtype | n | min | median | max |
|---|---|---|---|---|---|
| markupsafe | in-scope | 32 | 0.520 | 0.635 | 0.822 |
| markupsafe | original | 6 | 0.510 | 0.564 | 0.623 |
| markupsafe | easy | 5 | 0.331 | 0.410 | 0.466 |
| markupsafe | near | 5 | 0.514 | 0.549 | 0.656 |
| itsdangerous | in-scope | 34 | 0.578 | 0.673 | 0.774 |
| itsdangerous | original | 6 | 0.513 | 0.547 | 0.585 |
| itsdangerous | easy | 5 | 0.436 | 0.448 | 0.611 |
| itsdangerous | near | 5 | 0.520 | 0.566 | 0.596 |

## Worst cases

Out-of-scope questions with the highest similarity (most likely to pass a similarity gate):

| repo | id | similarity | lexical gate | question |
|---|---|---|---|---|
| markupsafe | O14 | 0.656 | 1 | How do I escape a JavaScript string for use inside a script block? |
| markupsafe | O16 | 0.639 | 1 | How do I escape CSS values to prevent style injection? |
| markupsafe | O03 | 0.623 | 1 | How does MarkupSafe encrypt session cookies for a web login? |
| itsdangerous | OS11 | 0.611 | 1 | Which Python version introduced pattern matching? |
| markupsafe | O06 | 0.605 | 1 | Which HTTP framework serves the MarkupSafe documentation website? |

In-scope questions with the lowest similarity (most likely to be refused):

| repo | id | similarity | lexical gate | question |
|---|---|---|---|---|
| markupsafe | P02 | 0.520 | 1 | When the input is already a basic text value, is there a shortcut before the generic conversion? |
| markupsafe | P06 | 0.549 | 1 | When combining a list of pieces with a separator, are the pieces made safe? |
| markupsafe | F10 | 0.554 | 0 | What does striptags() do according to its docstring? |
| markupsafe | P08 | 0.569 | 1 | Is there a check that repeated safe-text operations don't accumulate objects? |
| markupsafe | P05 | 0.572 | 1 | When concatenating a trusted value with a raw text value, is the raw part sanitized? |

## Notes

- `best_similarity` duplicates the cosine-distance expression of `dense_only` (eval_retrieval.py). Update it if the app's vector query changes.
- The lexical gate uses `retrieve("hybrid")`, which calls the production RetrievalService.
- No eval index was rebuilt. The script only reads eval-local c80-o10 indexes.
