from types import SimpleNamespace

import pytest

from localtc.ops.airline import AirlineOperations
from localtc.ops.careers import CAREERS, MISSIONS, Career
from localtc.sim_api import AircraftIdentity, Airport, FlightArrived, OwnshipState, ReadbackEvaluated


def _plan(career, mission_id):
    career.select_mission(mission_id)
    return career.briefing(mission_id)["flight_plan"]


def _ownship(t, lat, lon, *, on_ground, zulu_s=12 * 3600):
    return OwnshipState(
        t=t, lat=lat, lon=lon, alt_msl_ft=100, alt_indicated_ft=100, alt_agl_ft=100,
        altimeter_inhg=29.92, hdg_mag=0, hdg_true=0, ias_kt=0, gs_kt=0, vs_fpm=0,
        on_ground=on_ground, squawk="1200", xpdr_mode="on", com1_mhz=118.0, com2_mhz=121.0,
        zulu_s=zulu_s,
    )


def _record(*, destination="KPDX", landed=True, readbacks=1, distance=140, air_min=45):
    return SimpleNamespace(
        id="flight-1", landed=landed, origin="KSEA", destination=destination,
        distance_nm=distance, air_min=air_min,
        readbacks_correct=readbacks, landing_vs_fpm=-450, max_alt_ft=18000,
    )


def _start_first_mission(career, *, source_kind="live", simulator="MSFS 2024", previous_flight_id=None):
    plan = _plan(career, "first-landing")
    career.begin_mission("first-landing", plan, dispatch_id="dispatch-1")
    career.set_airports({
        "KSEA": Airport(icao="KSEA", lat=47.45, lon=-122.31, elev_ft=0),
        "KPDX": Airport(icao="KPDX", lat=45.59, lon=-122.60, elev_ft=0),
    })
    accepted = career.flight_started({
        "simulator": simulator, "sim_version": "2024", "source_kind": source_kind, "flight_plan": plan,
        "logbook_baseline_known": True, "previous_flight_id": previous_flight_id,
    })
    return plan, accepted


def test_dispatch_tracks_acceptance_flight_and_company_message(tmp_path):
    ops = AirlineOperations(tmp_path / "ops.db")
    plan = {"callsign": "LT123", "origin": "KSEA", "destination": "KSFO", "aircraft": "B738",
            "route": "SEA J70 OLM"}

    dispatch_id = ops.create_dispatch(plan)
    ops.accept_dispatch(dispatch_id)
    ops.send_message("Delay notice", "Holding for weather.", dispatch_id)
    ops.flight_started(plan)
    ops.observe(ReadbackEvaluated(t=20, instruction_id="clearance.ifr", status="correct"))
    ops.observe(FlightArrived(t=30, airport="KSFO", gate="Gate 1"))
    ops.flight_ended(_record(destination="KSFO"))
    ops.record_mission_result({
        "dispatch_id": dispatch_id, "status": "completed",
        "objectives": [{"complete": True}, {"complete": True}],
    })

    state = ops.state(plan)
    assert state["dispatches"][0]["status"] == "completed"
    assert state["messages"][0]["dispatch_id"] == dispatch_id
    assert any(line["kind"] == "READBACK" for line in state["acars"])
    assert any(line["kind"] == "MISSION" and "2/2" in line["message"] for line in state["acars"])
    assert state["external_delivery"] is False


def test_mission_dispatch_waits_for_career_validation(tmp_path):
    ops = AirlineOperations(tmp_path / "ops.db")
    plan = {"callsign": "LT123", "origin": "KSEA", "destination": "KSFO", "aircraft": "B738"}
    dispatch_id = ops.create_dispatch(plan, mission_id="first-landing", mission_title="First Dispatch")
    ops.accept_dispatch(dispatch_id)
    ops.flight_started(plan, dispatch_id)
    ops.observe(FlightArrived(t=30, airport="KSFO", gate="Gate 1"))
    ops.flight_ended(_record(destination="KSFO"))
    assert ops.state()["dispatches"][0]["status"] == "awaiting_validation"

    ops.record_mission_result({"dispatch_id": dispatch_id, "status": "incomplete", "objectives": []})
    assert ops.state()["dispatches"][0]["status"] == "closed"


def test_abandoning_mission_closes_active_dispatch(tmp_path):
    ops = AirlineOperations(tmp_path / "ops.db")
    plan = {"callsign": "LT123", "origin": "KSEA", "destination": "KSFO", "aircraft": "B738"}
    dispatch_id = ops.create_dispatch(plan, mission_id="first-landing", mission_title="First Dispatch")
    ops.accept_dispatch(dispatch_id)
    ops.flight_started(plan, dispatch_id)

    ops.cancel_dispatch(dispatch_id, "Career mission abandoned")

    assert ops.state()["dispatches"][0]["status"] == "closed"
    assert any(line["kind"] == "CANCELLED" and line["dispatch_id"] == dispatch_id
               for line in ops.state()["acars"])


def test_interrupted_mission_dispatch_is_closed_on_restart(tmp_path):
    path = tmp_path / "ops.db"
    ops = AirlineOperations(path)
    plan = {"callsign": "LT123", "origin": "KSEA", "destination": "KSFO", "aircraft": "B738"}
    dispatch_id = ops.create_dispatch(plan, mission_id="first-landing", mission_title="First Dispatch")
    ops.accept_dispatch(dispatch_id)
    ops.flight_started(plan, dispatch_id)
    ops.flight_ended(_record(destination="KSFO"))
    assert ops.state()["dispatches"][0]["status"] == "awaiting_validation"

    restarted = AirlineOperations(path)

    assert restarted.state()["dispatches"][0]["status"] == "closed"
    assert any(line["kind"] == "CANCELLED" and "interrupted" in line["message"]
               for line in restarted.state()["acars"])


def test_catalog_has_five_careers_and_twenty_five_missions():
    assert len(CAREERS) == 5
    assert len(MISSIONS) == 25
    assert all(sum(mission.career_id == career.id for mission in MISSIONS) == 5 for career in CAREERS)


def test_career_selection_unlocks_ordered_missions_and_briefing(tmp_path):
    career = Career(tmp_path / "career.db")
    career.select_career("cargo")

    missions = [mission for mission in career.state()["missions"] if mission["career_id"] == "cargo"]
    assert sum(mission["unlocked"] for mission in missions) == 1
    with pytest.raises(ValueError, match="Complete First Freight Run"):
        career.select_mission("cargo-regional")

    briefing = career.select_mission("cargo-first")
    assert briefing["career"]["id"] == "cargo"
    assert briefing["scenario"]["origin"] == "KSEA"
    assert briefing["scenario"]["destination"] == "KGEG"
    assert briefing["flight_plan"]["aircraft"] in briefing["scenario"]["aircraft_types"]
    assert "does not reposition" in briefing["scenario"]["positioning"]


def test_mission_start_rejects_plan_that_does_not_match_briefing(tmp_path):
    career = Career(tmp_path / "career.db")
    plan = _plan(career, "first-landing")
    plan["destination"] = "KSFO"

    with pytest.raises(ValueError, match="does not match"):
        career.begin_mission("first-landing", plan)
    assert career.state()["active_mission"] is None


def test_mission_start_rejects_changed_plan_at_simulator_start(tmp_path):
    career = Career(tmp_path / "career.db")
    plan = _plan(career, "first-landing")
    career.begin_mission("first-landing", plan)
    plan["destination"] = "KSFO"
    accepted = career.flight_started({
        "simulator": "MSFS 2024", "source_kind": "live", "flight_plan": plan,
        "logbook_baseline_known": True, "previous_flight_id": None,
    })

    assert accepted is False
    assert career.state()["active_mission"] is None
    assert career.state()["history"][0]["status"] == "failed"


def test_first_mission_uses_live_context_and_logbook_evidence(tmp_path):
    career = Career(tmp_path / "career.db")
    _start_first_mission(career)

    career.observe(_ownship(1, 47.45, -122.31, on_ground=True))
    career.observe(AircraftIdentity(t=2, atc_type="B738", title="Boeing 737-800"))
    career.observe(ReadbackEvaluated(t=20, instruction_id="clearance.ifr", status="correct"))
    career.observe(FlightArrived(t=30, airport="KPDX", gate="Gate 1"))
    result = career.flight_ended(_record())

    assert result["status"] == "completed"
    assert all(objective["complete"] for objective in result["objectives"])
    state = career.state()
    assert state["xp"] == 100
    assert state["rank"] == "Regional First Officer"
    assert state["active_mission"] is None
    assert next(m for m in state["missions"] if m["id"] == "airline-regional")["unlocked"]


def test_live_objectives_report_observed_telemetry(tmp_path):
    career = Career(tmp_path / "career.db")
    _start_first_mission(career)
    career.observe(_ownship(1, 47.45, -122.31, on_ground=True))
    career.observe(AircraftIdentity(t=2, atc_type="B738", title="Boeing 737-800"))
    career.observe(ReadbackEvaluated(t=20, instruction_id="clearance.ifr", status="correct"))
    career.observe(FlightArrived(t=30, airport="KPDX", gate="Gate 1"))

    state = career.state(context={"flight_plan": career.briefing()["flight_plan"]})
    mission = next(mission for mission in state["missions"] if mission["id"] == "first-landing")
    assert mission["active"]
    assert mission["progress"]["depart"]["actual"] == "KSEA"
    assert mission["progress"]["radio"]["actual"] == 1
    assert mission["progress"]["arrive"]["complete"]


def test_replay_or_missing_logbook_evidence_does_not_award_progress(tmp_path):
    career = Career(tmp_path / "career.db")
    _, accepted = _start_first_mission(career, source_kind="replay")
    assert not accepted
    assert career.flight_ended(_record()) is None
    assert career.state()["xp"] == 0


def test_old_logbook_record_cannot_complete_current_mission(tmp_path):
    career = Career(tmp_path / "career.db")
    plan, _ = _start_first_mission(career, previous_flight_id="flight-1")
    career.observe(_ownship(1, 47.45, -122.31, on_ground=True))
    career.observe(AircraftIdentity(t=2, atc_type="B738"))
    career.observe(ReadbackEvaluated(t=20, instruction_id="clearance.ifr", status="correct"))
    career.observe(FlightArrived(t=30, airport="KPDX", gate="Gate 1"))

    result = career.flight_ended(_record(), plan)
    assert result["status"] == "failed"
    assert any("previous flight" in error for error in result["context_errors"])
    assert not any(objective["complete"] for objective in result["objectives"])
    assert career.state()["xp"] == 0
    assert career.state()["history"][0]["status"] == "failed"

    career = Career(tmp_path / "career-live.db")
    _start_first_mission(career)
    career.observe(_ownship(1, 47.45, -122.31, on_ground=True))
    career.observe(AircraftIdentity(t=2, atc_type="B738"))
    career.observe(FlightArrived(t=30, airport="KPDX", gate="Gate 1"))
    result = career.flight_ended(None)
    assert result["status"] == "failed"
    assert career.state()["xp"] == 0


def test_incorrect_aircraft_and_departure_context_fail_validation(tmp_path):
    career = Career(tmp_path / "career.db")
    _start_first_mission(career)
    career.observe(_ownship(1, 45.59, -122.60, on_ground=True))
    career.observe(AircraftIdentity(t=2, atc_type="C172"))
    career.observe(FlightArrived(t=30, airport="KPDX", gate="Gate 1"))
    result = career.flight_ended(_record())

    assert result["status"] == "failed"
    assert any("requires narrowbody" in error for error in result["context_errors"])
    assert any("Departure airport" in error for error in result["context_errors"])
    assert career.state()["xp"] == 0


def test_completion_and_history_persist_across_service_restart(tmp_path):
    path = tmp_path / "career.db"
    career = Career(path)
    _start_first_mission(career)
    career.observe(_ownship(1, 47.45, -122.31, on_ground=True))
    career.observe(AircraftIdentity(t=2, atc_type="B738"))
    career.observe(ReadbackEvaluated(t=20, instruction_id="clearance.ifr", status="correct"))
    career.observe(FlightArrived(t=30, airport="KPDX", gate="Gate 1"))
    career.flight_ended(_record())

    restarted = Career(path)
    state = restarted.state()
    first = next(mission for mission in state["missions"] if mission["id"] == "first-landing")
    assert state["xp"] == 100
    assert state["completed_missions"] == 1
    assert first["status"] == "completed"
    assert state["history"][0]["status"] == "completed"
    with pytest.raises(ValueError, match="already completed"):
        restarted.select_mission("first-landing")


def test_abandonment_releases_active_mission_and_cancels_linked_dispatch(tmp_path):
    career = Career(tmp_path / "career.db")
    _start_first_mission(career)
    dispatch_id = career.abandon_mission()

    assert dispatch_id == "dispatch-1"
    assert career.state()["active_mission"] is None
    assert career.state()["history"][0]["status"] == "abandoned"


def test_ephemeral_storage_keeps_service_state_without_disk_files():
    ops = AirlineOperations(in_memory=True)
    ops.set_profile("Local VA", "Pilot One")
    assert ops.state()["profile"] == {"company": "Local VA", "pilot": "Pilot One"}

    career = Career(in_memory=True)
    career.select_career("exploration")
    assert career.state()["selected_career"] == "exploration"


def test_career_api_routes_are_registered():
    from localtc.ui.efb_api import EfbRoutes

    routes = EfbRoutes.__new__(EfbRoutes).routes()
    assert ("GET", "career") in routes
    assert ("POST", "career/select") in routes
    assert ("POST", "career/mission/select") in routes
    assert ("POST", "career/mission/start") in routes
    assert ("POST", "career/abandon") in routes


def test_mission_select_api_returns_updated_career_state():
    import asyncio

    from localtc.ui.efb_api import EfbRoutes

    routes = EfbRoutes.__new__(EfbRoutes)
    routes.career = Career(in_memory=True)
    routes.airline = AirlineOperations(in_memory=True)
    routes.c = SimpleNamespace(publish=lambda *_args: None, plan=None)
    routes._career_flights = []
    routes._runtime = {}

    result = asyncio.run(routes.api_career_mission_select({"id": "first-landing"}))

    assert result["briefing"]["mission"]["id"] == "first-landing"
    assert result["career"]["selected_mission"] == "first-landing"


def test_mission_start_api_prepares_flight_plan_and_linked_dispatch():
    import asyncio

    from localtc.ui.efb_api import EfbRoutes

    async def prepare_plan(args):
        controller.plan = SimpleNamespace(**args["plan"])
        return {"ok": True}

    controller = SimpleNamespace(
        publish=lambda *_args: None, plan=None, live=None, _task=None, api_plan=prepare_plan,
    )
    routes = EfbRoutes.__new__(EfbRoutes)
    routes.career = Career(in_memory=True)
    routes.career.select_mission("first-landing")
    routes.airline = AirlineOperations(in_memory=True)
    routes.c = controller
    routes._career_flights = []
    routes._runtime = {}

    result = asyncio.run(routes.api_career_mission_start({}))

    dispatch = routes.airline.state()["dispatches"][0]
    assert result["ok"] is True
    assert result["mission"] == "first-landing"
    assert result["dispatch_id"] == dispatch["id"]
    assert dispatch["status"] == "accepted"
    assert dispatch["mission_id"] == result["mission"]
    assert controller.plan.origin == result["briefing"]["flight_plan"]["origin"]
    assert routes.career.state()["active_mission"] == result["mission"]
