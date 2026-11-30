/* Airline operations and event-validated career missions. */
"use strict";

window.Operations = (() => {
  const date = (value) => {
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? "" : parsed.toLocaleString();
  };
  const statusLabel = (status) => status.replaceAll("_", " ");

  function render(data) {
    const profile = data.profile || {};
    if (document.activeElement !== $("#ops-company")) $("#ops-company").value = profile.company || "";
    if (document.activeElement !== $("#ops-pilot")) $("#ops-pilot").value = profile.pilot || "";
    $("#ops-flight-context").textContent = data.plan
      ? `${data.plan.callsign || "Flight"} · ${data.plan.origin} → ${data.plan.destination}`
      : "No flight plan loaded";
    $("#ops-dispatch").disabled = !data.plan;
    const dispatches = data.dispatches || [];
    $("#ops-dispatches").innerHTML = dispatches.length ? dispatches.map((item) => `
      <article class="ops-entry">
        <div><b>${esc(item.callsign)} · ${esc(item.origin)} → ${esc(item.destination)}</b>
          <div class="hint">${esc(item.mission_title || item.aircraft || "Aircraft unspecified")}${item.route ? ` · ${esc(item.route)}` : ""}</div>
          <div class="hint">${esc(date(item.created_at))}</div></div>
        <div class="ops-actions"><span class="ops-status">${esc(statusLabel(item.status))}</span>
          ${item.status === "assigned" ? `<button class="btn small" data-accept-dispatch="${esc(item.id)}">Accept</button>` : ""}</div>
      </article>`).join("") : '<p class="muted small">No dispatches yet. Load a flight plan and create one to begin.</p>';
    $("#ops-message-dispatch").innerHTML = `<option value="">No dispatch context</option>` + dispatches
      .map((item) => `<option value="${esc(item.id)}">${esc(item.callsign)} · ${esc(item.origin)}-${esc(item.destination)}</option>`).join("");
    $("#ops-messages").innerHTML = (data.messages || []).length ? (data.messages || []).map((item) => `
      <article class="ops-entry"><div><b>${esc(item.subject)}</b><div class="hint">${esc(item.body)}</div>
        <div class="hint">${esc(date(item.created_at))} · ${esc(item.direction)} · local outbox</div></div></article>`).join("")
      : '<p class="muted small">No company messages saved.</p>';
    $("#ops-acars").innerHTML = (data.acars || []).length ? (data.acars || []).map((item) => `
      <article class="ops-entry"><span class="ops-code">${esc(item.kind)}</span><div><b>${esc(item.message)}</b>
        <div class="hint">${esc(date(item.created_at))}${item.dispatch_id ? " · dispatch linked" : ""}</div></div></article>`).join("")
      : '<p class="muted small">ACARS entries from dispatch and simulator events will appear here.</p>';
  }

  async function load() {
    try { render(await api("operations")); } catch (error) { fail(error); }
  }

  $("#ops-dispatch").addEventListener("click", async () => {
    try {
      await api("operations/dispatch", {});
      await load();
      toast("Dispatch created");
    } catch (error) { fail(error); }
  });
  $("#ops-profile-save").addEventListener("click", async () => {
    try {
      await api("operations/profile", { company: $("#ops-company").value, pilot: $("#ops-pilot").value });
      await load();
      toast("Profile saved");
    } catch (error) { fail(error); }
  });
  $("#ops-dispatches").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-accept-dispatch]");
    if (!button) return;
    try {
      await api("operations/accept", { id: button.dataset.acceptDispatch });
      await load();
      toast("Dispatch accepted");
    } catch (error) { fail(error); }
  });
  $("#ops-message-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api("operations/message", {
        subject: $("#ops-subject").value,
        body: $("#ops-message-body").value,
        dispatch_id: $("#ops-message-dispatch").value
      });
      $("#ops-message-form").reset();
      await load();
      toast("Message saved to the local outbox");
    } catch (error) { fail(error); }
  });

  return { update: render, show: load };
})();

window.CareerPage = (() => {
  const number = (value) => Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 1 });
  const objectiveActual = (objective, actual) => {
    if (actual == null) return "Telemetry not available";
    if (objective.unit === "ft/min" || objective.unit === "NM" || objective.unit === "ft" ||
        objective.unit === "min" || objective.unit === "lb") return `${number(actual)} ${objective.unit}`;
    return String(actual);
  };

  function renderTracks(data) {
    $("#career-tracks").innerHTML = (data.careers || []).map((career) => `
      <button class="career-track ${career.id === data.selected_career ? "selected" : ""}"
        data-career-id="${esc(career.id)}" aria-pressed="${career.id === data.selected_career}">
        <b>${esc(career.title)}</b><span>${esc(career.role)}</span>
      </button>`).join("");
  }

  function renderBriefing(data) {
    const box = $("#mission-briefing");
    const briefing = data.briefing || {};
    if (!briefing.mission) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    box.hidden = false;
    const mission = briefing.mission;
    const scenario = briefing.scenario || {};
    const plan = briefing.flight_plan || {};
    const actual = data.live_context || {};
    const active = Boolean(data.active_mission === mission.id);
    const missionState = (data.missions || []).find((item) => item.id === mission.id);
    const canStart = Boolean(missionState?.unlocked && missionState.status !== "completed" && !data.active_mission);
    const contextText = [
      actual.simulator ? `Simulator: ${actual.simulator} ${actual.sim_version || ""}`.trim() : "Simulator: waiting for a live session",
      actual.aircraft_type ? `Aircraft telemetry: ${actual.aircraft_type}${actual.aircraft_title ? ` · ${actual.aircraft_title}` : ""}` : "Aircraft telemetry: not identified yet",
      actual.position ? `Position: ${Number(actual.position.lat).toFixed(3)}, ${Number(actual.position.lon).toFixed(3)} · ${actual.position.on_ground ? "on ground" : "airborne"}` : "Position: not available"
    ];
    const objectives = mission.objectives.map((objective) => `
      <li><b>${esc(objective.label)}</b><span>${esc(objective.operator)} ${esc(objective.target)}${objective.unit ? ` ${esc(objective.unit)}` : ""}</span></li>`
    ).join("");
    box.innerHTML = `
      <div class="mission-briefing-head">
        <div><div class="eyebrow">${esc(briefing.career?.title || "")} · ${esc(mission.difficulty)} · ${number(mission.estimated_min)} min</div>
          <h3>${esc(mission.title)} briefing</h3></div>
        ${active ? '<span class="ops-status">Mission in progress</span>' : ""}
      </div>
      <p>${esc(briefing.story)}</p>
      <div class="briefing-route"><b>${esc(plan.origin)} → ${esc(plan.destination)}</b>
        <span>${esc(plan.rules)} · ${esc(plan.aircraft)} · ${number(plan.cruise_ft)} ft</span>
        ${plan.alternate ? `<span>Alternate ${esc(plan.alternate)}</span>` : ""}</div>
      <p class="hint">${esc(scenario.positioning)}</p>
      <p class="hint">${esc(scenario.telemetry_note)}</p>
      <h4>Objectives</h4><ul class="briefing-objectives">${objectives}</ul>
      <div class="mission-context"><b>Simulator context</b>${contextText.map((line) => `<span>${esc(line)}</span>`).join("")}</div>
      ${active ? '<button class="btn small" data-abandon-mission>Abandon mission</button>'
        : canStart ? `<button class="btn primary" data-start-mission="${esc(mission.id)}">Prepare flight plan &amp; start mission</button>`
          : `<p class="hint">${esc(missionState?.lock_reason || (missionState?.status === "completed" ? "This mission is already complete." : "Another mission is active."))}</p>`}`;
  }

  function renderMissions(data) {
    const missions = (data.missions || []).filter((mission) => mission.career_id === data.selected_career);
    $("#career-missions").innerHTML = missions.map((mission) => {
      const progress = mission.progress || {};
      const completeCount = mission.objectives.filter((objective) => {
        const result = progress[objective.id];
        return typeof result === "object" ? Boolean(result.complete) : Boolean(result);
      }).length;
      const percent = mission.objectives.length ? completeCount / mission.objectives.length * 100 : 0;
      const canSelect = mission.unlocked && mission.status !== "completed" && !data.active_mission;
      const stateLabel = data.active_mission === mission.id ? "In progress"
        : mission.status === "completed" ? "Completed"
          : mission.unlocked ? mission.status : "Locked";
      const objectiveRows = mission.objectives.map((objective) => {
        const result = progress[objective.id];
        const isObject = result && typeof result === "object";
        const done = isObject ? Boolean(result.complete) : Boolean(result) && mission.status === "completed";
        const actual = isObject ? objectiveActual(objective, result.actual)
          : done ? "Verified" : mission.status === "completed" ? "Not met" : "Pending";
        return `<li class="${done ? "objective-done" : ""}"><span>${esc(objective.label)}</span><small>${esc(actual)}</small></li>`;
      }).join("");
      return `<article class="card mission-card ${mission.selected ? "mission-selected" : ""}">
        <div class="mission-top"><div><span class="eyebrow">${esc(mission.difficulty)} · ${number(mission.estimated_min)} min</span>
          <h3>${esc(mission.title)}</h3></div><span class="ops-status">${esc(stateLabel)}</span></div>
        <p>${esc(mission.description)}</p>
        <div class="mission-route"><b>${esc(mission.origin)} → ${esc(mission.destination)}</b>
          <span>${esc(mission.rules)} · ${esc(mission.aircraft_category)} · ${esc(mission.aircraft_types.join(", "))}</span></div>
        <ul class="mission-objective-list">${objectiveRows}</ul>
        <div class="mission-progress"><div class="mission-progress-fill" style="width:${Math.min(100, Math.max(0, percent))}%"></div></div>
        <div class="row"><span class="hint">${completeCount}/${mission.objectives.length} objectives verified</span>
          <b class="mission-reward">+${Number(mission.reward_xp)} XP</b>
          ${canSelect ? `<button class="btn small ${mission.selected ? "" : "primary"}" data-select-mission="${esc(mission.id)}">${mission.selected ? "Briefing selected" : "View briefing"}</button>` : ""}
        </div>${!mission.unlocked ? `<p class="hint lock-reason">${esc(mission.lock_reason)}</p>` : ""}
      </article>`;
    }).join("");
  }

  function renderHistory(data) {
    const box = $("#career-history");
    if (!(data.history || []).length) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    box.hidden = false;
    const names = new Map((data.missions || []).map((mission) => [mission.id, mission.title]));
    box.innerHTML = `<h3>Mission history</h3><div class="history-list">${data.history.map((run) => `
      <div class="history-row"><b>${esc(names.get(run.mission_id) || run.mission_id)}</b>
        <span class="ops-status">${esc(run.status)}</span><span class="hint">${esc(run.completed_at ? date(run.completed_at) : date(run.created_at))}</span>
        ${run.flight_id ? `<span class="hint">Flight ${esc(run.flight_id.slice(0, 8))}</span>` : ""}
      </div>`).join("")}</div>`;
  }

  function date(value) {
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? "" : parsed.toLocaleString();
  }

  function render(data) {
    $("#career-rank").textContent = `${data.rank || "Student"} · ${data.career_rank_index || 1}/5`;
    $("#career-xp").textContent = `${data.xp || 0} XP · ${data.completed_missions || 0} career missions complete`;
    const stats = data.stats || {};
    $("#career-stats").innerHTML = `<span>${Number(stats.flights || 0)} flights</span>
      <span>${Number(stats.hours || 0)} air hours</span><span>${Number(stats.distance_nm || 0).toLocaleString()} NM logged</span>`;
    renderTracks(data);
    renderMissions(data);
    renderBriefing(data);
    renderHistory(data);
  }

  async function load() {
    try { render(await api("career")); } catch (error) { fail(error); }
  }

  $("#career-tracks").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-career-id]");
    if (!button || button.getAttribute("aria-pressed") === "true") return;
    try {
      render(await api("career/select", { id: button.dataset.careerId }));
    } catch (error) { fail(error); }
  });
  $("#career-missions").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-select-mission]");
    if (!button) return;
    try {
      const result = await api("career/mission/select", { id: button.dataset.selectMission });
      render(result.career);
    } catch (error) { fail(error); }
  });
  $("#mission-briefing").addEventListener("click", async (event) => {
    const start = event.target.closest("[data-start-mission]");
    const abandon = event.target.closest("[data-abandon-mission]");
    try {
      if (start) {
        await api("career/mission/start", {});
        toast("Mission plan prepared; connecting to the simulator");
        await load();
      } else if (abandon) {
        await api("career/abandon", {});
        await load();
      }
    } catch (error) { fail(error); }
  });

  return { update: render, show: load };
})();
