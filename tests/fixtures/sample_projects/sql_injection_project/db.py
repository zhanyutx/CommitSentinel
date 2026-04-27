import sqlite3


def lookup_user(conn: sqlite3.Connection, username: str):
    query = f'SELECT id, username FROM users WHERE username = "{username}"'
    return conn.execute(query).fetchall()
