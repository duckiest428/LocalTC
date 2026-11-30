"""Career paths and declarative, simulator-validated mission operations."""

import json
import os
import sqlite3
import time
import uuid
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from localtc.config import data_dir
from localtc.sim_api.geo import haversine_nm


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class CareerTrack:
    id: str
    title: str
    role: str
    description: str
    ranks: tuple[str, ...]


@dataclass(frozen=True)
class Objective:
    id: str
    label: str
    metric: str
    operator: str
    target: str | float | int
    unit: str = ""


@dataclass(frozen=True)
class Mission:
    id: str
    career_id: str
    sequence: int
    title: str
    description: str
    story: str
    difficulty: str
    origin: str
    destination: str
    alternate: str
    aircraft_category: str
    aircraft_types: tuple[str, ...]
    rules: str
    cruise_ft: int
    estimated_min: int
    reward_xp: int
    objectives: tuple[Objective, ...]
    dispatch: bool = False


def _o(id: str, label: str, metric: str, operator: str, target: str | float | int, unit: str = "") -> Objective:
    return Objective(id, label, metric, operator, target, unit)


CAREERS = (
    CareerTrack("airline", "Airline Pilot", "Scheduled operations",
                "Build airline experience from a first dispatch to long-haul operations.",
                ("Cadet", "Regional First Officer", "First Officer", "Senior First Officer", "Captain")),
    CareerTrack("cargo", "Cargo Pilot", "Freight operations",
                "Move virtual freight through regional, night and network operations. Cargo payload is a mission brief, not a simulator-detected payload.",
                ("Courier", "Regional Freight Pilot", "Night Operations Pilot", "Network Captain", "Special Operations Captain")),
    CareerTrack("general-aviation", "General Aviation", "Private and utility flying",
                "Develop cross-country, navigation, mountain and distance experience in light aircraft.",
                ("Student", "Cross-Country Pilot", "Navigator", "Mountain Pilot", "Utility Pilot")),
    CareerTrack("training", "Flight Training", "Structured pilot training",
                "Practice radio, landing and IFR flight-plan discipline using LocalTC's real flight and ATC records.",
                ("Trainee", "Radio Student", "Landing Student", "Instrument Student", "Commercial Graduate")),
    CareerTrack("exploration", "Exploration & Special Missions", "Discovery assignments",
                "Visit distinctive destinations, handle remote routes and complete longer expeditions.",
                ("Explorer", "Regional Explorer", "Remote Explorer", "Expedition Pilot", "World Traveler")),
)

MISSIONS = (
    Mission("first-landing", "airline", 1, "First Dispatch", "Take your first assigned airline flight from Seattle to Portland.",
            "Dispatch has assigned a short Pacific Northwest familiarization sector. Fly the filed IFR plan and park at the destination.",
            "Introductory", "KSEA", "KPDX", "", "narrowbody", ("B738", "A320", "A319", "B737"), "IFR", 18000, 55, 100,
            (_o("depart", "Depart from the assigned airport", "departure", "eq", "KSEA"),
             _o("arrive", "Park at the planned destination", "arrival", "eq", "KPDX"),
             _o("land", "Complete an airborne flight and arrival", "landed", "eq", 1),
             _o("radio", "Read back at least one ATC instruction correctly", "readbacks_correct", "gte", 1)),
            dispatch=True),
    Mission("airline-regional", "airline", 2, "Regional Link", "Operate a longer regional sector from Portland to San Francisco.",
            "The afternoon schedule needs a reliable regional connection. Complete the planned sector and maintain clear ATC readbacks.",
            "Easy", "KPDX", "KSFO", "", "narrowbody", ("B738", "A320", "A319", "B737"), "IFR", 30000, 100, 150,
            (_o("depart", "Verify departure at Portland", "departure", "eq", "KPDX"),
             _o("arrive", "Arrive at San Francisco", "arrival", "eq", "KSFO"),
             _o("distance", "Log at least 400 NM airborne", "distance_nm", "gte", 400, "NM"),
             _o("radio", "Complete two correct readbacks", "readbacks_correct", "gte", 2)),
            dispatch=True),
    Mission("airline-coastal", "airline", 3, "Coastal Turn", "Fly a coastal schedule from Los Angeles to San Francisco.",
            "A busy coastal turn rewards a stable arrival. Use LocalTC ATC, reach the filed destination and keep the recorded touchdown rate within the brief.",
            "Intermediate", "KLAX", "KSFO", "", "narrowbody", ("A320", "A319", "B738", "B737"), "IFR", 28000, 85, 175,
            (_o("arrival", "Arrive at the scheduled destination", "arrival", "eq", "KSFO"),
             _o("land", "Complete the landing", "landed", "eq", 1),
             _o("touchdown", "Recorded touchdown rate no greater than 900 ft/min", "landing_rate", "lte", 900, "ft/min"),
             _o("radio", "Complete three correct readbacks", "readbacks_correct", "gte", 3)),
            dispatch=True),
    Mission("airline-alternate", "airline", 4, "Hub and Alternate", "Plan an IFR hub flight with a filed alternate.",
            "Weather planning is part of the assignment. File Philadelphia as the alternate for the New York arrival and complete the sector.",
            "Advanced", "KATL", "KJFK", "KPHL", "narrowbody", ("B738", "A320", "B737", "A321"), "IFR", 34000, 145, 225,
            (_o("arrival", "Arrive at the filed destination", "arrival", "eq", "KJFK"),
             _o("alternate", "Keep the mission alternate in the flight plan", "alternate", "eq", "KPHL"),
             _o("rules", "File and fly under IFR", "rules", "eq", "IFR"),
             _o("radio", "Complete three correct readbacks", "readbacks_correct", "gte", 3)),
            dispatch=True),
    Mission("airline-longhaul", "airline", 5, "Long-Haul Qualification", "Complete a long domestic airline sector in a widebody.",
            "This qualification sector tests sustained flight and disciplined arrival planning. The simulator does not model passenger service; the assignment validates aircraft, route and flight evidence.",
            "Advanced", "KJFK", "KMIA", "KTPA", "widebody", ("B772", "B77W", "B788", "B789", "A330", "A359"), "IFR", 36000, 180, 275,
            (_o("arrival", "Arrive at Miami", "arrival", "eq", "KMIA"),
             _o("distance", "Log at least 900 NM airborne", "distance_nm", "gte", 900, "NM"),
             _o("alternate", "File the assigned Tampa alternate", "alternate", "eq", "KTPA"),
             _o("duration", "Log at least 120 airborne minutes", "air_min", "gte", 120, "min")),
            dispatch=True),

    Mission("cargo-first", "cargo", 1, "First Freight Run", "Carry a virtual priority shipment from Seattle to Spokane.",
            "A time-sensitive freight consignment is ready at the ramp. The simulator has no cargo manifest, so the dispatch and route define the virtual payload.",
            "Introductory", "KSEA", "KGEG", "", "turboprop", ("C208", "PC12", "BE20"), "IFR", 18000, 75, 100,
            (_o("depart", "Verify departure from Seattle", "departure", "eq", "KSEA"),
             _o("arrival", "Arrive at Spokane", "arrival", "eq", "KGEG"),
             _o("distance", "Log at least 150 NM airborne", "distance_nm", "gte", 150, "NM"),
             _o("land", "Complete a logged landing", "landed", "eq", 1)),
            dispatch=True),
    Mission("cargo-regional", "cargo", 2, "Desert Freight", "Connect Los Angeles and Las Vegas with a regional freight load.",
            "A regional sort needs an evening feeder. Fly the assigned turboprop to Las Vegas and record a safe arrival.",
            "Easy", "KLAX", "KLAS", "", "turboprop", ("C208", "PC12", "BE20"), "IFR", 16000, 65, 150,
            (_o("arrival", "Arrive at Las Vegas", "arrival", "eq", "KLAS"),
             _o("distance", "Log at least 180 NM airborne", "distance_nm", "gte", 180, "NM"),
             _o("radio", "Complete two correct readbacks", "readbacks_correct", "gte", 2)),
            dispatch=True),
    Mission("cargo-night", "cargo", 3, "Night Sort", "Fly the Dallas–Memphis freight lane during simulator night.",
            "The overnight hub connection is ready. Night is measured from the simulator's Zulu-time telemetry; if the simulator does not provide it, the objective cannot be credited.",
            "Intermediate", "KDFW", "KMEM", "", "turboprop", ("C208", "PC12", "BE20"), "IFR", 20000, 100, 200,
            (_o("arrival", "Arrive at Memphis", "arrival", "eq", "KMEM"),
             _o("night", "Spend at least 10 airborne minutes in simulator night", "night_air_min", "gte", 10, "min"),
             _o("land", "Complete the logged arrival", "landed", "eq", 1)),
            dispatch=True),
    Mission("cargo-network", "cargo", 4, "Network Transfer", "Transfer freight between Atlanta and Miami.",
            "Move a high-priority virtual transfer through the southern network. Dispatch acceptance and the logged route are part of the assignment.",
            "Advanced", "KATL", "KMIA", "", "turboprop", ("C208", "PC12", "BE20"), "IFR", 24000, 130, 225,
            (_o("arrival", "Arrive at Miami", "arrival", "eq", "KMIA"),
             _o("distance", "Log at least 500 NM airborne", "distance_nm", "gte", 500, "NM"),
             _o("dispatch", "Start from an accepted LocalTC dispatch", "dispatch", "eq", 1),
             _o("radio", "Complete three correct readbacks", "readbacks_correct", "gte", 3)),
            dispatch=True),
    Mission("cargo-special", "cargo", 5, "High Country Delivery", "Deliver virtual medical supplies from Denver to Albuquerque.",
            "A remote clinic needs an urgent supply run. The terrain is real; LocalTC validates the recorded altitude and arrival, not a simulated cargo payload.",
            "Advanced", "KDEN", "KABQ", "", "turboprop", ("C208", "PC12", "BE20"), "IFR", 22000, 100, 275,
            (_o("arrival", "Arrive at Albuquerque", "arrival", "eq", "KABQ"),
             _o("altitude", "Reach at least 12,000 ft MSL", "max_alt_ft", "gte", 12000, "ft"),
             _o("land", "Complete the logged landing", "landed", "eq", 1)),
            dispatch=True),

    Mission("ga-first", "general-aviation", 1, "Local Familiarization", "Take a short familiarization flight from Boeing Field to Paine Field.",
            "Get comfortable with the aircraft and nearby airports. The plan is VFR and the arrival is checked from simulator position and parking events.",
            "Introductory", "KBFI", "KPAE", "", "piston-single", ("C172", "C152", "PA28", "DA40", "SR22"), "VFR", 4500, 35, 100,
            (_o("depart", "Verify departure from Boeing Field", "departure", "eq", "KBFI"),
             _o("arrival", "Arrive at Paine Field", "arrival", "eq", "KPAE"),
             _o("touchdown", "Recorded touchdown rate no greater than 900 ft/min", "landing_rate", "lte", 900, "ft/min"),
             _o("land", "Complete an airborne flight", "landed", "eq", 1))),
    Mission("ga-cross-country", "general-aviation", 2, "First Cross-Country", "Navigate from Boston to Portland, Maine.",
            "A practical cross-country exercise: use the filed VFR route and reach the destination with a real logged flight.",
            "Easy", "KBOS", "KPWM", "", "piston-single", ("C172", "C152", "PA28", "DA40", "SR22"), "VFR", 6500, 60, 150,
            (_o("arrival", "Arrive at Portland, Maine", "arrival", "eq", "KPWM"),
             _o("distance", "Log at least 75 NM airborne", "distance_nm", "gte", 75, "NM"),
             _o("duration", "Log at least 35 airborne minutes", "air_min", "gte", 35, "min"))),
    Mission("ga-navigation", "general-aviation", 3, "Coastal Navigation", "Follow a VFR coastal route from San Francisco to Monterey.",
            "A scenic navigation assignment along the California coast. The briefing route is a reference; the completed distance and arrival are measured from flight telemetry.",
            "Intermediate", "KSFO", "KMRY", "", "piston-single", ("C172", "PA28", "DA40", "SR22"), "VFR", 6500, 55, 175,
            (_o("arrival", "Arrive at Monterey", "arrival", "eq", "KMRY"),
             _o("distance", "Log at least 65 NM airborne", "distance_nm", "gte", 65, "NM"),
             _o("land", "Complete a logged landing", "landed", "eq", 1))),
    Mission("ga-mountain", "general-aviation", 4, "Mountain Crossing", "Cross the Rockies from Aspen to Denver.",
            "Terrain clearance is central to this VFR assignment. LocalTC checks recorded maximum altitude and destination arrival; it does not claim to evaluate pilot judgment or terrain clearance margins.",
            "Advanced", "KASE", "KDEN", "", "piston-single", ("C172", "PA28", "DA40", "SR22"), "VFR", 14000, 65, 225,
            (_o("arrival", "Arrive at Denver", "arrival", "eq", "KDEN"),
             _o("altitude", "Reach at least 12,000 ft MSL", "max_alt_ft", "gte", 12000, "ft"),
             _o("distance", "Log at least 100 NM airborne", "distance_nm", "gte", 100, "NM"))),
    Mission("ga-distance", "general-aviation", 5, "Desert Range", "Complete a longer VFR flight from Los Angeles to Las Vegas.",
            "A demanding light-aircraft cross-country over the desert. The mission needs an actual aircraft identity and a completed logbook flight.",
            "Advanced", "KLAX", "KLAS", "", "piston-single", ("C172", "PA28", "DA40", "SR22"), "VFR", 10500, 100, 275,
            (_o("arrival", "Arrive at Las Vegas", "arrival", "eq", "KLAS"),
             _o("distance", "Log at least 170 NM airborne", "distance_nm", "gte", 170, "NM"),
             _o("duration", "Log at least 75 airborne minutes", "air_min", "gte", 75, "min"))),

    Mission("training-familiarization", "training", 1, "Airport-to-Airport Basics", "Practice a short VFR flight from Paine Field to Boeing Field.",
            "A first structured exercise: taxi, communicate with ATC when appropriate, fly the short sector and park at the destination.",
            "Introductory", "KPAE", "KBFI", "", "piston-single", ("C172", "C152", "PA28", "DA40"), "VFR", 4500, 35, 100,
            (_o("departure", "Verify departure from Paine Field", "departure", "eq", "KPAE"),
             _o("arrival", "Arrive at Boeing Field", "arrival", "eq", "KBFI"),
             _o("land", "Complete a logged landing", "landed", "eq", 1))),
    Mission("radio-proficiency", "training", 2, "Radio Discipline", "Practice correct ATC readbacks on a VFR flight to Olympia.",
            "Every correct readback is scored by LocalTC's ATC engine. Simulator recordings and the completed logbook line are both required.",
            "Easy", "KSEA", "KOLM", "", "piston-single", ("C172", "C152", "PA28", "DA40"), "VFR", 5500, 45, 150,
            (_o("arrival", "Arrive at Olympia", "arrival", "eq", "KOLM"),
             _o("radio", "Make at least five correct ATC readbacks", "readbacks_correct", "gte", 5),
             _o("land", "Complete the flight", "landed", "eq", 1))),
    Mission("training-stabilized", "training", 3, "Landing Accuracy", "Fly to Portland and record a controlled touchdown.",
            "This exercise uses the logbook's measured touchdown vertical speed. It is an objective proxy, not a full stabilized-approach assessment.",
            "Intermediate", "KOLM", "KPDX", "", "piston-single", ("C172", "C152", "PA28", "DA40"), "VFR", 6500, 55, 175,
            (_o("arrival", "Arrive at Portland", "arrival", "eq", "KPDX"),
             _o("touchdown", "Recorded touchdown rate no greater than 500 ft/min", "landing_rate", "lte", 500, "ft/min"),
             _o("land", "Complete a logged landing", "landed", "eq", 1))),
    Mission("training-ifr", "training", 4, "IFR Flight-Plan Discipline", "Complete an IFR plan from Boston to Hartford.",
            "Practice filing IFR and working with LocalTC's clearance and approach controllers. This mission validates the filed IFR plan and correct readbacks; it does not infer a specific instrument approach from unavailable telemetry.",
            "Advanced", "KBOS", "KBDL", "", "piston-single", ("C172", "PA28", "DA40", "SR22"), "IFR", 7000, 55, 225,
            (_o("arrival", "Arrive at Hartford", "arrival", "eq", "KBDL"),
             _o("rules", "Use an IFR flight plan", "rules", "eq", "IFR"),
             _o("radio", "Make at least four correct readbacks", "readbacks_correct", "gte", 4))),
    Mission("training-cross-country", "training", 5, "Cross-Country Check", "Fly the IFR cross-country from Baltimore to Pittsburgh.",
            "Combine a filed IFR route with a meaningful airborne sector and a verified arrival. No click-to-complete shortcut: LocalTC checks the flight record.",
            "Advanced", "KBWI", "KPIT", "", "piston-single", ("C172", "PA28", "DA40", "SR22"), "IFR", 9000, 100, 275,
            (_o("arrival", "Arrive at Pittsburgh", "arrival", "eq", "KPIT"),
             _o("rules", "Use an IFR flight plan", "rules", "eq", "IFR"),
             _o("distance", "Log at least 150 NM airborne", "distance_nm", "gte", 150, "NM"),
             _o("duration", "Log at least 60 airborne minutes", "air_min", "gte", 60, "min"))),

    Mission("explore-islands", "exploration", 1, "Island Hop", "Explore the Hawaiian island route from Honolulu to Kahului.",
            "A VFR island assignment rewards an actual arrival and a recorded distance. Only fly this route if your aircraft and simulator installation support it.",
            "Introductory", "PHNL", "PHOG", "", "turboprop", ("C208", "PC12", "BE20"), "VFR", 10000, 60, 100,
            (_o("arrival", "Arrive at Kahului", "arrival", "eq", "PHOG"),
             _o("distance", "Log at least 75 NM airborne", "distance_nm", "gte", 75, "NM"),
             _o("land", "Complete a logged landing", "landed", "eq", 1))),
    Mission("explore-rockies", "exploration", 2, "Northern Rockies", "Explore the mountain corridor from Jackson Hole to Bozeman.",
            "Terrain and weather vary by simulator conditions. The mission checks destination and altitude telemetry, not scenic quality or risk decisions.",
            "Intermediate", "KJAC", "KBZN", "", "turboprop", ("C208", "PC12", "BE20"), "VFR", 14000, 75, 150,
            (_o("arrival", "Arrive at Bozeman", "arrival", "eq", "KBZN"),
             _o("altitude", "Reach at least 12,000 ft MSL", "max_alt_ft", "gte", 12000, "ft"),
             _o("distance", "Log at least 125 NM airborne", "distance_nm", "gte", 125, "NM"))),
    Mission("explore-desert", "exploration", 3, "Grand Canyon Gateway", "Fly from Las Vegas to the Grand Canyon airport.",
            "A destination-discovery assignment over the Arizona plateau. The route and landing are validated from your plan and simulator-backed flight record.",
            "Intermediate", "KLAS", "KGCN", "", "piston-single", ("C172", "PA28", "DA40", "SR22"), "VFR", 10500, 75, 175,
            (_o("arrival", "Arrive at Grand Canyon National Park Airport", "arrival", "eq", "KGCN"),
             _o("distance", "Log at least 150 NM airborne", "distance_nm", "gte", 150, "NM"),
             _o("land", "Complete a logged landing", "landed", "eq", 1))),
    Mission("explore-coast", "exploration", 4, "California Coast", "Trace the coast from San Francisco to Monterey.",
            "A relaxed VFR coastal flight with a destination arrival and a real flight record. The objective is navigation and discovery, not an unmeasured sightseeing score.",
            "Intermediate", "KSFO", "KMRY", "", "piston-single", ("C172", "PA28", "DA40", "SR22"), "VFR", 6500, 60, 225,
            (_o("departure", "Verify departure from San Francisco", "departure", "eq", "KSFO"),
             _o("arrival", "Arrive at Monterey", "arrival", "eq", "KMRY"),
             _o("distance", "Log at least 65 NM airborne", "distance_nm", "gte", 65, "NM"),
             _o("touchdown", "Recorded touchdown rate no greater than 800 ft/min", "landing_rate", "lte", 800, "ft/min"))),
    Mission("explore-expedition", "exploration", 5, "Pacific Expedition", "Complete a long-haul expedition from San Francisco to Honolulu.",
            "A major distance challenge with a real widebody flight. Actual simulator time, aircraft identity, flown distance and final arrival are all validated.",
            "Expert", "KSFO", "PHNL", "", "widebody", ("B772", "B77W", "B788", "B789", "A330", "A359"), "IFR", 36000, 300, 300,
            (_o("arrival", "Arrive in Honolulu", "arrival", "eq", "PHNL"),
             _o("distance", "Log at least 2,000 NM airborne", "distance_nm", "gte", 2000, "NM"),
             _o("duration", "Log at least 240 airborne minutes", "air_min", "gte", 240, "min"),
             _o("aircraft", "Use a telemetry-identified widebody", "aircraft_category", "eq", "widebody"))),
)

CAREER_BY_ID = {career.id: career for career in CAREERS}
MISSION_BY_ID = {mission.id: mission for mission in MISSIONS}


class Career:
    """Persistent career selection, mission attempts, telemetry objectives and XP progression."""

    def __init__(self, path: Path | None = None, *, in_memory: bool = False) -> None:
        self._uri = in_memory
        self.path = (f"file:localtc-career-{uuid.uuid4().hex}?mode=memory&cache=shared" if in_memory
                     else path or data_dir() / "career.db")
        self._anchor = sqlite3.connect(self.path, uri=self._uri, check_same_thread=False) if in_memory else None
        if not in_memory:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS career_profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS mission_progress (
                    mission_id TEXT PRIMARY KEY, status TEXT NOT NULL, completed_at TEXT,
                    flight_id TEXT, progress_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS career_runs (
                    id TEXT PRIMARY KEY, career_id TEXT NOT NULL, mission_id TEXT NOT NULL,
                    status TEXT NOT NULL, created_at TEXT NOT NULL, started_at TEXT, completed_at TEXT,
                    plan_json TEXT NOT NULL, context_json TEXT NOT NULL DEFAULT '{}',
                    progress_json TEXT NOT NULL DEFAULT '{}', result_json TEXT NOT NULL DEFAULT '{}',
                    flight_id TEXT, dispatch_id TEXT
                );
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(career_runs)")}
            if "dispatch_id" not in columns:
                db.execute("ALTER TABLE career_runs ADD COLUMN dispatch_id TEXT")
            self._migrate_legacy(db)
            db.execute("INSERT OR IGNORE INTO career_profile(key, value) VALUES('career', 'airline')")
            stale = db.execute("SELECT id FROM career_runs WHERE status IN ('armed', 'active')").fetchall()
            for row in stale:
                db.execute("UPDATE career_runs SET status='interrupted', completed_at=? WHERE id=?",
                           (_now(), row["id"]))
            db.execute("UPDATE mission_progress SET status='available' WHERE status='active'")
        self._run_id: str | None = None
        self._run_status = ""
        self._mission: Mission | None = None
        self._telemetry: dict[str, Any] = {}
        self._previous_position: tuple[float, float, bool, float, float | None] | None = None
        self._known_airports: dict[str, Any] = {}
        self._last_publish = 0.0
        self._airborne_night_seconds = 0.0
        self._airborne_seconds = 0.0
        self._fuel_start: float | None = None
        self._fuel_end: float | None = None

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5, uri=self._uri)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _migrate_legacy(db: sqlite3.Connection) -> None:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='missions'").fetchone():
            return
        mapping = {"first-landing": "first-landing", "cross-country": "ga-cross-country",
                   "radio-proficiency": "radio-proficiency"}
        for old_id, mission_id in mapping.items():
            row = db.execute("SELECT status, completed_at, flight_id, progress FROM missions WHERE id=?",
                             (old_id,)).fetchone()
            if row is None:
                continue
            status = "completed" if row["status"] == "completed" else "available"
            db.execute("INSERT OR IGNORE INTO mission_progress(mission_id,status,completed_at,flight_id,progress_json) "
                       "VALUES(?,?,?,?,?)",
                       (mission_id, status, row["completed_at"] if status == "completed" else None,
                        row["flight_id"] if status == "completed" else None,
                        json.dumps({"legacy_progress": row["progress"]})))

    def selected_career(self) -> str:
        with closing(self._connect()) as db:
            row = db.execute("SELECT value FROM career_profile WHERE key='career'").fetchone()
        return row["value"] if row and row["value"] in CAREER_BY_ID else CAREERS[0].id

    def select_career(self, career_id: str) -> None:
        if career_id not in CAREER_BY_ID:
            raise ValueError("Unknown career path.")
        if self._run_status in ("armed", "active"):
            raise ValueError("Finish or abandon the active mission before changing career.")
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO career_profile(key,value) VALUES('career',?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (career_id,))
            db.execute("DELETE FROM career_profile WHERE key='mission'")

    def select_mission(self, mission_id: str) -> dict:
        mission = MISSION_BY_ID.get(mission_id)
        if mission is None:
            raise ValueError("Unknown mission.")
        if mission.career_id != self.selected_career():
            raise ValueError("Select this mission's career path first.")
        if self._run_status in ("armed", "active"):
            raise ValueError("Finish or abandon the active mission before selecting another.")
        with closing(self._connect()) as db:
            row = db.execute("SELECT status FROM mission_progress WHERE mission_id=?", (mission_id,)).fetchone()
        if row is not None and row["status"] == "completed":
            raise ValueError("This mission is already completed in your career.")
        availability = self._availability(mission)
        if not availability["unlocked"]:
            raise ValueError(availability["reason"])
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO career_profile(key,value) VALUES('mission',?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (mission_id,))
        return self.briefing(mission_id)

    def selected_mission(self) -> str | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT value FROM career_profile WHERE key='mission'").fetchone()
        return row["value"] if row else None

    def briefing(self, mission_id: str | None = None) -> dict:
        mission_id = mission_id or self.selected_mission()
        mission = MISSION_BY_ID.get(mission_id or "")
        if mission is None:
            return {}
        track = CAREER_BY_ID[mission.career_id]
        previous = self._previous_mission(mission)
        return {
            "career": asdict(track),
            "mission": self._mission_json(mission),
            "story": mission.story,
            "scenario": {
                "simulator": "Microsoft Flight Simulator (live session required)",
                "source": "live",
                "origin": mission.origin,
                "destination": mission.destination,
                "alternate": mission.alternate,
                "rules": mission.rules,
                "aircraft_category": mission.aircraft_category,
                "aircraft_types": list(mission.aircraft_types),
                "aircraft_identity_required": bool(mission.aircraft_category),
                "positioning": "Load or position the simulator aircraft at the stated departure airport. LocalTC prepares the plan but does not reposition the simulator.",
                "telemetry_note": "Actual aircraft type and airport context are verified from simulator events. Missing identity or airport telemetry leaves these objectives unverified.",
            },
            "flight_plan": {"callsign": f"LT{mission.sequence:02d}", "origin": mission.origin,
                            "destination": mission.destination, "alternate": mission.alternate,
                            "aircraft": mission.aircraft_types[0], "rules": mission.rules,
                            "cruise_ft": mission.cruise_ft, "route": ""},
            "unlocks_after": previous.title if previous else "",
        }

    def begin_mission(self, mission_id: str, plan: dict[str, Any], dispatch_id: str | None = None) -> str:
        mission = MISSION_BY_ID.get(mission_id)
        if mission is None or mission_id != self.selected_mission():
            raise ValueError("Select a mission briefing before starting.")
        if mission.career_id != self.selected_career():
            raise ValueError("Select this mission's career path first.")
        if self._run_status in ("armed", "active"):
            raise ValueError("Another career mission is already in progress.")
        with closing(self._connect()) as db:
            row = db.execute("SELECT status FROM mission_progress WHERE mission_id=?", (mission_id,)).fetchone()
        if row is not None and row["status"] == "completed":
            raise ValueError("This mission is already completed in your career.")
        availability = self._availability(mission)
        if not availability["unlocked"]:
            raise ValueError(availability["reason"])
        for key in ("origin", "destination", "rules"):
            if str(plan.get(key, "")).upper() != str(getattr(mission, key)).upper():
                raise ValueError("The flight plan does not match the selected mission briefing.")
        if str(plan.get("aircraft") or "").upper() not in mission.aircraft_types:
            raise ValueError("The flight plan aircraft is not in this mission's approved aircraft list.")
        plan_json = json.dumps(plan, separators=(",", ":"), sort_keys=True)
        run_id = str(uuid.uuid4())
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO career_runs(id,career_id,mission_id,status,created_at,plan_json,dispatch_id) "
                       "VALUES(?,?,?,'armed',?,?,?)",
                       (run_id, mission.career_id, mission.id, _now(), plan_json, dispatch_id))
            db.execute("INSERT INTO mission_progress(mission_id,status) VALUES(?,'active') "
                       "ON CONFLICT(mission_id) DO UPDATE SET status='active'",
                       (mission.id,))
        self._run_id, self._run_status, self._mission = run_id, "armed", mission
        self._reset_telemetry()
        return run_id

    def abort_start(self, reason: str) -> None:
        if self._run_status != "armed" or not self._run_id:
            return
        with closing(self._connect()) as db, db:
            db.execute("UPDATE career_runs SET status='failed', completed_at=?, result_json=? WHERE id=?",
                       (_now(), json.dumps({"reason": reason}), self._run_id))
            db.execute("UPDATE mission_progress SET status='available' WHERE mission_id=?",
                       (self._mission.id if self._mission else "",))
        self._run_id, self._run_status, self._mission = None, "", None

    def abandon_mission(self) -> str | None:
        dispatch_id = self._dispatch_id_for_run()
        if self._run_id and self._run_status in ("armed", "active"):
            with closing(self._connect()) as db, db:
                db.execute("UPDATE career_runs SET status='abandoned',completed_at=?,result_json=? WHERE id=?",
                           (_now(), json.dumps({"reason": "Mission abandoned by pilot."}), self._run_id))
                if self._mission:
                    db.execute("UPDATE mission_progress SET status='available' WHERE mission_id=?",
                               (self._mission.id,))
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM career_profile WHERE key='mission'")
        self._run_id, self._run_status, self._mission = None, "", None
        self._reset_telemetry()
        return dispatch_id

    def flight_started(self, context: dict[str, Any]) -> bool:
        with closing(self._connect()) as db, db:
            row = db.execute("SELECT * FROM career_runs WHERE status='armed' ORDER BY created_at DESC LIMIT 1").fetchone()
            if row is None:
                return False
            mission = MISSION_BY_ID.get(row["mission_id"])
            if mission is None:
                db.execute("UPDATE career_runs SET status='failed', completed_at=? WHERE id=?", (_now(), row["id"]))
                return False
            prepared_plan = json.loads(row["plan_json"])
            reasons = []
            if context.get("source_kind") != "live":
                reasons.append("A live simulator session is required; replay flights cannot qualify.")
            if not context.get("simulator"):
                reasons.append("The simulator identity is unavailable.")
            live_plan = context.get("flight_plan") or {}
            if any(str(prepared_plan.get(key, "")).upper() != str(live_plan.get(key, "")).upper()
                   for key in ("origin", "destination", "alternate", "aircraft", "rules")):
                reasons.append("The flight plan no longer matches the selected mission briefing.")
            if context.get("simulator") and "microsoft flight simulator" not in context["simulator"].casefold() \
                    and "msfs" not in context["simulator"].casefold():
                reasons.append("The simulator identity does not match this mission's supported simulator.")
            status = "active" if not reasons else "failed"
            db.execute("UPDATE career_runs SET status=?, started_at=?, context_json=?, result_json=?, flight_id=? "
                       "WHERE id=?",
                       (status, _now(), json.dumps(context, separators=(",", ":")),
                        json.dumps({"context_errors": reasons}), None, row["id"]))
            if reasons:
                db.execute("UPDATE mission_progress SET status='available' WHERE mission_id=?", (mission.id,))
        self._run_id, self._run_status, self._mission = row["id"], status, mission
        known_airports = self._known_airports
        self._reset_telemetry()
        self._known_airports = known_airports
        self._telemetry.update(context)
        return status == "active"

    def active_dispatch_id(self) -> str | None:
        return self._dispatch_id_for_run() if self._run_status in ("armed", "active") else None

    def set_airports(self, airports: dict[str, Any]) -> None:
        self._known_airports.update(airports)

    def observe(self, event: object, airports: dict[str, Any] | None = None) -> bool:
        from localtc.sim_api import AircraftIdentity, FlightArrived, OwnshipState, ReadbackEvaluated

        if self._run_status != "active":
            return False
        if airports:
            self._known_airports.update(airports)
        changed = False
        if isinstance(event, AircraftIdentity):
            self._telemetry["aircraft_type"] = event.atc_type.strip().upper()
            self._telemetry["aircraft_title"] = event.title
            self._telemetry["aircraft_model"] = event.atc_model
            self._telemetry["aircraft_category"] = aircraft_category(event.atc_type)
            changed = True
        elif isinstance(event, OwnshipState):
            previous = self._previous_position
            if event.on_ground and not self._telemetry.get("departure"):
                nearest = self._nearest_airport(event.lat, event.lon)
                if nearest:
                    self._telemetry["departure"] = nearest
                    changed = True
            if previous is not None:
                elapsed = min(60.0, max(0.0, event.t - previous[3]))
                if not event.on_ground and not previous[2]:
                    self._airborne_seconds += elapsed
                    if previous[4] is not None and _is_night(previous[4], previous[1]):
                        self._airborne_night_seconds += elapsed
                if not event.on_ground and not previous[2]:
                    distance = haversine_nm(previous[0], previous[1], event.lat, event.lon)
                    if distance < 5:
                        self._telemetry["distance_nm"] = float(self._telemetry.get("distance_nm", 0)) + distance
            self._previous_position = (event.lat, event.lon, event.on_ground, event.t, event.zulu_s)
            if event.fuel_lb is not None:
                if self._fuel_start is None:
                    self._fuel_start = event.fuel_lb
                self._fuel_end = event.fuel_lb
                changed = True
            self._telemetry["max_alt_ft"] = max(float(self._telemetry.get("max_alt_ft", 0)), event.alt_msl_ft)
            self._telemetry["night_air_min"] = self._airborne_night_seconds / 60
            self._telemetry["fuel_burn_lb"] = (max(0.0, self._fuel_start - self._fuel_end)
                                                    if self._fuel_start is not None and self._fuel_end is not None else None)
            now = time.monotonic()
            if now - self._last_publish > 5:
                self._last_publish = now
                changed = True
        elif isinstance(event, ReadbackEvaluated):
            self._telemetry["readbacks_correct"] = int(self._telemetry.get("readbacks_correct", 0)) + \
                (1 if event.status == "correct" else 0)
            changed = True
        elif isinstance(event, FlightArrived):
            self._telemetry["arrival"] = event.airport.upper()
            self._telemetry["arrival_gate"] = event.gate
            changed = True
        return changed

    def _nearest_airport(self, lat: float, lon: float) -> str:
        nearest = min(
            ((icao, haversine_nm(lat, lon, airport.lat, airport.lon)) for icao, airport in self._known_airports.items()),
            key=lambda row: row[1], default=("", float("inf")))
        return nearest[0].upper() if nearest[1] <= 8 else ""

    def flight_ended(self, record: Any, plan: dict[str, Any] | None = None) -> dict | None:
        if self._run_status != "active" or self._mission is None or not self._run_id:
            if self._run_status == "armed":
                self.abort_start("The simulator ended before mission start.")
            return None
        mission = self._mission
        arrival = str(self._telemetry.get("arrival") or "").upper()
        values = {
            "departure": self._telemetry.get("departure"),
            "arrival": arrival if record is not None and record.landed and arrival == str(record.destination).upper() else "",
            "landed": int(bool(record is not None and record.landed and arrival)),
            "distance_nm": float(getattr(record, "distance_nm", 0) or 0),
            "air_min": float(getattr(record, "air_min", 0) or 0),
            "readbacks_correct": int(getattr(record, "readbacks_correct", 0) or 0),
            "landing_rate": abs(int(record.landing_vs_fpm)) if record is not None and record.landing_vs_fpm is not None else None,
            "max_alt_ft": max(float(getattr(record, "max_alt_ft", 0) or 0),
                              float(self._telemetry.get("max_alt_ft", 0) or 0)),
            "aircraft_category": self._telemetry.get("aircraft_category"),
            "rules": str((plan or self._telemetry.get("flight_plan") or {}).get("rules") or "").upper(),
            "alternate": str((plan or self._telemetry.get("flight_plan") or {}).get("alternate") or "").upper(),
            "night_air_min": self._airborne_night_seconds / 60,
            "fuel_burn_lb": self._telemetry.get("fuel_burn_lb"),
            "dispatch": int(bool(self._dispatch_id_for_run())),
            "arrival_gate": self._telemetry.get("arrival_gate", ""),
        }
        errors = self._context_errors(mission, values, record)
        if record is not None:
            if self._telemetry.get("logbook_baseline_known") is not True:
                errors.append("The current flight could not be distinguished from previous logbook records.")
            elif record.id == self._telemetry.get("previous_flight_id"):
                errors.append("The logbook record belongs to a previous flight, not this mission.")
            expected_recording = self._telemetry.get("recording")
            actual_recording = getattr(record, "recording", "")
            if expected_recording and actual_recording and \
                    os.path.normcase(os.path.normpath(expected_recording)) != \
                    os.path.normcase(os.path.normpath(actual_recording)):
                errors.append("The logbook record is linked to a different simulator recording.")
        objective_results = []
        for objective in mission.objectives:
            actual = values.get(objective.metric)
            met = self._compare(actual, objective.operator, objective.target)
            complete = met and not errors
            objective_results.append({**asdict(objective), "actual": actual, "complete": complete,
                                      "status": "verified" if complete else "not verified"})
        success = record is not None and not errors and all(row["complete"] for row in objective_results)
        status = "completed" if success else "failed" if errors else "incomplete"
        result = {"status": status, "context_errors": errors, "objectives": objective_results,
                  "actual": values, "flight_id": getattr(record, "id", None),
                  "dispatch_id": self._dispatch_id_for_run(), "mission_id": mission.id}
        with closing(self._connect()) as db, db:
            db.execute("UPDATE career_runs SET status=?,completed_at=?,progress_json=?,result_json=?,flight_id=? WHERE id=?",
                       (status, _now(), json.dumps({o["id"]: o["complete"] for o in objective_results}),
                        json.dumps(result), getattr(record, "id", None), self._run_id))
            db.execute("INSERT INTO mission_progress(mission_id,status,completed_at,flight_id,progress_json) "
                       "VALUES(?,?,?,?,?) ON CONFLICT(mission_id) DO UPDATE SET status=excluded.status,"
                       "completed_at=excluded.completed_at,flight_id=excluded.flight_id,progress_json=excluded.progress_json",
                       (mission.id, status, _now() if success else None,
                        getattr(record, "id", None), json.dumps(result)))
        self._run_status = status
        return result

    def _dispatch_id_for_run(self) -> str | None:
        if not self._run_id:
            return None
        with closing(self._connect()) as db:
            row = db.execute("SELECT dispatch_id FROM career_runs WHERE id=?", (self._run_id,)).fetchone()
        return row["dispatch_id"] if row else None

    def _context_errors(self, mission: Mission, values: dict[str, Any], record: Any) -> list[str]:
        errors = []
        if self._telemetry.get("source_kind") != "live":
            errors.append("Mission was not flown in a live simulator session.")
        if not self._telemetry.get("simulator"):
            errors.append("The simulator identity was unavailable.")
        actual_aircraft = str(self._telemetry.get("aircraft_type") or "").upper()
        if not actual_aircraft:
            errors.append("Simulator aircraft identity telemetry was unavailable.")
        elif mission.aircraft_category and values["aircraft_category"] != mission.aircraft_category:
            errors.append(f"Mission requires {mission.aircraft_category}; simulator identified {actual_aircraft}.")
        elif not any(actual_aircraft.replace("-", "").startswith(code.replace("-", "").upper())
                     for code in mission.aircraft_types):
            errors.append(f"Simulator identified {actual_aircraft}, which is not an aircraft listed for this mission.")
        if values["departure"] != mission.origin:
            errors.append(f"Departure airport could not be verified as {mission.origin}.")
        if record is None:
            errors.append("No completed LocalTC logbook record is available.")
        return errors

    @staticmethod
    def _compare(actual: Any, operator: str, target: Any) -> bool:
        if actual is None:
            return False
        if operator == "eq":
            return actual == target
        if operator == "gte":
            return actual >= target
        if operator == "lte":
            return actual <= target
        return False

    def _reset_telemetry(self) -> None:
        self._telemetry = {}
        self._previous_position = None
        self._known_airports = {}
        self._airborne_night_seconds = 0.0
        self._airborne_seconds = 0.0
        self._fuel_start = self._fuel_end = None
        self._last_publish = 0.0

    def _previous_mission(self, mission: Mission) -> Mission | None:
        track = [m for m in MISSIONS if m.career_id == mission.career_id]
        return next((m for m in track if m.sequence == mission.sequence - 1), None)

    def _availability(self, mission: Mission) -> dict:
        with closing(self._connect()) as db:
            completed = {row["mission_id"] for row in db.execute(
                "SELECT mission_id FROM mission_progress WHERE status='completed'")}
        previous = self._previous_mission(mission)
        if previous is not None and previous.id not in completed:
            return {"unlocked": False, "reason": f"Complete {previous.title} to unlock this mission."}
        return {"unlocked": True, "reason": ""}

    @staticmethod
    def _mission_json(mission: Mission) -> dict:
        return {**asdict(mission), "aircraft_types": list(mission.aircraft_types),
                "objectives": [asdict(objective) for objective in mission.objectives]}

    def state(self, flights: list[Any] | None = None, context: dict[str, Any] | None = None) -> dict:
        flights = flights or []
        selected = self.selected_career()
        with closing(self._connect()) as db:
            progress = {row["mission_id"]: dict(row) for row in db.execute("SELECT * FROM mission_progress")}
            runs = [dict(row) for row in db.execute(
                "SELECT * FROM career_runs ORDER BY created_at DESC LIMIT 30")]
            xp = sum(m.reward_xp for m in MISSIONS if progress.get(m.id, {}).get("status") == "completed")
        selected_mission = self.selected_mission()
        active = next((row for row in runs if row["status"] in ("armed", "active")), None)
        active_briefing = self.briefing(active["mission_id"]) if active else self.briefing(selected_mission)
        mission_states = []
        live_values = self._live_values(context or {}, active["dispatch_id"] if active else None)
        for mission in MISSIONS:
            row = progress.get(mission.id, {})
            availability = self._availability(mission)
            status = row.get("status", "available")
            if status == "active" and not active:
                status = "available"
            active_here = bool(active and active["mission_id"] == mission.id)
            objective_progress = json.loads(row.get("progress_json") or "{}")
            if active_here:
                objective_progress = {
                    objective.id: {"actual": live_values.get(objective.metric),
                                   "complete": self._compare(live_values.get(objective.metric),
                                                             objective.operator, objective.target)}
                    for objective in mission.objectives
                }
            mission_states.append({**self._mission_json(mission), "status": status,
                                   "unlocked": availability["unlocked"], "lock_reason": availability["reason"],
                                   "progress": objective_progress,
                                   "selected": mission.id == selected_mission,
                                   "active": active_here})
        track = CAREER_BY_ID[selected]
        career_missions = [mission for mission in mission_states if mission["career_id"] == selected]
        completed_count = sum(mission["status"] == "completed" for mission in career_missions)
        rank_index = min(len(track.ranks) - 1, completed_count)
        history = [{"run_id": row["id"], "career_id": row["career_id"], "mission_id": row["mission_id"],
                    "status": row["status"], "created_at": row["created_at"],
                    "completed_at": row["completed_at"], "flight_id": row["flight_id"],
                    "result": json.loads(row["result_json"] or "{}")} for row in runs]
        return {
            "careers": [asdict(career) for career in CAREERS],
            "selected_career": selected,
            "selected_mission": selected_mission,
            "active_mission": active["mission_id"] if active else None,
            "rank": track.ranks[rank_index], "career_rank_index": rank_index + 1,
            "xp": xp, "completed_missions": completed_count,
            "stats": {"flights": len(flights),
                      "hours": round(sum((getattr(f, "air_min", None) or 0) for f in flights) / 60, 1),
                      "distance_nm": round(sum(getattr(f, "distance_nm", 0) for f in flights))},
            "missions": mission_states,
            "briefing": active_briefing,
            "live_context": {key: value for key, value in {**(context or {}), **self._telemetry}.items()
                             if key not in {"logbook_baseline_known", "previous_flight_id", "recording"}},
            "active_status": self._run_status or None,
            "history": history,
        }

    def _live_values(self, context: dict[str, Any], dispatch_id: str | None = None) -> dict[str, Any]:
        plan = context.get("flight_plan") or self._telemetry.get("flight_plan") or {}
        return {
            "departure": self._telemetry.get("departure"),
            "arrival": self._telemetry.get("arrival"),
            "landed": int(bool(self._telemetry.get("arrival"))),
            "distance_nm": float(self._telemetry.get("distance_nm", 0)),
            "air_min": self._airborne_seconds / 60,
            "readbacks_correct": int(self._telemetry.get("readbacks_correct", 0)),
            "landing_rate": None,
            "max_alt_ft": float(self._telemetry.get("max_alt_ft", 0)),
            "aircraft_category": self._telemetry.get("aircraft_category"),
            "rules": str(plan.get("rules") or "").upper(),
            "alternate": str(plan.get("alternate") or "").upper(),
            "night_air_min": self._airborne_night_seconds / 60,
            "fuel_burn_lb": self._telemetry.get("fuel_burn_lb"),
            "dispatch": int(bool(dispatch_id)),
            "arrival_gate": self._telemetry.get("arrival_gate", ""),
        }


def aircraft_category(atc_type: str) -> str:
    """Classify only common ICAO type codes emitted in AircraftIdentity; unknown stays unknown."""
    code = atc_type.strip().upper().replace("-", "")
    prefixes = {
        "piston-single": ("C1", "C152", "C172", "C182", "PA28", "PA38", "DA20", "DA40", "SR20", "SR22", "BE33"),
        "turboprop": ("C208", "PC12", "BE20", "BE9L", "DH8", "AT72", "AT76", "TBM"),
        "regional-jet": ("CRJ", "E170", "E175", "E190", "E195"),
        "narrowbody": ("A318", "A319", "A320", "A20N", "A21N", "A321", "B737", "B738", "B739", "B38M"),
        "widebody": ("A330", "A340", "A350", "A359", "B744", "B748", "B767", "B772", "B777", "B77W",
                     "B787", "B788", "B789"),
    }
    return next((category for category, starts in prefixes.items() if code.startswith(starts)), "")


def _is_night(zulu_s: float, lon: float) -> bool:
    local_hour = (zulu_s / 3600 + lon / 15) % 24
    return local_hour >= 19 or local_hour < 6
