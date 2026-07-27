# Text-to-SQL Agent — Progress Log

## Goal
Build an AI agent that converts natural language questions into SQL,
using Ollama (local Llama model) + SQLite (Chinook dataset), with an
agent loop that can inspect schema, run queries, and self-correct on errors.

## Status: Step 1 - Non-agentic baseline
Single call: NL question -> SQL out, executed manually to verify.

## Ground truth test questions (Chinook)
- [ ] Q6: Track name + album title (2-table join)
- [ ] Q7: Track + album + artist (3-table join)
- [ ] Q9: Customer with highest total spend (join + GROUP BY + ORDER BY)

## Build order
1. [ ] Non-agentic single call (schema hardcoded in prompt)
2. [ ] Add PRAGMA-based schema extraction (replace hardcoded schema)
3. [ ] Add tool-calling loop (run_query as a tool)
4. [ ] Add schema-inspection tools (list_tables, get_schema)
5. [ ] Add self-correction on query errors
6. [ ] Add safety guards (SELECT-only, LIMIT injection, timeouts, max iterations)
7. [ ] Eval against ground-truth set

## Notes / gotchas encountered
- Ollama/Llama tends to wrap SQL output in markdown fences even when told not to — need to strip these.
- Chinook naming: every column is prefixed with table name (e.g. CustomerId), which avoids ambiguity in joins.
- Track has no direct ArtistId - must join through Album.