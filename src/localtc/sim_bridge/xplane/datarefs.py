"""The datarefs LocalTC reads from X-Plane 12, and the events made of them: the same ``OwnshipState``,
``AircraftSystems``, ``AircraftIdentity`` and ``TrafficSnapshot`` the MSFS bridge sends.

Every name here was checked against X-Plane 12.4's own list (``Resources/plugins/DataRefs.txt``) and the running sim.
"""

from typing import Any

from localtc.sim_api.events import AircraftIdentity, AircraftSystems, OwnshipState, TrafficTarget

FT_PER_M, KT_PER_MS, LB_PER_KG, INHG_PER_PA = 3.28084, 1.943844, 2.204623, 1 / 3386.389
TCAS_TARGETS = 64

# key -> dataref
OWNSHIP = {
    "lat": "sim/flightmodel/position/latitude",
    "lon": "sim/flightmodel/position/longitude",
    "elevation_m": "sim/flightmodel/position/elevation",
    "agl_m": "sim/flightmodel/position/y_agl",
    "alt_indicated_ft": "sim/cockpit2/gauges/indicators/altitude_ft_pilot",
    "baro_set_inhg": "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot",
    "qnh_pa": "sim/weather/aircraft/qnh_pas",
    "hdg_mag": "sim/flightmodel/position/mag_psi",
    "hdg_true": "sim/flightmodel/position/true_psi",
    "ias_kt": "sim/flightmodel/position/indicated_airspeed",
    "gs_ms": "sim/flightmodel/position/groundspeed",
    "vs_fpm": "sim/flightmodel/position/vh_ind_fpm",
    "on_ground": "sim/flightmodel/failures/onground_any",
    "squawk": "sim/cockpit2/radios/actuators/transponder_code",
    "xpdr_mode": "sim/cockpit2/radios/actuators/transponder_mode",
    "xpdr_ident": "sim/cockpit2/radios/indicators/transponder_id",
    "com1_khz": "sim/cockpit2/radios/actuators/com1_frequency_hz_833",
    "com2_khz": "sim/cockpit2/radios/actuators/com2_frequency_hz_833",
    "com1_stby_khz": "sim/cockpit2/radios/actuators/com1_standby_frequency_hz_833",
    "com2_stby_khz": "sim/cockpit2/radios/actuators/com2_standby_frequency_hz_833",
    "com_tx": "sim/cockpit2/radios/actuators/audio_com_selection",  # 6 COM1, 7 COM2
    "com2_rx": "sim/cockpit2/radios/actuators/audio_selection_com2",
    "gear_handle": "sim/cockpit2/controls/gear_handle_down",
    "gear_ratio": "sim/flightmodel2/gear/deploy_ratio",
    "flap_handle": "sim/cockpit2/controls/flap_handle_request_ratio",
    "flap_deploy": "sim/cockpit2/controls/flap_system_deploy_ratio",
    "flap_detents": "sim/aircraft/controls/acf_flap_detents",
    "parking_brake": "sim/cockpit2/controls/parking_brake_ratio",
    "engines": "sim/flightmodel/engine/ENGN_running",
    "engine_count": "sim/aircraft/engine/acf_num_engines",
    "engine_type": "sim/aircraft/prop/acf_en_type",
    "wind_dir": "sim/weather/aircraft/wind_now_direction_degt",
    "wind_ms": "sim/weather/aircraft/wind_now_speed_msc",
    "magvar": "sim/flightmodel/position/magnetic_variation",
    "oat_c": "sim/weather/aircraft/temperature_ambient_deg_c",
    "vis_sm": "sim/weather/aircraft/visibility_reported_sm",
    "rain": "sim/weather/aircraft/precipitation_on_aircraft_ratio",
    "zulu_s": "sim/time/zulu_time_sec",
    "local_s": "sim/time/local_time_sec",
    "paused": "sim/time/paused",
    "replay": "sim/time/is_in_replay",
    "fuel_kg": "sim/flightmodel/weight/m_fuel_total",
    "fuel_flow_kgs": "sim/cockpit2/engine/indicators/fuel_flow_kg_sec",
    "weight_kg": "sim/flightmodel/weight/m_total",
    "frame_period": "sim/operation/misc/frame_rate_period",
}
SYSTEMS = {
    "speedbrake": "sim/cockpit2/controls/speedbrake_ratio",  # -0.5 armed
    "light_landing": "sim/cockpit2/switches/landing_lights_on",
    "light_taxi": "sim/cockpit2/switches/taxi_light_on",
    "light_strobe": "sim/cockpit2/switches/strobe_lights_on",
    "light_beacon": "sim/cockpit2/switches/beacon_on",
    "light_nav": "sim/cockpit2/switches/navigation_lights_on",
    "ap_master": "sim/cockpit2/autopilot/servos_on",
    "ap_heading": "sim/cockpit2/autopilot/heading_status",
    "ap_nav": "sim/cockpit2/autopilot/nav_status",
    "ap_approach": "sim/cockpit2/autopilot/approach_status",
    "ap_altitude": "sim/cockpit2/autopilot/altitude_hold_status",
    "ap_vs": "sim/cockpit2/autopilot/vvi_status",
    "ap_flc": "sim/cockpit2/autopilot/speed_status",
    "athr": "sim/cockpit2/autopilot/autothrottle_enabled",
    "ap_heading_sel": "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot",
    "ap_altitude_sel": "sim/cockpit2/autopilot/altitude_dial_ft",
    "ap_speed_sel": "sim/cockpit2/autopilot/airspeed_dial_kts_mach",
    "ap_vs_sel": "sim/cockpit2/autopilot/vvi_dial_fpm",
    "radio_height_ft": "sim/cockpit2/gauges/indicators/radio_altimeter_height_ft_pilot",
    "battery": "sim/cockpit2/electrical/battery_on",
    "mach": "sim/flightmodel/misc/machno",
    "vso": "sim/aircraft/view/acf_Vso",
    "vs": "sim/aircraft/view/acf_Vs",
    "vno": "sim/aircraft/view/acf_Vno",
    "stall": "sim/cockpit2/annunciators/stall_warning",
    "overspeed": "sim/flightmodel/failures/over_vne",
    "loc": "sim/cockpit2/radios/indicators/nav1_display_horizontal",
    "gs": "sim/cockpit2/radios/indicators/nav1_display_vertical",
    "loc_dots": "sim/cockpit2/radios/indicators/hsi_hdef_dots_pilot",
    "gs_dots": "sim/cockpit2/radios/indicators/hsi_vdef_dots_pilot",
    "g": "sim/flightmodel/forces/g_nrml",
    "ice": "sim/flightmodel/failures/frm_ice",
    "anti_ice": "sim/cockpit2/ice/ice_inlet_heat_on_per_engine",
    "autobrake": "sim/cockpit2/switches/auto_brake_level",
    "reversers": "sim/flightmodel2/engines/thrust_reverser_deploy_ratio",
    "seatbelt": "sim/cockpit2/switches/fasten_seat_belts",
    "apu_n1": "sim/cockpit2/electrical/APU_N1_percent",
}
IDENTITY = {
    "icao": "sim/aircraft/view/acf_ICAO",
    "tail": "sim/aircraft/view/acf_tailnum",
    "name": "sim/aircraft/view/acf_ui_name",
}
TRAFFIC = {
    "tcas_count": "sim/cockpit2/tcas/indicators/tcas_num_acf",
    "tcas_lat": "sim/cockpit2/tcas/targets/position/lat",
    "tcas_lon": "sim/cockpit2/tcas/targets/position/lon",
    "tcas_ele": "sim/cockpit2/tcas/targets/position/ele",
    "tcas_psi": "sim/cockpit2/tcas/targets/position/psi",
    "tcas_speed": "sim/cockpit2/tcas/targets/position/V_msc",
    "tcas_wow": "sim/cockpit2/tcas/targets/position/weight_on_wheels",
    "tcas_gear": "sim/cockpit2/tcas/targets/position/gear_deploy",
    "tcas_hex": "sim/cockpit2/tcas/targets/modeS_id",
    "tcas_type": "sim/cockpit2/tcas/targets/icao_type",
    "tcas_flight": "sim/cockpit2/tcas/targets/flight_id",
}
ALL = {**OWNSHIP, **SYSTEMS, **IDENTITY, **TRAFFIC}

# X-Plane's transponder modes (off=0, stdby=1, on=2, alt=3, test=4, GND=5, TA only=6, TA/RA=7), as LocalTC names them
XPDR_MODES = {0: "off", 1: "standby", 2: "on", 3: "alt", 4: "test", 5: "ground", 6: "alt", 7: "alt"}
JET_TYPES = {4, 5, 7}  # acf_en_type: low-bypass (before 12), single and multi-spool; 2, 8, 9 and 10 are turboprops
PISTON_TYPES = {0, 1}


def _first(value: Any, default: float = 0.0) -> float:
    if isinstance(value, list):
        return float(value[0]) if value else default
    return float(value) if value is not None else default


def _num(v: dict[str, Any], key: str, default: float = 0.0) -> float:
    return _first(v.get(key), default)


def squawk_of(value: Any) -> str:
    code = int(_first(value)) % 10000
    return f"{code:04d}"


def flaps_index(handle: float, detents: float) -> int:
    """The flap handle's detent: its ratio over the detents the aircraft has (X-Plane's count of them, beyond up)."""
    n = int(detents)
    return int(round(max(0.0, min(1.0, handle)) * n)) if n > 0 else (1 if handle > 0.05 else 0)


def ownship(v: dict[str, Any], t: float) -> OwnshipState | None:
    if v.get("lat") is None or v.get("lon") is None:
        return None
    engines = v.get("engines") or []
    count = int(_num(v, "engine_count", len(engines) if isinstance(engines, list) else 1)) or 1
    running = any(bool(e) for e in (engines[:count] if isinstance(engines, list) else [engines]))
    tx = int(_num(v, "com_tx", 6))
    flow = v.get("fuel_flow_kgs") or []
    vis = v.get("vis_sm")
    oat = v.get("oat_c")
    rain = _num(v, "rain")
    precip = (8 if oat is not None and oat < 0 else 4) if rain > 0.05 else 2
    qnh = _num(v, "qnh_pa")
    return OwnshipState(
        t=t,
        lat=round(float(v["lat"]), 6), lon=round(float(v["lon"]), 6),
        alt_msl_ft=round(_num(v, "elevation_m") * FT_PER_M, 1),
        alt_indicated_ft=round(_num(v, "alt_indicated_ft"), 1),
        alt_agl_ft=round(_num(v, "agl_m") * FT_PER_M, 1),
        altimeter_inhg=round(_num(v, "baro_set_inhg", 29.92), 2),
        hdg_mag=round(_num(v, "hdg_mag") % 360, 1), hdg_true=round(_num(v, "hdg_true") % 360, 1),
        ias_kt=round(_num(v, "ias_kt"), 1), gs_kt=round(_num(v, "gs_ms") * KT_PER_MS, 1),
        vs_fpm=round(_num(v, "vs_fpm")),
        on_ground=bool(_num(v, "on_ground")),
        squawk=squawk_of(v.get("squawk", 1200)),
        xpdr_mode=XPDR_MODES.get(int(_num(v, "xpdr_mode", 3)), "alt"),  # type: ignore[arg-type]
        xpdr_ident=bool(_num(v, "xpdr_ident")),
        com1_mhz=round(_num(v, "com1_khz") / 1000.0, 3), com2_mhz=round(_num(v, "com2_khz") / 1000.0, 3),
        com1_tx=tx == 6, com2_tx=tx == 7, com2_rx=bool(_num(v, "com2_rx")),
        gear_down=bool(_num(v, "gear_handle", 1)),
        flaps_index=flaps_index(_num(v, "flap_handle"), _num(v, "flap_detents")),
        parking_brake=_num(v, "parking_brake") > 0.5,
        engine_running=running,
        wind_dir_true=round(_num(v, "wind_dir") % 360, 1), wind_kt=round(_num(v, "wind_ms") * KT_PER_MS, 1),
        magvar=round(-_num(v, "magvar"), 1),  # (X-Plane's is west-positive: true = magnetic - variation)
        altimeter_setting_inhg=round(qnh * INHG_PER_PA, 2) if qnh > 0 else 29.92,
        temperature_c=round(float(oat), 1) if oat is not None else None,
        visibility_m=round(float(vis) * 1609.34) if vis is not None else None,
        precip=precip,
        zulu_s=round(_num(v, "zulu_s"), 1), local_s=round(_num(v, "local_s"), 1) if v.get("local_s") is not None else None,
        fuel_lb=round(_num(v, "fuel_kg") * LB_PER_KG, 1),
        fuel_flow_pph=round(_first(flow) * LB_PER_KG * 3600.0, 1),
        gross_weight_lb=round(_num(v, "weight_kg") * LB_PER_KG, 1),
    )


def systems(v: dict[str, Any], t: float) -> AircraftSystems:
    brake = _num(v, "speedbrake")
    engines = v.get("engines") or []
    count = int(_num(v, "engine_count", 1)) or 1
    kind = int(_first(v.get("engine_type"), 0))
    reversers = v.get("reversers") or []
    flap_detents = int(_num(v, "flap_detents"))
    return AircraftSystems(
        t=t,
        gear_pct=round(_first(v.get("gear_ratio"), 1.0), 2),
        flaps_pct=round(_num(v, "flap_deploy") * 100.0, 1),
        flaps_positions=flap_detents,
        spoilers_pct=round(max(0.0, brake) * 100.0, 1), spoilers_armed=brake < -0.25,
        light_landing=bool(_num(v, "light_landing")), light_taxi=bool(_num(v, "light_taxi")),
        light_strobe=bool(_num(v, "light_strobe")), light_beacon=bool(_num(v, "light_beacon")),
        light_nav=bool(_num(v, "light_nav")),
        ap_master=bool(_num(v, "ap_master")), ap_heading=_num(v, "ap_heading") > 0, ap_nav=_num(v, "ap_nav") > 0,
        ap_approach=_num(v, "ap_approach") > 0, ap_altitude=_num(v, "ap_altitude") > 0, ap_vs=_num(v, "ap_vs") > 0,
        ap_flc=_num(v, "ap_flc") > 0, athr_armed=_num(v, "athr", -1) >= 0,
        ap_heading_sel=round(_num(v, "ap_heading_sel") % 360, 1), ap_altitude_sel=float(round(_num(v, "ap_altitude_sel"))),
        ap_speed_sel=float(round(_num(v, "ap_speed_sel"))), ap_vs_sel=float(round(_num(v, "ap_vs_sel"))),
        com1_standby_mhz=round(_num(v, "com1_stby_khz") / 1000.0, 3),
        radio_height_ft=float(round(min(_num(v, "radio_height_ft"), 2500.0), -1)),
        battery=bool(_num(v, "battery")),
        engines_running=sum(1 for e in (engines[:count] if isinstance(engines, list) else [engines]) if e),
        mach=round(_num(v, "mach"), 2),
        vs0_kt=float(round(_num(v, "vso"))), vs1_kt=float(round(_num(v, "vs"))), vmo_kt=float(round(_num(v, "vno"))),
        stall_warning=bool(_num(v, "stall")), overspeed_warning=bool(_num(v, "overspeed")),
        loc_received=bool(_num(v, "loc")), gs_received=bool(_num(v, "gs")),
        # (dots, 2.5 full scale, to MSFS's -127..127 in tens)
        loc_deviation=int(round(max(-127.0, min(127.0, _num(v, "loc_dots") * 127 / 2.5)), -1)),
        gs_deviation=int(round(max(-127.0, min(127.0, _num(v, "gs_dots") * 127 / 2.5)), -1)),
        g_force=round(_num(v, "g", 1.0) * 20) / 20, ice_pct=float(round(max(0.0, _num(v, "ice")) * 100)),
        anti_ice=bool(_first(v.get("anti_ice"))),
        # X-Plane's switch: 0 RTO, 1 off, 2-5 the levels (the profiles read it as it comes)
        autobrake=int(_num(v, "autobrake", -1)),
        reverser_pct=float(round(max([0.0] + [float(r) for r in (reversers[:count] if isinstance(reversers, list) else [])])
                                 * 100, -1)),
        jet=kind in JET_TYPES, piston=kind in PISTON_TYPES,
        seatbelt=bool(_num(v, "seatbelt")), apu_pct=round(max(0.0, min(1.0, _num(v, "apu_n1") / 100.0)), 2),
    )


def identity(v: dict[str, Any], t: float) -> AircraftIdentity:
    icao = str(v.get("icao") or "").strip().upper()
    title = str(v.get("name") or "").strip()
    # The type as a callsign says it, as MSFS's ATC TYPE has it: the maker in the aircraft's name ("Boeing 737-800":
    # "Boeing 6NN"), else the designator (a light aircraft's "C172" is said "Skyhawk" from there)
    first = title.split()[0] if title.split() else ""
    maker = first.title() if first.isalpha() and len(first) >= 3 and first.upper() != icao else icao
    return AircraftIdentity(t=t, title=title, atc_id=str(v.get("tail") or "").strip().upper(), atc_type=maker,
                            atc_model=icao)


def traffic(v: dict[str, Any], types: list[str], flights: list[str]) -> tuple[TrafficTarget, ...]:
    """X-Plane's TCAS targets: its own AI, and a traffic plugin's (LiveTraffic, xPilot ...) where one writes them. The
    first is the user's aircraft."""
    lats, lons = v.get("tcas_lat") or [], v.get("tcas_lon") or []
    count = min(int(_num(v, "tcas_count")), len(lats), len(lons), TCAS_TARGETS)
    out = []
    for i in range(1, count):
        lat, lon = float(lats[i]), float(lons[i])
        if abs(lat) < 1e-6 and abs(lon) < 1e-6:
            continue

        def at(key: str, default: float = 0.0) -> float:
            seq = v.get("tcas_" + key) or []
            return float(seq[i]) if i < len(seq) else default

        hex_ = int(at("hex"))
        flight = flights[i] if i < len(flights) else ""
        out.append(TrafficTarget(
            object_id=hex_ or 10_000_000 + i, atc_id=flight, atc_model=types[i] if i < len(types) else "",
            lat=round(lat, 6), lon=round(lon, 6), alt_ft=round(at("ele") * FT_PER_M, 1), hdg_true=round(at("psi") % 360, 1),
            gs_kt=round(at("speed") * KT_PER_MS, 1), on_ground=bool(at("wow")), gear=at("gear", 1.0)))
    return tuple(out)
