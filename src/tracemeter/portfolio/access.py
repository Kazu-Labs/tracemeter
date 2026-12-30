"""Personal keys, one-use invitations and product-scoped ingestion credentials."""

from __future__ import annotations

import hashlib
import re
import secrets
import time

from fastapi import HTTPException


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Access:
    def __init__(self, space, admin):
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", admin or ""):
            raise ValueError(
                "Set TRACEMETER_ADMIN_KEY to a random URL-safe key of at least 32 characters."
            )
        self.admin = digest(admin)
        self.space = space
        with space.db(True) as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL, credential TEXT NOT NULL UNIQUE, expires REAL);
              CREATE TABLE IF NOT EXISTS sessions (
                credential TEXT PRIMARY KEY, member INTEGER NOT NULL, expires REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS collectors (key TEXT PRIMARY KEY, credential TEXT UNIQUE);
            """)
            owner = db.execute("SELECT credential FROM members WHERE id=1").fetchone()
            if not owner:
                db.execute("INSERT INTO members VALUES(1,'Owner','admin',?,NULL)", (self.admin,))
            elif owner[0] != self.admin:
                db.execute("DELETE FROM sessions WHERE member=1")
                db.execute("UPDATE members SET credential=? WHERE id=1", (self.admin,))

    def invite(self, name, role):
        from .core import label

        if role not in ("editor", "viewer"):
            raise ValueError("Choose editor or viewer.")
        key = secrets.token_urlsafe(32)
        with self.space.db(True) as db:
            taken = db.execute("SELECT 1 FROM members WHERE name=?", (label(name),)).fetchone()
            if taken:
                raise ValueError("That member already exists.")
            db.execute(
                "INSERT INTO members(name,role,credential,expires) VALUES(?,?,?,?)",
                (label(name), role, digest(key), time.time() + 86400),
            )
        return key

    def login(self, key):
        if not isinstance(key, str) or len(key) > 128:
            raise HTTPException(401, "Invalid or expired key.")
        now = time.time()
        token = secrets.token_urlsafe(32)
        personal = None
        with self.space.db(True) as db:
            member = db.execute(
                "SELECT * FROM members WHERE credential=?", (digest(key),)
            ).fetchone()
            if not member or (member["expires"] and member["expires"] <= now):
                raise HTTPException(401, "Invalid or expired key.")
            if member["expires"]:
                personal = secrets.token_urlsafe(32)
                db.execute(
                    "UPDATE members SET credential=?, expires=NULL WHERE id=?",
                    (digest(personal), member["id"]),
                )
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            db.execute(
                "INSERT INTO sessions VALUES (?,?,?)", (digest(token), member["id"], now + 43200)
            )
        return token, personal

    def member(self, session):
        if session:
            with self.space.db() as db:
                row = db.execute(
                    """SELECT m.id,m.name,m.role FROM members m
                    JOIN sessions s ON m.id=s.member WHERE s.credential=? AND s.expires>?""",
                    (digest(session), time.time()),
                ).fetchone()
                if row:
                    return dict(row)
        return None

    def revoke(self, member):
        if type(member) is not int or member <= 1:
            raise ValueError("Select an invited member.")
        with self.space.db(True) as db:
            db.execute("DELETE FROM sessions WHERE member=?", (member,))
            db.execute("DELETE FROM members WHERE id=?", (member,))

    def collector(self, key, disable=False):
        self.space.path(key)
        token = secrets.token_urlsafe(32)
        with self.space.db(True) as db:
            db.execute("DELETE FROM collectors WHERE key=?", (key,))
            if not disable:
                db.execute("INSERT INTO collectors VALUES(?,?)", (key, digest(token)))
                return token

    def verify_collector(self, key, authorization):
        if authorization.startswith("Bearer "):
            with self.space.db() as db:
                if db.execute(
                    "SELECT 1 FROM collectors WHERE key=? AND credential=?",
                    (key, digest(authorization[7:])),
                ).fetchone():
                    return
        raise HTTPException(401, "A product ingestion key is required.")
