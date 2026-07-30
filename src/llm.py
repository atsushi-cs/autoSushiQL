import requests
from db import extract_schema

DATA = "data/Chinook_Sqlite.sqlite"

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

    response = requests.post(
        "http://localhost:11434/api/chat",
        json={
            "model": model,
            "messages": messages,
            "stream": False
        }
    )
    
    print(response.json())

ask_llm("who's the artist for each track", extract_schema(DATA))