# UAT agent planning and recovery

## Reproduce

Use the normal isolated local stack with managed MCP and the configured Ollama models. Index pallets/markupsafe at 4e111271b1494995708a9e878a10829b5e10c7ba and pallets/itsdangerous at 672971d66a2ef9f85151e53283113f33d642dabd. From backend, run:

    python -m scripts.uat_agent_planning --base http://127.0.0.1:8000 --output planning-uat.jsonl

The script sends nine sequential chat turns, uses the existing agent stream, records actual events and latency, and checks commit-pinned citation URLs plus line bounds against indexed source. The run adds conversation turns. Use a test database. Review answer claims against the cited lines separately. To repeat the browser check, select MarkupSafe, choose Agentic RAG, and ask “Compare escape and escape_silent. How do they handle None?” Open the execution timeline and reload after completion.

## Findings

The original execution report for 534101ed-bc2c-4a82-b6bc-d5626a27950b confirms repeated_tool_call at 9,861 ms through citation validation. One successful list_directory returned 11 entries. Both subsequent model decisions failed to advance the run. The normal port-8000 API process started before the structural implementation file was last written. The separately started baseline loaded that implementation and completed the direct listing without a planner call. Its general comparison still fell back after one navigation call, and repository purpose fell back after ineffective retrieval. Restart the normal API before trying the updated working tree.

The former prompt contained the original question, short instructions, and a tool-result JSON string sliced to 3,000 characters. Short results could be read, but the slice could cut longer JSON, it omitted the exact action arguments, and it did not show available actions or verified coverage. The state tracked completed calls outside the planner message. A rejected duplicate spent a correction and then terminated even with capacity for more tools. A full source buffer could also prevent a later source read from entering answer context. Persisted conversation context was never supplied to the planner before this change. The failures establish that the existing model sometimes emits invalid, empty or repeated plans. They do not show why the model made each decision or that a specific observation was truncated in the reported request.

## Changes

- The graph keeps normalized attempts, outcomes, validated directory results, bounded source previews, dependency observations, and remaining budgets. The planner gets coherent JSON previews, an explicit rejected action, and read-only tool guidance. Raw action arguments and repository excerpts stay out of execution reports.
- A repeat is blocked before MCP dispatch. The graph can finish with verified coverage or select one host recovery action. It reads a verified matching path when available, or searches for missing entities with a distinct query. The latest code can also recover from an empty first plan for named code entities. A broad empty plan without a useful next action retains fallback. Recovery never raises the four-tool cap.
- A later bounded read can enter a full evidence buffer without reranking the earlier hits. Source answers check that named entities occur in the cited spans. Existing snapshot-scoped fallback can carry relevant verified spans into Traditional RAG.
- An anaphoric follow-up can use one user topic from the same repository, pinned commit, and index version. Historical messages without that snapshot metadata are ignored for context. Previous answers are never treated as evidence.
- Execution reports distinguish model selections, duplicate rejections, proposed alternatives, host actions, coverage decisions, and genuine fallback. Model choice, MCP authorization, and citation URL construction stay in the existing boundaries.

## Live evidence and pending verification

The complete baseline and revised sweeps used the same indexed commits and the configured models. Times are HTTP wall time in seconds. P/R means planner invocations and correction attempts.

| Case | Fresh baseline | Revised sweep before the final comparison check |
| --- | --- | --- |
| Inventory | Agent, 0.64 s, list, P/R 0/0, no line citations | Agent, 0.68 s, list, P/R 0/0, correct root inventory |
| Purpose | Fallback, 13.32 s, search/list, P/R 3/0, insufficient agent evidence and final abstention | Agent, 18.76 s, three lists and one search, P/R 6/2, cited README and source for the core HTML/XML escaping purpose |
| Function | Agent, 12.48 s, search/read/list, P/R 4/0, two citations | Agent, 11.60 s, one file read, P/R 1/0, cited the actual definition and branches |
| Follow-up | Agent, 18.12 s, two searches, P/R 3/0, one citation | Agent, 16.79 s, one search, P/R 1/0, same-index context and correct core HTML-method behavior, with repetitive prose and citations |
| Class | Agent, 18.95 s, search/list/list, P/R 4/0, one citation | Agent, 13.24 s, one search, P/R 1/0, cited the TimestampSigner implementation and explained timestamping and expiry |
| Comparison | Correct fallback with repetitive prose, 28.31 s, list only, P/R 4/2, no verified evidence | Correct fallback, 21.58 s, search, P/R 1/0, agent draft rejected for incomplete citation coverage |
| Dependencies | Agent, 0.16 s, P/R 0/0, cited manifest | Agent, 0.24 s, P/R 0/0, cited manifest and correctly reported no runtime declaration |
| Unknown | Fallback, 5.39 s, list, P/R 3/1, invalid planner arguments and final abstention | Fallback, 10.11 s, list/search/manifests, P/R 7/3, host selected search and answer still abstained without citations |
| Function repeat | Agent, 10.94 s, search/read/list, P/R 4/0, two citations | Fallback, 209.53 s, file read, P/R 1/0, model timeout and three valid citation spans |

Live source-ID-hint retesting produced a cited agent function repeat in 11.81 s through a single file read. Another function run fell back after a planner timeout in 77.86 s. The follow-up returned an agent answer after one MCP search in 21.54 s and used the previous question from the same snapshot.

The comparison produced a cited agent turn after a single MCP search in 12.20 s. Manual review marked it incorrect because its summary said both functions converted None to an empty string. A repeated browser comparison in 15.06 s had the same contradiction, even though the last sentence gave the correct results. Reload restored the execution report and citations. These are browser rendering and retrieval observations, not a correctness pass for the comparison. Citation checks verified pinned URLs and in-file bounds. MarkupSafe's cited definitions distinguish the literal string None from the empty string.

The latest change requests a concise comparison with source-ID guidance and adds one timed cited-source verification per comparison draft. Agent and fallback drafts that fail verification cannot be persisted as supported comparisons. The verifier uses the configured model, so it is a guard against contradictions rather than a proof of correctness. This final change and its regression tests are pending execution. Automatic approval review could not run the final commands because the current usage limit was reached. Earlier green verification covered 191 backend tests, 46 frontend tests, TypeScript, production build, and focused Ruff before the comparison verifier was added.

The isolated API and ingestion worker processes were stopped. The test-only Docker container github-rag-planning-uat may remain running because the Docker cleanup command also needs shell access. Once access is restored, stop that container if the pinned fixture data is no longer needed. The regular application and PostgreSQL volume were left alone.

## Live comparison

These are sequential requests on the same isolated indexes and configured Ollama model. Timing is browser-independent HTTP wall time. The revised column precedes the final source-ID hint for multi-entity answers. The table uses list, search, read, and manifests for list_directory, search_code, read_file, and get_dependencies.

| Case | Fresh baseline | Revised sweep | Answer review |
| --- | --- | --- | --- |
| inventory | agent, 0.64 s, 0/0 plans/retries, list, 0 citations | agent, 0.68 s, 0/0 plans/retries, list, 0 citations | Accurate indexed root listing. |
| purpose | rag_fallback, 13.32 s, 3/0 plans/retries, search, list, 0 citations, insufficient_agent_evidence | agent, 18.76 s, 6/2 plans/retries, list, list, list, search, 2 citations | Baseline abstained. Revised answer explains HTML/XML escaping with a README citation. |
| function | agent, 12.48 s, 4/0 plans/retries, search, read, list, 2 citations | agent, 11.60 s, 1/0 plans/retries, read, 1 citations | Revised answer cites the definition and branches after one file read. |
| follow-up | agent, 18.12 s, 3/0 plans/retries, search, search, 1 citations | agent, 16.79 s, 1/0 plans/retries, search, 6 citations | Both answer the __html__ branch. Revised run uses same-index conversation context and repeats details. |
| class | agent, 18.95 s, 4/0 plans/retries, search, list, list, 1 citations | agent, 13.24 s, 1/0 plans/retries, search, 1 citations | Revised answer explains timestamping and expiry from timed.py. |
| comparison | rag_fallback, 28.31 s, 4/2 plans/retries, list, 5 citations, no_verified_evidence | rag_fallback, 21.58 s, 1/0 plans/retries, search, 3 citations, incomplete_citation_coverage | Revised guard rejected agent citations that omitted one target. Fallback gave the correct None distinction. |
| dependencies | agent, 0.16 s, 0/0 plans/retries, none, 1 citations | agent, 0.24 s, 0/0 plans/retries, none, 1 citations | Both report no runtime declaration and cite the manifest. |
| unknown | rag_fallback, 5.39 s, 3/1 plans/retries, list, 0 citations, planner_invalid_arguments | rag_fallback, 10.11 s, 7/3 plans/retries, list, search, manifests (host: search), 0 citations, insufficient_agent_evidence | Both abstain without citations. Revised run spent more time. |
| repeat | agent, 10.94 s, 4/0 plans/retries, search, read, list, 2 citations | rag_fallback, 209.53 s, 1/0 plans/retries, read, 3 citations, llm_timeout | The baseline repeated the original cited answer. A revised persistence outcome was recorded separately if available. |
