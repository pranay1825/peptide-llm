"""Simple accounts for lab members and reviewers.

Users live in data/users.json (bcrypt hashes), managed with scripts/manage_users.py.
Sessions are signed, time-limited cookies. Roles: "admin" sees every saved result,
"member" sees their own. Failed sign-ins are throttled (login).
"""

import json
import math
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

import bcrypt
from fastapi import HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner

from .config import settings

COOKIE = "peptide_session"
signer = TimestampSigner(settings.secret_key, salt="session")

# Failed sign-ins are counted over LOGIN_WINDOW seconds, per username and per client address; past either limit,
# sign-in is refused until the oldest failure in the window expires. The address limit is higher because visitors
# coming through the dev tunnel may all share one address.
LOGIN_WINDOW = 15 * 60
LOGIN_MAX_FAILS = 5
LOGIN_MAX_FAILS_ADDRESS = 30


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
    try:
        ok = bool(u) and bcrypt.checkpw(password.encode(), u["hash"].encode())
    except ValueError:      # bcrypt 5 refuses passwords over 72 bytes, which no stored hash can match
        ok = False
    if ok:
        return {"username": username, "name": u.get("name") or username, "role": u.get("role", "member")}
    return None


_fails = {"user": defaultdict(deque), "address": defaultdict(deque)}
_fails_lock = threading.Lock()


def login(username, password, address):
    """check_login, throttled: each attempt counts as a failure until its password proves right (so parallel guesses
    cannot slip past the limit); a username or address with too many recent failures is refused (429)."""
    now, name = time.time(), username.lower()
    with _fails_lock:
        for kind, key, limit in (("user", name, LOGIN_MAX_FAILS), ("address", address, LOGIN_MAX_FAILS_ADDRESS)):
            q = _fails[kind][key]
            while q and now - q[0] > LOGIN_WINDOW:
                q.popleft()
            if len(q) >= limit:
                wait = math.ceil((q[0] + LOGIN_WINDOW - now) / 60)
                raise HTTPException(429, f"Too many failed sign-ins. Try again in about {wait} minute{'s' * (wait != 1)}.")
        _fails["user"][name].append(now)
        _fails["address"][address].append(now)
        for table in _fails.values():       # forget usernames and addresses with no failure in the window
            if len(table) > 1000:
                for k in [k for k, q in table.items() if not q or now - q[-1] > LOGIN_WINDOW]:
                    del table[k]
    user = check_login(username, password)
    if user:
        with _fails_lock:                    # a right password clears the username and takes this attempt back
            _fails["user"].pop(name, None)
            if now in _fails["address"].get(address, ()):
                _fails["address"][address].remove(now)
    return user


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
    """Annotations, continued answers and follow-up questions each run the LLM on the whole evidence prompt; cap
    them together per user per hour."""
    if user["role"] == "admin":
        return
    q, now = _recent[user["username"]], time.time()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= settings.queries_per_hour:
        wait = math.ceil((q[0] + 3600 - now) / 60)
        raise HTTPException(429, f"Limit of {settings.queries_per_hour} model requests per hour reached (annotations, "
                                 f"continued answers and follow-up questions). Try again in about {wait} "
                                 f"minute{'s' * (wait != 1)}.")
    q.append(now)
