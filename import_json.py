import json
import psycopg2

DATABASE_URL = "postgresql://medicare:pMtKL2WDNW3OLTRw3nRwn5p0BfVvitQW@dpg-d9s0fff40ujc73ccm14g-a.virginia-postgres.render.com:5432/medicare_gfdx?sslmode=require"

# connect database
conn = psycopg2.connect(DATABASE_URL)

# cursor
cur = conn.cursor()

# create table if not exists
cur.execute("""
CREATE TABLE IF NOT EXISTS medicines (
    id SERIAL PRIMARY KEY,
    problem TEXT,
    symptoms TEXT,
    suggestions TEXT
)
""")

# open json file
with open("data/medicines.json", "r", encoding="utf-8") as file:
    data = json.load(file)

# insert into database
for item in data:

    problem = item["problem"]

    symptoms = ", ".join(item["symptoms"])

    suggestions = ", ".join(item["suggestions"])

    cur.execute(
        """
        INSERT INTO medicines (problem, symptoms, suggestions)
        VALUES (%s, %s, %s)
        """,
        (problem, symptoms, suggestions)
    )

# save changes
conn.commit()

# close
cur.close()
conn.close()

print("Data inserted successfully!")

