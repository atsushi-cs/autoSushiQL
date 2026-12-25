# Text-to-SQL Agent — Progress Log

## Goal
Build an AI agent that converts natural language questions into SQL,
using Ollama (local Llama model) + SQLite (Chinook dataset), with an
agent loop that can inspect schema, run queries, and self-correct on errors.

## Status: all build steps done
A tool-calling agent on read-only connections, a choice of local or Claude
models, an eval, and a web UI with follow-ups, stop, editable SQL and CSV export.
Not tested yet: live Postgres/MySQL servers, and Claude models (no API key was set).

## Ground truth test questions (Chinook)
- [X] Q6: Track name + album title (2-table join)
- [X] Q7: Track + album + artist (3-table join)
- [X] Q9: Customer with highest total spend (join + GROUP BY + ORDER BY)

## Build order
1. [X] Non-agentic single call (schema hardcoded in prompt)
2. [X] Add PRAGMA-based schema extraction (replace hardcoded schema)
3. [X] Add tool-calling loop (run_query as a tool)
4. [X] Add schema-inspection tools (list_tables, get_schema), offered only when the schema is too big for the prompt
5. [X] Add self-correction on query errors (error fed back as tool result + system-prompt instruction to retry; works in practice, no hard guarantee)
6. [X] Add safety guards: SQL parser check, read-only connections, timeouts, row limits, limits on steps and tool calls
7. [X] Eval against ground-truth set (18 questions, results below)

Added along the way:
- [X] Generalize db layer to SQLAlchemy — works with SQLite path or Postgres/MySQL URL (Postgres/MySQL untested against a live server)
- [X] FastAPI backend: upload/connect databases, /ask, streaming /ask/stream (NDJSON agent events)
- [X] React frontend: Claude-style chat UI, live tool-call "thinking" log, result tables, customizable chart builder (bar/line/area, series/axis pickers, light+dark)
- [X] Model picker (Ollama and Claude), follow-up switch, stop button, SQL editor, CSV export
- [X] Bold text and inline code in answers are formatted instead of showing raw `**` and backticks
- [X] Demo video in `demo/`, recorded from the real app with qwen3:8b

## Next steps
- Run the Postgres and MySQL tests against throwaway servers (`TEST_POSTGRES_URL`, `TEST_MYSQL_URL`)
- Try and score a Claude model
- Decide whether qwen3:8b should be the default: more accurate, but about five times slower
- Cancel a running query on a database server when the user presses Stop (today it runs until its 15-second limit)

## Notes / gotchas encountered
- Ollama/Llama tends to wrap SQL output in markdown fences even when told not to — need to strip these.
- Chinook naming: every column is prefixed with table name (e.g. CustomerId), which avoids ambiguity in joins.
- Track has no direct ArtistId - must join through Album.
- **Big one**: the original extract_schema reassigned schema_string inside the table loop instead of appending, so the model only ever saw ONE table (Track — last alphabetically). Every early experiment, including failure log entries 1–2, ran with a schema that was missing 10 of 11 tables. Fixed when moving to SQLAlchemy inspector.
- Before the system prompt had explicit instructions, the model would run one query, hit an error, and then just *describe* the fix in prose instead of retrying. Adding "if a query fails, fix the SQL and call run_query again" to the system prompt made it actually self-correct.
- Query results shown to the model are capped at 50 rows (full results would blow the context window on e.g. SELECT * FROM Track); the frontend gets up to 500 rows for tables/charts.
- Before the safety work, a `DROP TABLE` written by the model really dropped the table.
- **History hurts small models.** With the previous question and its SQL in the prompt, llama3.1:8b got an unrelated question ("How many albums does Iron Maiden have?") right 0 of 6 times, against 2 of 3 without it, because it copied the earlier SQL. Real follow-ups worked 6 of 6. Asking the model to first rewrite the question to stand alone didn't help: it garbled questions that already did. So follow-up is a switch the user turns on.

## Eval results

Chinook, 18 questions, 2026-12-25, on this Mac:

| Model | Correct | Always right | Average time |
|---|---|---|---|
| qwen3:8b | 36/36 (100%) | 18/18 questions | 54s |
| llama3.1:8b | 48/54 (89%) | 12/18 questions | 10s |

- Qwen ran twice per question, Llama three times. The Qwen run predates the last fixes to stop, history and big databases; none of them changes the prompt for these questions. Llama scored 49/54 before those fixes, so they made no real difference.
- Qwen's times are too high: other work was using the same GPU during its run.
- Llama's mistakes move around between runs, so one run says little. Use `--repeat 3` or more before believing a difference.
- Big databases: on a throwaway one with 152 tables, llama3.1:8b never called `get_schema` and guessed column names until it ran out of steps (1 of 2 right). Failed queries there now come back with the real columns, and it got 5 of 5.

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

### 5. Album title returned as the artist (2 of 3 runs)
- **Question**: "List the name of every track together with the name of its artist."
- **Generated SQL**: `SELECT T.Name, A.Title FROM Track AS T INNER JOIN Album AS A ON T.AlbumId = A.AlbumId`
- **Model**: llama3.1:8b
- **What's wrong**: Stops at Album and calls the title the artist. Same family as entries 1 to 3, and still this model's weakest question.

### 6. Largest invoice instead of total spend (1 of 3 runs)
- **Question**: "Which customer has spent the most in total? ..."
- **Generated SQL**: `SELECT c.FirstName, c.LastName, i.Total FROM Customer c INNER JOIN Invoice i ON c.CustomerId = i.CustomerId ORDER BY i.Total DESC LIMIT 1`
- **Model**: llama3.1:8b
- **What's wrong**: No SUM or GROUP BY. It names the right customer by luck, with 25.86 instead of 49.62.

### 7. Track name reported as a genre (1 of 3 runs)
- **Question**: which genre earned the most revenue
- **Generated SQL**: joins Genre, but selects and groups by `t.Name`
- **Model**: llama3.1:8b
- **What's wrong**: Answers that the top genre is "The Trooper", which is a song.

### 8. A condition that can never be true (1 of 3 runs)
- **Question**: "How many artists have no albums?"
- **Generated SQL**: `SELECT COUNT(DISTINCT ArtistId) FROM Album WHERE AlbumId NOT IN (SELECT AlbumId FROM Album)`
- **Model**: llama3.1:8b
- **What's wrong**: Compares Album with itself, so it always returns 0. The answer is 71.

### 9. Question ignored completely
- **Question**: "Which 5 countries have spent the most?"
- **Generated SQL**: `SELECT ArtistId FROM Artist`
- **Model**: llama3.1:8b (seen once, while rehearsing the demo)
- **What's wrong**: The query has nothing to do with the question. The model then answered "The first 50 countries are: 1, 2, 3, ...". The follow-up "And in 2012 only?" was wrong too: it listed countries without adding up their spending. qwen3:8b got both right.
