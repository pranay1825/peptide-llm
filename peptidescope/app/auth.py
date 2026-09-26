"""Simple accounts for lab members and reviewers.

Users live in data/users.json (bcrypt hashes), managed with scripts/manage_users.py.
Sessions are signed, time-limited cookies. Roles: "admin" sees every saved result,
"member" sees their own.
"""

import json
import time
from collections import defaultdict, deque
from pathlib import Path

import bcrypt
from fastapi import HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner

from .config import settings

COOKIE = "peptide_session"
signer = TimestampSigner(settings.secret_key, salt="session")


def load_users():
    p = Path(settings.users_file)
    return json.loads(p.read_text()) if p.exists() else {}


def save_users(users):
    p = Path(settings.users_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(users, indent=2))


def hash_password(pw):
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def check_login(username, password):
    u = load_users().get(username)
    if u and bcrypt.checkpw(password.encode(), u["hash"].encode()):
        return {"username": username, "name": u.get("name") or username, "role": u.get("role", "member")}
    return None


def make_cookie(username):
    return signer.sign(username).decode()


def current_user(request: Request):
    if not settings.auth_enabled:
        return {"username": "local", "name": "Local user", "role": "admin"}
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Please sign in.")
    try:
        username = signer.unsign(token, max_age=settings.session_hours * 3600).decode()
    except SignatureExpired:
        raise HTTPException(401, "Your session expired. Please sign in again.")
    except BadSignature:
        raise HTTPException(401, "Please sign in.")
    u = load_users().get(username)
    if not u:
        raise HTTPException(401, "This account no longer exists.")
    return {"username": username, "name": u.get("name") or username, "role": u.get("role", "member")}


_recent = defaultdict(deque)


def check_rate(user):
    """Each full annotation runs the LLM; cap per-user runs per hour."""
    if user["role"] == "admin":
        return
    q, now = _recent[user["username"]], time.time()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= settings.queries_per_hour:
        raise HTTPException(429, f"Limit of {settings.queries_per_hour} annotations per hour reached. Try again later.")
    q.append(now)
