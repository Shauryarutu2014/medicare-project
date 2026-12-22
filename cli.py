"""Command line tools.

  python -m workspace.cli create-admin --email you@medicare.com --name "Your Name"
  python -m workspace.cli seed-demo      (fictional test accounts, random passwords)
  python -m workspace.cli reset-password --email you@medicare.com
"""
import argparse
import getpass
import secrets
import sys
from datetime import date

from . import db
from .security import EMAIL_RE, generate_temp_password, hash_password, validate_password


def _dept_id(conn, name):
    return conn.execute("SELECT id FROM ws_departments WHERE name=?", (name,)).fetchone()["id"]


def _insert(conn, email, name, role, dept, designation, password, must_change):
    ts = db.now()
    cur = conn.execute(
        """INSERT INTO ws_users(employee_id,email,full_name,role,department_id,designation,joining_date,is_active,
           password_hash,must_change_password,created_at,updated_at) VALUES (?,?,?,?,?,?,?,1,?,?,?,?)""",
        ("PENDING-" + secrets.token_hex(4), email.lower(), name, role, _dept_id(conn, dept), designation,
         date.today().isoformat(), hash_password(password), int(must_change), ts, ts))
    conn.execute("UPDATE ws_users SET employee_id=? WHERE id=?", (f"MC-{date.today().year}-{cur.lastrowid:04d}", cur.lastrowid))
    return cur.lastrowid


def create_admin(args):
    conn = db.connect()
    email = args.email.strip().lower()
    if not EMAIL_RE.match(email):
        sys.exit("Invalid email address.")
    password = getpass.getpass("Password for the new administrator: ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    problem = validate_password(conn, password, email, args.name)
    if problem:
        sys.exit(problem)
    try:
        uid = _insert(conn, email, args.name, "admin", "Administration", "System Administrator", password, False)
    except Exception as exc:
        sys.exit(f"Could not create the administrator: {exc}")
    print(f"Administrator created (id {uid}). Sign in at /workspace/login")


def seed_demo(args):
    conn = db.connect()
    people = [
        ("demo.admin@example.com", "Asha Verma (demo)", "admin", "Administration", "Operations Lead"),
        ("demo.engineer1@example.com", "Rohan Mehta (demo)", "engineer", "Software Development", "Software Engineer"),
        ("demo.engineer2@example.com", "Priya Nair (demo)", "engineer", "Engineering", "Senior Engineer"),
        ("demo.engineer3@example.com", "Kabir Singh (demo)", "engineer", "IT Support", "Support Engineer"),
    ]
    print("Fictional development accounts (passwords are random and shown only now):")
    for email, name, role, dept, desig in people:
        if conn.execute("SELECT 1 FROM ws_users WHERE email=?", (email,)).fetchone():
            print(f"  {email}: already exists")
            continue
        pw = generate_temp_password()
        _insert(conn, email, name, role, dept, desig, pw, False)
        print(f"  {email:32} {role:9} {pw}")


def reset_password(args):
    conn = db.connect()
    row = conn.execute("SELECT id FROM ws_users WHERE email=?", (args.email.strip().lower(),)).fetchone()
    if not row:
        sys.exit("No such account.")
    pw = generate_temp_password()
    conn.execute("UPDATE ws_users SET password_hash=?, must_change_password=1, updated_at=? WHERE id=?",
                 (hash_password(pw), db.now(), row["id"]))
    conn.execute("DELETE FROM ws_sessions WHERE user_id=?", (row["id"],))
    print("Temporary password (shown once; must be changed at next sign-in):", pw)


def main():
    p = argparse.ArgumentParser(prog="workspace")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin"); a.add_argument("--email", required=True); a.add_argument("--name", required=True); a.set_defaults(fn=create_admin)
    sub.add_parser("seed-demo").set_defaults(fn=seed_demo)
    r = sub.add_parser("reset-password"); r.add_argument("--email", required=True); r.set_defaults(fn=reset_password)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
