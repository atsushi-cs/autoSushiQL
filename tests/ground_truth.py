GROUND_TRUTH = [
    {
        "question": "Write a query that lists each track's name alongside its album title. Which two tables do you need, and what column joins them?",
        "sql": "SELECT Album.Title, Track.Name FROM Album INNER JOIN Track ON Album.AlbumId = Track.AlbumId;",
        "expected_result": [("For Those About To Rock We Salute You", "For Those About To Rock (We Salute You)"),
                            ("Balls to the Wall","Balls to the Wall"),
                            ("Restless and Wild", "Fast As a Shark")],  # or just a note on what to check
    },
    # ...
]