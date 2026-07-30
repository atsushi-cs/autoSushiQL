import sqlite3

def extract_schema(database):
    conn = sqlite3.connect(database)

    cursor = conn.cursor()

    cursor.execute("SELECT name FROM sqlite_master WHERE type= 'table'")

    schema = cursor.fetchall()

    for i in schema:
        table_name = i[0]
        cursor.execute(f"PRAGMA table_info({table_name})")
        cols = cursor.fetchall()
        schema_string = f"Table:{i[0]} \n"
        for col in cols:
            display = f"   {col[1]}"
            if col[5] == 1:
                display += f" ({col[2]}, PK)"
            else:
                display += f" ({col[2]})"

            schema_string += display + "\n"

        cursor.execute(f"PRAGMA foreign_key_list({table_name})")
        fks = cursor.fetchall()
        for fk in fks:
            schema_string += f"FK: {fk[3]} -> {fk[2]}.{fk[4]} \n"
    
    conn.close()

    return schema_string
