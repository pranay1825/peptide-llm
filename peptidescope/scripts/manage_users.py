#!/usr/bin/env python3
"""Manage PeptideScope accounts (stored in data/users.json as bcrypt hashes).

  python scripts/manage_users.py add alice --name "Alice Smith" [--admin]
  python scripts/manage_users.py passwd alice
  python scripts/manage_users.py remove alice
  python scripts/manage_users.py list

With no --password flag a random one is generated and printed once.
"""

import argparse
import getpass
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.auth import hash_password, load_users, save_users  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add"); a.add_argument("username"); a.add_argument("--name")
    a.add_argument("--admin", action="store_true"); a.add_argument("--password")
    pw = sub.add_parser("passwd"); pw.add_argument("username"); pw.add_argument("--password")
    r = sub.add_parser("remove"); r.add_argument("username")
    sub.add_parser("list")
    args = p.parse_args()
    users = load_users()

    if args.cmd == "list":
        for u, d in sorted(users.items()):
            print(f"{u:20s} {d.get('role', 'member'):7s} {d.get('name', '')}")
        return
    if args.cmd == "remove":
        users.pop(args.username, None); save_users(users); print(f"Removed {args.username}")
        return

    if args.cmd == "passwd" and args.username not in users:
        sys.exit(f"No such user: {args.username}")
    password = (args.password or "").strip()   # sign-in strips spaces too
    generated = False
    if not password and sys.stdin.isatty() and args.cmd == "passwd":
        password = getpass.getpass("New password (Enter for a random one): ").strip()
        if password and getpass.getpass("Type it again: ").strip() != password:
            sys.exit("The two passwords did not match. Nothing was changed.")
    if not password:
        password, generated = secrets.token_urlsafe(9), True
    entry = users.get(args.username, {})
    entry["hash"] = hash_password(password)
    if args.cmd == "add":
        entry["name"] = args.name or args.username
        entry["role"] = "admin" if args.admin else "member"
    users[args.username] = entry
    save_users(users)
    print(f"Saved {args.username} ({entry.get('role', 'member')})")
    if generated:
        print(f"Password: {password}   <- share it privately; it is not shown again")


if __name__ == "__main__":
    main()
