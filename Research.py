import psycopg2

conn = psycopg2.connect(
    host="dpg-d99gs33eo5us738h3u30-a.virginia-postgres.render.com",
    database="medicare_pfyu",
    user="medicare_user",
    password="WicPIOZKDCqdhUbZdYWG7QuGa6HA1Go9",
    port="5432",
    sslmode="require"
)

print("Connected Successfully!")
conn.close()