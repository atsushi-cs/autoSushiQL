# Text-to-SQL Agent — Progress Log

## Goal
Build an AI agent that converts natural language questions into SQL,
using Ollama (local Llama model) + SQLite (Chinook dataset), with an
agent loop that can inspect schema, run queries, and self-correct on errors.

## Status: Steps 3+5 done, plus API + web UI
Full tool-calling agent loop (run_query as a tool, streaming events), wrapped
in a FastAPI backend and a React chat frontend with a live tool-call log,
result tables, and a customizable chart builder. Users can upload their own
SQLite files or connect Postgres/MySQL via SQLAlchemy URL.

## Ground truth test questions (Chinook)
- [X] Q6: Track name + album title (2-table join)
- [X] Q7: Track + album + artist (3-table join)
- [X] Q9: Customer with highest total spend (join + GROUP BY + ORDER BY)

## Build order
1. [X] Non-agentic single call (schema hardcoded in prompt)
2. [X] Add PRAGMA-based schema extraction (replace hardcoded schema)
3. [X] Add tool-calling loop (run_query as a tool)
4. [ ] Add schema-inspection tools (list_tables, get_schema)
5. [X] Add self-correction on query errors (error fed back as tool result + system-prompt instruction to retry; works in practice, no hard guarantee)
6. [ ] Add safety guards (SELECT-only, LIMIT injection, timeouts — max iterations done)
7. [ ] Eval against ground-truth set

Added along the way:
- [X] Generalize db layer to SQLAlchemy — works with SQLite path or Postgres/MySQL URL (Postgres/MySQL untested against a live server)
- [X] FastAPI backend: upload/connect databases, /ask, streaming /ask/stream (NDJSON agent events)
- [X] React frontend: Claude-style chat UI, live tool-call "thinking" log, result tables, customizable chart builder (bar/line/area, series/axis pickers, light+dark)

## Notes / gotchas encountered
- Ollama/Llama tends to wrap SQL output in markdown fences even when told not to — need to strip these.
- Chinook naming: every column is prefixed with table name (e.g. CustomerId), which avoids ambiguity in joins.
- Track has no direct ArtistId - must join through Album.
- **Big one**: the original extract_schema reassigned schema_string inside the table loop instead of appending, so the model only ever saw ONE table (Track — last alphabetically). Every early experiment, including failure log entries 1–2, ran with a schema that was missing 10 of 11 tables. Fixed when moving to SQLAlchemy inspector.
- Before the system prompt had explicit instructions, the model would run one query, hit an error, and then just *describe* the fix in prose instead of retrying. Adding "if a query fails, fix the SQL and call run_query again" to the system prompt made it actually self-correct.
- Query results shown to the model are capped at 50 rows (full results would blow the context window on e.g. SELECT * FROM Track); the frontend gets up to 500 rows for tables/charts.

## Failure Log

### 1. Wrong join: Genre instead of Artist
- **Question**: "Get me a table with the tracks and their artist"
- **Generated SQL**: `SELECT T1.Name AS TrackName, T2.Name AS Artist FROM Track AS T1 INNER JOIN Genre AS T2 ON T1.GenreId = T2.GenreId`
- **Model**: llama3.1:8b
- **What's wrong**: Joined Track to Genre (via GenreId) and aliased it as "Artist" — genre names (e.g. "Rock", "Jazz") are not artist names. The query is syntactically valid and runs without error, but answers a different question than asked.
- **Likely cause**: Track's correct path to Artist is a 3-table join (Track -> Album -> Artist), not a direct FK. Track *does* have a direct GenreId FK, which may have been an easier/closer match for the model to reach for, even though it's semantically wrong.
- **Ideas to test**: 
  - Add an explicit note in the system prompt about the Track -> Album -> Artist join chain
  - Try few-shot example with a correct multi-hop join
  - Test if a larger model (e.g. 70B) avoids this
  - Check if this fails specifically on multi-hop joins vs. direct-FK joins

### 2. Hallucinating Table Columns: Trying to join Artist.MediaTypeId which DNE
- **Question**: "who's the artist for each track"
- **Generated SQL**: `SELECT T1.Name, T2.Artist FROM Track AS T1 INNER JOIN Artist AS T2 ON T1.MediaTypeId = T2.MediaTypeId for question 7`
- **Model**: llama3.1:8b
- **What's wrong**: The join itself is invalid. Artist doesn't have a MediaTypeId column at all. Also, the Artist table's actual name column is called Name not Artist.
- **Likely cause**: Due to using a smaller model, it is having difficult to keep track of the schema. It might be forgetting which FK points to which table and trying to make a direct jump from Track -> Artist instead of going through Album
- **Ideas to test**: 
  - Add an explicit note in the system prompt about the Track -> Album -> Artist join chain
  - Try few-shot example with a correct multi-hop join
  - Test if a larger model (e.g. 70B) avoids this

### 3. Wrong alias after adding explicit join-chain hint
- **Question**: "tracks and their artist" (same question, after adding specific join-chain hint to prompt)
- **Generated SQL**: `SELECT T2.Name FROM Track AS T1 INNER JOIN Album AS T2 ON T1.AlbumId = T2.AlbumId INNER JOIN Artist AS T3 ON T2.ArtistId = T3.ArtistId`
- **Model**: llama3.1:8b
- **What's wrong**: This query errors (`no such column: T2.Name`) rather than running with wrong results. The join chain itself is now fully correct (Track -> Album -> Artist, all 3 tables, matching the specific hint given) — but the SELECT references `T2.Name` (Album has no Name column, only Title) instead of `T3.Name` (Artist's actual name column).
- **Progress vs. prior entries**: The specific join-chain hint fixed the structural join problem from entry #2 (previously stopped one hop short). The remaining bug is narrower - a column/alias mismatch, not a missing join.
- **Ideas to test**:
  - Add explicit note that Track and Artist both have a "Name" column at different points in the chain, so double check aliasing is correct - a possible source of confusion
  - Test if this specific alias mistake recurs consistently, or was a one-off
  - Try few-shot example showing full correct query (chain + correct final column reference)
  - This is a good candidate to catch via self-correction (step 3) — SQL error can be fed back for a retry

### 4. Wrong dimension: grouped by MediaType, labeled as genre
- **Question**: "Show tracks per genre for the top 5 genres, as genre name and track count."
- **Generated SQL**: not captured verbatim (seen during frontend testing); the query joined Track to MediaType and aliased the media type name as `GenreName`
- **Model**: llama3.1:8b
- **What's wrong**: Returned media types (MPEG audio file, Protected AAC…) labeled as genres. Runs without error, answers a different question — same failure class as entry #1 (semantically wrong but syntactically valid), and this happened AFTER the schema bug fix, with the full schema visible.
- **Caveat**: same question answered correctly on other runs — it's intermittent, not systematic.
- **Ideas to test**:
  - Run the same question N times to measure how often the dimension swap happens
  - Few-shot example distinguishing Genre vs MediaType joins
  - These "valid SQL, wrong question" failures can't be caught by error-driven self-correction — they need eval against ground truth (step 7)