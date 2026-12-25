"""Step 1 of the build: a single model call with no tools or retries.

Kept for comparison with the agent loop. Run it with `python src/llm.py`.
"""

import ollama

from config import SAMPLE_DATABASE
from db import extract_schema


def ask_llm(question, schema, model="llama3.1:8b"):
    sys_msg = ("You are a SQL assistant that converts natural language questions into SQLite queries." 
               f" Here is the schema \n{schema} \n"
               "Structure your response WITH ONLY the SQL, no explanation and no markdown fences \n"
               "Track connects to Artist through Album: Track.AlbumId -> Album.AlbumId -> Album.ArtistId -> Artist.ArtistId"
    )
    messages = [
    {"role": "system", "content": sys_msg},
    {"role": "user", "content": question}
    ]

    return ollama.Client(timeout=180).chat(model=model, messages=messages).message.content


if __name__ == "__main__":
    print(ask_llm("who's the artist for each track", extract_schema(SAMPLE_DATABASE)))
