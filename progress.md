# Text-to-SQL Agent — Progress Log

## Goal
Build an AI agent that converts natural language questions into SQL,
using Ollama (local Llama model) + SQLite (Chinook dataset), with an
agent loop that can inspect schema, run queries, and self-correct on errors.

## Status: Step 1 - Non-agentic baseline
Single call: NL question -> SQL out, executed manually to verify.

## Ground truth test questions (Chinook)
- [X] Q6: Track name + album title (2-table join)
- [X] Q7: Track + album + artist (3-table join)
- [X] Q9: Customer with highest total spend (join + GROUP BY + ORDER BY)

## Build order
1. [X] Non-agentic single call (schema hardcoded in prompt)
2. [X] Add PRAGMA-based schema extraction (replace hardcoded schema)
3. [ ] Add tool-calling loop (run_query as a tool)
4. [ ] Add schema-inspection tools (list_tables, get_schema)
5. [ ] Add self-correction on query errors
6. [ ] Add safety guards (SELECT-only, LIMIT injection, timeouts, max iterations)
7. [ ] Eval against ground-truth set

## Notes / gotchas encountered
- Ollama/Llama tends to wrap SQL output in markdown fences even when told not to — need to strip these.
- Chinook naming: every column is prefixed with table name (e.g. CustomerId), which avoids ambiguity in joins.
- Track has no direct ArtistId - must join through Album.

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