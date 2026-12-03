"""SQLite persistence: scans, sign-ups, funnel events, outreach log, suppression, Article 14 cases."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    domain TEXT NOT NULL, scanned_at TEXT NOT NULL, score INTEGER, grade TEXT, data TEXT NOT NULL,
    PRIMARY KEY (domain, scanned_at));
CREATE TABLE IF NOT EXISTS signups (
    id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, company TEXT, plan TEXT, source TEXT,
    consent INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT, data TEXT, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_kind_at ON events(kind, at);
CREATE TABLE IF NOT EXISTS outreach (
    id INTEGER PRIMARY KEY, domain TEXT NOT NULL, email TEXT, step INTEGER, status TEXT NOT NULL,
    at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS suppression (value TEXT PRIMARY KEY, reason TEXT, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL);
"""
FUNNEL = ("scan_started", "scan_done", "report_viewed", "classify", "pack_generated", "sbom_checked",
          "pricing_viewed", "plan_clicked", "signup")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str = ":memory:"):
        self._lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    def close(self) -> None:
        with self._lock:
            self.db.close()

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.db.execute(sql, args).fetchall()

    # scans
    def save_scan(self, scan: dict) -> None:
        self._exec("INSERT OR REPLACE INTO scans VALUES (?,?,?,?,?)",
                   (scan["domain"], scan["scanned_at"], scan.get("score"), scan.get("grade"), json.dumps(scan)))

    def latest_scan(self, domain: str, max_age_hours: float | None = None) -> dict | None:
        rows = self._all("SELECT data, scanned_at FROM scans WHERE domain=? ORDER BY scanned_at DESC LIMIT 1",
                         (domain,))
        if not rows:
            return None
        if max_age_hours is not None:
            scanned = datetime.fromisoformat(rows[0]["scanned_at"])
            if scanned.tzinfo is None:
                scanned = scanned.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - scanned > timedelta(hours=max_age_hours):
                return None
        return json.loads(rows[0]["data"])

    # sign-ups and funnel
    def add_signup(self, email: str, company: str = "", plan: str = "", source: str = "", consent: bool = False) -> bool:
        try:
            self._exec("INSERT INTO signups (email, company, plan, source, consent, created_at) VALUES (?,?,?,?,?,?)",
                       (email.lower(), company, plan, source, int(consent), _now()))
            return True
        except sqlite3.IntegrityError:
            self._exec("UPDATE signups SET plan=COALESCE(NULLIF(?, ''), plan) WHERE email=?", (plan, email.lower()))
            return False

    def signups(self) -> list[dict]:
        return [dict(r) for r in self._all("SELECT * FROM signups ORDER BY created_at")]

    def log_event(self, kind: str, ref: str = "", data: dict | None = None) -> None:
        self._exec("INSERT INTO events (kind, ref, data, at) VALUES (?,?,?,?)",
                   (kind, ref, json.dumps(data or {}), _now()))

    def funnel(self, since: str | None = None) -> dict:
        args: tuple = ()
        sql = "SELECT kind, COUNT(*) AS n, COUNT(DISTINCT ref) AS refs FROM events"
        if since:
            sql += " WHERE at >= ?"
            args = (since,)
        rows = {r["kind"]: {"events": r["n"], "distinct_refs": r["refs"]} for r in self._all(sql + " GROUP BY kind", args)}
        plans = {r["plan"] or "none": r["n"] for r in self._all("SELECT plan, COUNT(*) AS n FROM signups GROUP BY plan")}
        return {"steps": {k: rows.get(k, {"events": 0, "distinct_refs": 0}) for k in FUNNEL},
                "other": {k: v for k, v in rows.items() if k not in FUNNEL}, "signups_by_plan": plans}

    # outreach
    def log_outreach(self, domain: str, email: str, step: int, status: str) -> None:
        self._exec("INSERT INTO outreach (domain, email, step, status, at) VALUES (?,?,?,?,?)",
                   (domain, email, step, status, _now()))

    def outreach_history(self) -> list[dict]:
        return [dict(r) for r in self._all("SELECT domain, email, step, status, at FROM outreach ORDER BY id")]

    def contacted(self) -> set[str]:
        return {r["domain"] for r in self._all("SELECT DISTINCT domain FROM outreach")}

    def suppress(self, value: str, reason: str = "unsubscribed") -> None:
        self._exec("INSERT OR REPLACE INTO suppression VALUES (?,?,?)", (value.lower(), reason, _now()))

    def suppression(self) -> set[str]:
        return {r["value"] for r in self._all("SELECT value FROM suppression")}

    # Article 14 cases
    def save_case(self, case_dict: dict) -> None:
        self._exec("INSERT OR REPLACE INTO cases VALUES (?,?,?)", (case_dict["id"], json.dumps(case_dict), _now()))

    def get_case(self, case_id: str) -> dict | None:
        rows = self._all("SELECT data FROM cases WHERE id=?", (case_id,))
        return json.loads(rows[0]["data"]) if rows else None

    def cases(self) -> list[dict]:
        return [json.loads(r["data"]) for r in self._all("SELECT data FROM cases ORDER BY updated_at DESC")]
