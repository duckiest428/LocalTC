"""Local airline operations: dispatches, ACARS records and the pilot's company mailbox."""

import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from localtc.config import data_dir


def _now() -> str:
    return datetime.now(UTC).isoformat()


class AirlineOperations:
    """Persistent operations available without an external virtual-airline service."""

    def __init__(self, path: Path | None = None, *, in_memory: bool = False) -> None:
        self._uri = in_memory
        self.path = (f"file:localtc-airline-{uuid.uuid4().hex}?mode=memory&cache=shared" if in_memory
                     else path or data_dir() / "airline-operations.db")
        self._anchor = sqlite3.connect(self.path, uri=self._uri, check_same_thread=False) if in_memory else None
        if not in_memory:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS dispatches (
                    id TEXT PRIMARY KEY, callsign TEXT NOT NULL, origin TEXT NOT NULL, destination TEXT NOT NULL,
                    aircraft TEXT NOT NULL, route TEXT NOT NULL, alternate TEXT NOT NULL, created_at TEXT NOT NULL,
                    status TEXT NOT NULL, mission_id TEXT NOT NULL DEFAULT '', mission_title TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY, dispatch_id TEXT, direction TEXT NOT NULL, subject TEXT NOT NULL,
                    body TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS acars (
                    id TEXT PRIMARY KEY, dispatch_id TEXT, kind TEXT NOT NULL, message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(dispatches)")}
            if "mission_id" not in columns:
                db.execute("ALTER TABLE dispatches ADD COLUMN mission_id TEXT NOT NULL DEFAULT ''")
            if "mission_title" not in columns:
                db.execute("ALTER TABLE dispatches ADD COLUMN mission_title TEXT NOT NULL DEFAULT ''")
            interrupted = db.execute(
                "SELECT id, mission_title FROM dispatches WHERE mission_id != '' "
                "AND status IN ('in_progress', 'awaiting_validation')"
            ).fetchall()
            for row in interrupted:
                db.execute("UPDATE dispatches SET status='closed' WHERE id=?", (row["id"],))
                title = row["mission_title"] or "career mission"
                self._acars(db, row["id"], "CANCELLED",
                            f"Dispatch closed after interrupted {title}")
        self._active_dispatch: str | None = None
        self._arrived_at = ""

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5, uri=self._uri)
        db.row_factory = sqlite3.Row
        return db

    def state(self, plan: dict[str, Any] | None = None) -> dict:
        with closing(self._connect()) as db:
            profile = {row["key"]: row["value"] for row in db.execute("SELECT key, value FROM profile")}
            dispatches = [dict(row) for row in db.execute(
                "SELECT * FROM dispatches ORDER BY created_at DESC LIMIT 20")]
            messages = [dict(row) for row in db.execute(
                "SELECT * FROM messages ORDER BY created_at DESC LIMIT 30")]
            acars = [dict(row) for row in db.execute(
                "SELECT * FROM acars ORDER BY created_at DESC LIMIT 50")]
        return {
            "profile": {"company": profile.get("company", "Independent"), "pilot": profile.get("pilot", "")},
            "plan": plan,
            "dispatches": dispatches,
            "messages": messages,
            "acars": acars,
            "external_delivery": False,
        }

    def set_profile(self, company: str, pilot: str) -> dict:
        company, pilot = company.strip(), pilot.strip()
        if not company or len(company) > 80:
            raise ValueError("Company name must be between 1 and 80 characters.")
        if len(pilot) > 80:
            raise ValueError("Pilot name must be 80 characters or fewer.")
        with closing(self._connect()) as db, db:
            db.executemany("INSERT INTO profile(key, value) VALUES(?, ?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (("company", company), ("pilot", pilot)))
        return {"company": company, "pilot": pilot}

    def create_dispatch(self, plan: dict[str, Any] | None, *, mission_id: str = "", mission_title: str = "") -> str:
        if not plan:
            raise ValueError("Load a flight plan before creating a dispatch.")
        origin = str(plan.get("origin") or "").strip().upper()
        destination = str(plan.get("destination") or "").strip().upper()
        callsign = str(plan.get("callsign") or "").strip().upper()
        if not origin or not destination or not callsign:
            raise ValueError("The flight plan needs a callsign, origin and destination.")
        if len(origin) != 4 or len(destination) != 4 or len(callsign) > 16:
            raise ValueError("The flight plan has invalid dispatch details.")
        dispatch_id = str(uuid.uuid4())
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO dispatches(id,callsign,origin,destination,aircraft,route,alternate,created_at,status,"
                "mission_id,mission_title) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'assigned', ?, ?)",
                (dispatch_id, callsign, origin, destination, str(plan.get("aircraft") or ""),
                 str(plan.get("route") or ""), str(plan.get("alternate") or ""), _now(), mission_id, mission_title))
            label = f" for mission {mission_title}" if mission_title else ""
            self._acars(db, dispatch_id, "DISPATCH", f"Dispatch assigned{label}: {callsign} {origin}-{destination}")
        return dispatch_id

    def accept_dispatch(self, dispatch_id: str) -> None:
        with closing(self._connect()) as db, db:
            result = db.execute("UPDATE dispatches SET status='accepted' WHERE id=? AND status='assigned'",
                                (dispatch_id,))
            if not result.rowcount:
                raise ValueError("That dispatch is no longer available to accept.")
            self._acars(db, dispatch_id, "ACCEPTED", "Pilot accepted the dispatch")

    def send_message(self, subject: str, body: str, dispatch_id: str = "") -> None:
        subject, body = subject.strip(), body.strip()
        if not subject or len(subject) > 100:
            raise ValueError("Message subject must be between 1 and 100 characters.")
        if not body or len(body) > 2000:
            raise ValueError("Message must be between 1 and 2,000 characters.")
        with closing(self._connect()) as db, db:
            if dispatch_id and not db.execute("SELECT 1 FROM dispatches WHERE id=?", (dispatch_id,)).fetchone():
                raise ValueError("The selected dispatch does not exist.")
            db.execute("INSERT INTO messages VALUES (?, ?, 'outbound', ?, ?, ?)",
                       (str(uuid.uuid4()), dispatch_id or None, subject, body, _now()))

    def flight_started(self, plan: dict[str, Any] | None, dispatch_id: str | None = None) -> None:
        self._arrived_at = ""
        self._active_dispatch = None
        if not plan:
            return
        with closing(self._connect()) as db, db:
            query = ("SELECT id FROM dispatches WHERE status='accepted' AND origin=? AND destination=? "
                     + ("AND id=? " if dispatch_id else "")
                     + "ORDER BY created_at DESC LIMIT 1")
            params = [str(plan.get("origin") or "").upper(), str(plan.get("destination") or "").upper()]
            if dispatch_id:
                params.append(dispatch_id)
            row = db.execute(query, params).fetchone()
            self._active_dispatch = row["id"] if row else None
            if self._active_dispatch:
                db.execute("UPDATE dispatches SET status='in_progress' WHERE id=?", (self._active_dispatch,))
                self._acars(db, self._active_dispatch, "OUT", "Flight started; dispatch is active")

    def observe(self, event: object) -> bool:
        from localtc.sim_api import FlightArrived, PhaseChanged, ReadbackEvaluated

        if isinstance(event, PhaseChanged):
            kind, message = "PHASE", f"Flight phase: {event.phase.replace('_', ' ').title()}"
        elif isinstance(event, ReadbackEvaluated):
            kind, message = "READBACK", f"ATC readback {event.status.replace('_', ' ')}: {event.instruction_id}"
        elif isinstance(event, FlightArrived):
            kind, message = "ARRIVAL", f"Arrived at {event.airport}, {event.gate}"
            self._arrived_at = event.airport
        else:
            return False
        with closing(self._connect()) as db, db:
            self._acars(db, self._active_dispatch, kind, message)
        return True

    def flight_ended(self, record: Any) -> None:
        if not self._active_dispatch:
            return
        with closing(self._connect()) as db:
            row = db.execute("SELECT mission_id FROM dispatches WHERE id=?", (self._active_dispatch,)).fetchone()
        mission_dispatch = bool(row and row["mission_id"])
        status = ("awaiting_validation" if mission_dispatch else
                  "completed" if record is not None and record.landed and
                  self._arrived_at == record.destination else "closed")
        message = (f"Flight logged: {record.origin}-{record.destination}" if record is not None
                   else "Flight ended without a logbook record")
        with closing(self._connect()) as db, db:
            db.execute("UPDATE dispatches SET status=? WHERE id=? AND status='in_progress'",
                       (status, self._active_dispatch))
            self._acars(db, self._active_dispatch, "CLOSE", message)
        self._active_dispatch = None
        self._arrived_at = ""

    def cancel_dispatch(self, dispatch_id: str | None, reason: str) -> None:
        if not dispatch_id:
            return
        with closing(self._connect()) as db, db:
            result = db.execute(
                "UPDATE dispatches SET status='closed' WHERE id=? "
                "AND status IN ('assigned','accepted','in_progress','awaiting_validation')",
                (dispatch_id,))
            if result.rowcount:
                self._acars(db, dispatch_id, "CANCELLED", reason)

    def record_mission_result(self, result: dict[str, Any]) -> None:
        dispatch_id = result.get("dispatch_id")
        if not dispatch_id:
            return
        outcome = str(result.get("status") or "incomplete").upper()
        completed = sum(bool(row.get("complete")) for row in result.get("objectives", []))
        total = len(result.get("objectives", []))
        with closing(self._connect()) as db, db:
            self._acars(db, dispatch_id, "MISSION", f"Mission {outcome}: {completed}/{total} objectives verified")
            db.execute("UPDATE dispatches SET status=? WHERE id=? AND status IN ('in_progress','awaiting_validation')",
                       ("completed" if outcome == "COMPLETED" else "closed", dispatch_id))

    @staticmethod
    def _acars(db: sqlite3.Connection, dispatch_id: str | None, kind: str, message: str) -> None:
        db.execute("INSERT INTO acars VALUES (?, ?, ?, ?, ?)",
                   (str(uuid.uuid4()), dispatch_id, kind, message, _now()))


from localtc.ops.careers import Career as Career
