"""Versioned local evidence store. Replay uses the version known at the cutoff."""
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .models import Event, Relationship, Settings, now

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "msmi.sqlite3"


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


class Store:
    def __init__(self, path=None):
        self.path = Path(path or DB_PATH)

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=15)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript("""
            CREATE TABLE IF NOT EXISTS schema_version(version INTEGER PRIMARY KEY);
            INSERT OR IGNORE INTO schema_version VALUES(1);
            CREATE TABLE IF NOT EXISTS event_versions(
              id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, revision INTEGER NOT NULL,
              known_at TEXT NOT NULL, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
              UNIQUE(event_id,revision));
            CREATE INDEX IF NOT EXISTS event_replay ON event_versions(known_at,event_id);
            CREATE TABLE IF NOT EXISTS source_health(
              id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, checked_at TEXT NOT NULL,
              status TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings_versions(id INTEGER PRIMARY KEY, known_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS relationships(id INTEGER PRIMARY KEY, recorded_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS entities(entity_id TEXT PRIMARY KEY, name TEXT NOT NULL, first_seen TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS score_history(id INTEGER PRIMARY KEY, scored_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, revision INTEGER NOT NULL,
              created_at TEXT NOT NULL, severity TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(event_id,revision));
            """)
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def settings(self, as_of=None):
        with self.connection() as con:
            row = con.execute("SELECT payload FROM settings_versions WHERE known_at<=? ORDER BY id DESC LIMIT 1", (as_of.isoformat(),)).fetchone() if as_of else con.execute("SELECT payload FROM settings WHERE id=1").fetchone()
        return Settings.model_validate_json(row[0]) if row else Settings()

    def save_settings(self, settings):
        with self.connection() as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES(1,?)", (settings.model_dump_json(),))
            con.execute("INSERT INTO settings_versions(known_at,payload) VALUES(?,?)", (now().isoformat(), settings.model_dump_json()))

    def put(self, event: Event, observed=None):
        observed = observed or now()
        if observed.utcoffset() is None:
            raise ValueError("Observation timestamp must include timezone")
        payload = event.model_dump(mode="json")
        fingerprint = sha256(encoded({k: v for k, v in payload.items() if k not in (
            "retrieved_at", "first_observed_at", "last_updated_at")}).encode()).hexdigest()
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            previous = con.execute("SELECT * FROM event_versions WHERE event_id=? ORDER BY revision DESC LIMIT 1",
                                   (event.event_id,)).fetchone()
            if previous and previous["fingerprint"] == fingerprint:
                return previous["revision"], False
            revision = previous["revision"] + 1 if previous else 1
            if previous:
                payload["first_observed_at"] = json.loads(previous["payload"])["first_observed_at"]
            else:
                payload["first_observed_at"] = observed.isoformat()
            payload["retrieved_at"] = observed.isoformat()
            # Never backdate a newly observed revision to the original article's date.
            known = max(observed, event.first_available_at or observed)
            if previous:
                known = max(known, datetime.fromisoformat(previous["known_at"]))
            con.execute("INSERT INTO event_versions(event_id,revision,known_at,fingerprint,payload) VALUES(?,?,?,?,?)",
                        (event.event_id, revision, known.isoformat(), fingerprint, encoded(payload)))
            for name in [event.primary_entity, event.actual_transaction_owner, *event.related_entities]:
                if name:
                    con.execute("INSERT OR IGNORE INTO entities VALUES(?,?,?)",
                                (sha256(name.casefold().encode()).hexdigest()[:32], name, observed.isoformat()))
        return revision, True

    def events(self, as_of=None, limit=5000):
        cutoff = (as_of or now()).isoformat()
        with self.connection() as con:
            rows = con.execute("""SELECT v.* FROM event_versions v JOIN
              (SELECT event_id,MAX(revision) revision FROM event_versions WHERE known_at<=? GROUP BY event_id) latest
              ON v.event_id=latest.event_id AND v.revision=latest.revision
              ORDER BY v.known_at DESC LIMIT ?""", (cutoff, limit)).fetchall()
        return [{**json.loads(r["payload"]), "revision": r["revision"], "known_at": r["known_at"]} for r in rows]

    def revisions(self, event_id):
        with self.connection() as con:
            return [{"revision": r["revision"], "known_at": r["known_at"], "event": json.loads(r["payload"])}
                    for r in con.execute("SELECT * FROM event_versions WHERE event_id=? ORDER BY revision", (event_id,))]

    def initial_events(self, as_of):
        """Event studies retain original reports, including ones corrected later."""
        with self.connection() as con:
            rows = con.execute("SELECT * FROM event_versions WHERE revision=1 AND known_at<=? ORDER BY known_at LIMIT 5000",
                               (as_of.isoformat(),)).fetchall()
        return [{**json.loads(r["payload"]), "revision": 1, "known_at": r["known_at"]} for r in rows]

    def record_health(self, source_id, status, details):
        stamp = now().isoformat()
        with self.connection() as con:
            con.execute("INSERT INTO source_health(source_id,checked_at,status,payload) VALUES(?,?,?,?)",
                        (source_id, stamp, status, encoded(details)))

    def health(self):
        with self.connection() as con:
            rows = con.execute("SELECT * FROM source_health WHERE id IN (SELECT MAX(id) FROM source_health GROUP BY source_id)").fetchall()
            success = {r[0]: r[1] for r in con.execute("SELECT source_id,MAX(checked_at) FROM source_health WHERE status IN ('available','empty','partial') GROUP BY source_id")}
        return {r["source_id"]: {"status": r["status"], "checked_at": r["checked_at"],
                                "last_successful_sync": success.get(r["source_id"]), **json.loads(r["payload"])} for r in rows}

    def save_relationship(self, relationship: Relationship):
        with self.connection() as con:
            con.execute("INSERT INTO relationships(recorded_at,payload) VALUES(?,?)", (now().isoformat(), relationship.model_dump_json()))

    def relationships(self, as_of=None):
        cutoff = as_of or now()
        with self.connection() as con:
            values = [json.loads(r[0]) for r in con.execute("SELECT payload FROM relationships WHERE recorded_at<=?", (cutoff.isoformat(),))]
        return [v for v in values if v["valid_from"] <= str(cutoff.date()) and
                (not v["valid_to"] or v["valid_to"] >= str(cutoff.date())) and datetime.fromisoformat(v["last_verified_at"]) <= cutoff]

    def record_run(self, report):
        stamp = now().isoformat()
        with self.connection() as con:
            con.execute("INSERT INTO runs(started_at,payload) VALUES(?,?)", (stamp, encoded(report)))

    def record_scores(self, report):
        with self.connection() as con:
            con.execute("INSERT INTO score_history(scored_at,payload) VALUES(?,?)", (now().isoformat(), encoded(report)))

    def alert(self, event, revision, quality, settings, materiality=None):
        corrected = event.verification_status.value in ("CORRECTED", "RETRACTED")
        if not corrected and (quality is None or quality < settings.alert_threshold or not event.authenticated or
                              event.claim_type == "rumor" or (materiality if materiality is not None else event.materiality or 0) < 60):
            return
        stamp = now()
        with self.connection() as con:
            old = con.execute("SELECT * FROM alerts WHERE event_id=? ORDER BY id DESC LIMIT 1", (event.event_id,)).fetchone()
            if old and not corrected and (stamp - datetime.fromisoformat(old["created_at"])).total_seconds() < settings.alert_cooldown_seconds:
                return
            severity = "HIGH" if corrected else "CRITICAL" if quality >= 90 else "HIGH" if quality >= 80 else "MEDIUM" if quality >= 65 else "LOW" if quality >= 40 else "INFORMATIONAL"
            data = {"headline": event.headline, "ticker": event.ticker, "source_url": event.source_url,
                    "verification_status": event.verification_status.value, "quality": quality}
            con.execute("INSERT OR IGNORE INTO alerts(event_id,revision,created_at,severity,payload) VALUES(?,?,?,?,?)",
                        (event.event_id, revision, stamp.isoformat(), severity, encoded(data)))

    def history(self, table, limit=200):
        if table not in ("alerts", "runs", "score_history", "entities"):
            raise ValueError("Unknown history table")
        with self.connection() as con:
            return [dict(r) for r in con.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT ?", (limit,))]

    def prune(self, retention_days):
        cutoff = (now() - timedelta(days=retention_days)).isoformat()
        # Explicit maintenance only. Entire old event histories are deleted together.
        with self.connection() as con:
            con.execute("DELETE FROM event_versions WHERE event_id IN (SELECT event_id FROM event_versions GROUP BY event_id HAVING MAX(known_at)<?)", (cutoff,))
            for table, field in (("alerts", "created_at"), ("runs", "started_at"), ("score_history", "scored_at"), ("source_health", "checked_at")):
                con.execute(f"DELETE FROM {table} WHERE {field}<?", (cutoff,))
        return {"history_available_after": cutoff, "warning": "Deleted history cannot be replayed; retain archives for research."}
