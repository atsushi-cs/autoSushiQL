GROUND_TRUTH = [
    {
        "question": "Write a query that lists each track's name alongside its album title.",
        "sql": "SELECT Album.Title, Track.Name FROM Album INNER JOIN Track ON Album.AlbumId = Track.AlbumId;",
        "expected_result": [("For Those About To Rock We Salute You", "For Those About To Rock (We Salute You)"),
                            ("Balls to the Wall","Balls to the Wall"),
                            ("Restless and Wild", "Fast As a Shark")],  # or just a note on what to check
    },
    {
        "question": "who's the artist for each track?",
        "sql": "SELECT Album.Title, Track.Name, Artist.Name FROM Artist INNER JOIN Album ON Artist.ArtistId = Album.ArtistId INNER JOIN Track ON Album.AlbumId = Track.AlbumId LIMIT 5;",
        "expected_result": ""

    }
    # ...
]