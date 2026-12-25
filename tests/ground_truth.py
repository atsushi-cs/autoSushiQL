"""Questions about Chinook v1.4.5 with SQL that answers them.

sql       the reference query; its result is what a model's result is compared with
also      other readings of the question that are just as right
ordered   True when the question asks for an order, so row order is scored too
rows      how many rows the reference returns, and `first` its first row. The test
          suite checks both, so a wrong or changed reference can't go unnoticed.
trap      what models tend to get wrong here
"""

GROUND_TRUTH = [
    {
        "id": "track_count",
        "question": "How many tracks are in the database?",
        "sql": "SELECT COUNT(*) FROM Track",
        "rows": 1, "first": [3503],
    },
    {
        "id": "track_album",
        "question": "List the name of every track together with its album title.",
        "sql": "SELECT t.Name, al.Title FROM Track t JOIN Album al ON al.AlbumId = t.AlbumId",
        "rows": 3503,
        "trap": "adding a LIMIT, or dropping duplicates",
    },
    {
        "id": "track_artist",
        "question": "List the name of every track together with the name of its artist.",
        "sql": "SELECT t.Name, ar.Name FROM Track t JOIN Album al ON al.AlbumId = t.AlbumId "
               "JOIN Artist ar ON ar.ArtistId = al.ArtistId",
        "rows": 3503,
        "trap": "failure log 1-3: Track has no ArtistId, so the join goes through Album",
    },
    {
        "id": "top_customer",
        "question": "Which customer has spent the most in total? Give their first name, last name and total spend.",
        "sql": "SELECT c.FirstName, c.LastName, SUM(i.Total) FROM Customer c "
               "JOIN Invoice i ON i.CustomerId = c.CustomerId GROUP BY c.CustomerId "
               "ORDER BY 3 DESC LIMIT 1",
        "also": ["SELECT c.FirstName || ' ' || c.LastName, SUM(i.Total) FROM Customer c "
                 "JOIN Invoice i ON i.CustomerId = c.CustomerId GROUP BY c.CustomerId "
                 "ORDER BY 2 DESC LIMIT 1"],
        "rows": 1, "first": ["Helena", "Holý", 49.62],
    },
    {
        "id": "top_genres",
        "question": "Show the 5 genres with the most tracks, as genre name and track count, most tracks first.",
        "sql": "SELECT g.Name, COUNT(*) FROM Track t JOIN Genre g ON g.GenreId = t.GenreId "
               "GROUP BY g.GenreId ORDER BY 2 DESC LIMIT 5",
        "ordered": True,
        "rows": 5, "first": ["Rock", 1297],
        "trap": "failure log 4: joining MediaType and calling it genre",
    },
    {
        "id": "media_types",
        "question": "How many tracks are there for each media type? Give the media type name and the count.",
        "sql": "SELECT m.Name, COUNT(*) FROM Track t JOIN MediaType m ON m.MediaTypeId = t.MediaTypeId "
               "GROUP BY m.MediaTypeId",
        "rows": 5,
        "trap": "the mirror image of failure log 4",
    },
    {
        "id": "artist_albums",
        "question": "Which 3 artists have the most albums? Give artist name and number of albums, most first.",
        "sql": "SELECT ar.Name, COUNT(*) FROM Album al JOIN Artist ar ON ar.ArtistId = al.ArtistId "
               "GROUP BY ar.ArtistId ORDER BY 2 DESC LIMIT 3",
        "ordered": True,
        "rows": 3, "first": ["Iron Maiden", 21],
    },
    {
        "id": "artists_without_albums",
        "question": "How many artists have no albums?",
        "sql": "SELECT COUNT(*) FROM Artist WHERE ArtistId NOT IN (SELECT ArtistId FROM Album)",
        "rows": 1, "first": [71],
        "trap": "an inner join hides exactly the rows being asked for",
    },
    {
        "id": "sales_by_country",
        "question": "What are the total sales for each billing country? Give the country and total.",
        "sql": "SELECT BillingCountry, SUM(Total) FROM Invoice GROUP BY BillingCountry ORDER BY 2 DESC",
        "rows": 24, "first": ["USA", 523.06],
    },
    {
        "id": "sales_by_year",
        "question": "What were the total invoice sales in each year? Give the year and the total.",
        "sql": "SELECT strftime('%Y', InvoiceDate), SUM(Total) FROM Invoice GROUP BY 1",
        "rows": 5,
        "trap": "YEAR() doesn't exist in SQLite",
    },
    {
        "id": "invoices_2010",
        "question": "How many invoices were issued in 2010?",
        "sql": "SELECT COUNT(*) FROM Invoice WHERE strftime('%Y', InvoiceDate) = '2010'",
        "rows": 1, "first": [83],
    },
    {
        "id": "average_invoice",
        "question": "What is the average invoice total?",
        "sql": "SELECT AVG(Total) FROM Invoice",
        "rows": 1, "first": [5.65],
    },
    {
        "id": "longest_track",
        "question": "What is the name of the longest track, and how long is it in milliseconds?",
        "sql": "SELECT Name, Milliseconds FROM Track ORDER BY Milliseconds DESC LIMIT 1",
        "rows": 1, "first": ["Occupation / Precipice", 5286953],
    },
    {
        "id": "never_sold",
        "question": "How many tracks have never been sold?",
        "sql": "SELECT COUNT(*) FROM Track WHERE TrackId NOT IN (SELECT TrackId FROM InvoiceLine)",
        "rows": 1, "first": [1519],
        "trap": "needs an anti-join against InvoiceLine",
    },
    {
        "id": "genre_revenue",
        "question": "Which genre has earned the most revenue from invoice lines? Give the genre name and the revenue.",
        "sql": "SELECT g.Name, SUM(il.UnitPrice * il.Quantity) FROM InvoiceLine il "
               "JOIN Track t ON t.TrackId = il.TrackId JOIN Genre g ON g.GenreId = t.GenreId "
               "GROUP BY g.GenreId ORDER BY 2 DESC LIMIT 1",
        "rows": 1, "first": ["Rock", 826.65],
    },
    {
        "id": "direct_reports",
        "question": "How many employees report directly to each manager? Give the manager's last name and the count.",
        "sql": "SELECT m.LastName, COUNT(*) FROM Employee e JOIN Employee m ON m.EmployeeId = e.ReportsTo "
               "GROUP BY m.EmployeeId",
        "rows": 3,
        "trap": "a self-join; easy to get the direction backwards",
    },
    {
        "id": "support_rep_customers",
        "question": "How many customers does each support rep look after? Give the rep's last name and the customer count.",
        "sql": "SELECT e.LastName, COUNT(*) FROM Customer c JOIN Employee e ON e.EmployeeId = c.SupportRepId "
               "GROUP BY e.EmployeeId",
        "rows": 3,
        "trap": "a left join from Employee adds staff who aren't support reps",
    },
    {
        "id": "playlists_over_1000",
        "question": "Which playlists contain more than 1000 tracks? Give the playlist id, name and number of tracks.",
        "sql": "SELECT p.PlaylistId, p.Name, COUNT(*) FROM Playlist p "
               "JOIN PlaylistTrack pt ON pt.PlaylistId = p.PlaylistId "
               "GROUP BY p.PlaylistId HAVING COUNT(*) > 1000",
        "rows": 3,
        "trap": "two playlists are both called Music, so grouping by name merges them",
    },
]
