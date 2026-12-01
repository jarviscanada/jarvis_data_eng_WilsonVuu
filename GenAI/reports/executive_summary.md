# Executive summary: Bank Filings Research Assistant
*For the Chief Compliance Officer · December 1, 2026*

## What we built
An assistant that answers analysts' questions about the annual reports and annual information forms of the Big Five banks (RBC, TD, BMO, Scotiabank, CIBC; fiscal 2024 and 2025, 20 documents, about 2,600 pages). It finds the relevant passages, writes a short answer, and points to the exact document and page for every fact so the analyst can check it in seconds. It runs entirely on one laptop: no filing text leaves the building, and there is no per-question fee.

## How well it works (30 test questions with known answers)
| | Main assistant | "Research agent" mode |
|---|---|---|
| Answers fully correct (checked by hand) | **27 of 30 (90%)** | 19 of 30 (63%) |
| On questions never used while building it | **19 of 20 (95%)** | 14 of 20 (70%) |
| Answers containing invented facts | **0 of 30** | 4 of 30 (13%) |
| Source page references checked as correct | 30 of 30 | 23 of 30 |
| Time per question | ~20 seconds | ~28 seconds |

- An automated quality checker rated the main assistant's answers 4.9 out of 5 for sticking to the documents, above the 3.5 minimum (and the 4.0 compliance target).
- The 3 wrong answers were misreadings, not inventions: a figure taken from the wrong column of a table, and two risk lists that left items out.
- The "research agent" mode is better at one thing (complete lists, e.g. all 13 of CIBC's top risks instead of 5), but worse at everything else. It is not ready.

## Your three questions
1. **Can it accurately answer questions about a specific filing?** Mostly yes: 9 in 10 answers are fully correct, and every answer shows its source page.
2. **Can it spot changes in risk language between years?** Not yet. Year-over-year comparisons and "check all five banks" questions are its weakest area.
3. **Is it reliable enough as a first-pass review tool?** For looking up facts, yes, if an analyst checks the cited page. We have not yet measured how much review time it saves.

## Cost and return
- Running cost today: **$0 per question** on a laptop. If moved to a cloud service (OpenAI's gpt-4o-mini) at 1,000 questions a day: about **$300 a year** (about $5,100 a year on the larger gpt-4o).
- The brief's business case: 12 analysts × $150,000 = $1.8M a year. If the tool halves review time, that is **about $900,000 a year in analyst time** against at most a few thousand dollars in running cost.
- The saving depends on the time cut actually reaching 50%, which a pilot has to confirm.

## Risks
- **Confident wrong answers.** About 1 in 10 answers is wrong and looks just as confident as the right ones. The automated checker does not catch these, because the wrong figure is copied faithfully from a real page. Mitigation: analysts verify the cited page before using any number.
- **Missed items in long lists.** Risk lists can be incomplete without saying so. Mitigation: for "list all risks" questions, the analyst opens the cited section.
- **The agent mode invents numbers** in 13% of answers. Mitigation: keep it switched off until its fixes are in.
- **Small test.** 30 questions; one question = 3 percentage points. A pilot needs a larger set.

## Recommendation: ITERATE, then pilot
Not ready to deploy unsupervised, but too useful to abandon.
1. **Next 4-6 weeks:** fix the known weak spots (better search for exact terms and tables, an automatic check that every number appears in the cited page, year-over-year comparison tool). Expand the test set to about 100 questions.
2. **Then a 4-week pilot** with 2-3 analysts on single-filing fact lookups, measuring review time saved and errors caught.
3. **Deploy** if the pilot shows at least 95% correct answers, no invented facts, and at least a 50% time saving.
