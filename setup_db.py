import getpass

from db import connect, save_login

host = input("Postgres host [192.168.100.130]: ").strip() or "192.168.100.130"
port = input("Port [5434]: ").strip() or "5434"
db = input("Database name: ").strip()
user = input("Username: ").strip()
password = getpass.getpass("Password (hidden as you type): ")
if not (db and user and password):
    raise SystemExit("Database name, username and password are all needed. Run it again.")

print(f"Saved to {save_login(host, port, db, user, password)}")
con = connect()
print("Connected OK:", con.run("SELECT version()")[0][0])
con.close()
