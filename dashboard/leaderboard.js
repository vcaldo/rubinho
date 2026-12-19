"use strict";

let standings = [], totalRuns = 0;

function recordedText(value) {
  const text = typeof value === "string" ? value.trim() : "";
  return text && text.toLowerCase() !== "unknown" ? text : "Unknown";
}

function leaderboardRows(laps) {
  // Keep the library in catalog order. Only round times when drawing the table.
  return laps.filter(lap => Number.isFinite(lap.time_s) && lap.time_s > 0).map(lap => ({
    lap,
    vehicle: recordedText(lap.vehicle),
    source: lap.source === "ai" ? "AI" : lap.source === "human" ? "Human" : "Unknown",
    driver: recordedText(lap.driver_name || lap.driver),
    start: lap.start === "standing" ? "Standing" : lap.start === "rolling" ? "Rolling" :
      lap.start === "recorded" ? "Recorded (unknown)" : "Unknown",
    clock: lap.clock === "simulation" ? "Simulation" : lap.clock === "wall" ? "Wall" : "Unknown"
  })).sort((a,b) => a.lap.time_s - b.lap.time_s);
}

function runKey({lap}) {
  // Without an explicit run ID, each recording stands on its own.
  const id = recordedText(lap.run_id);
  return id === "Unknown" ? lap : id;
}

function rankLaps(rows, filters) {
  const active = Object.entries(filters).filter(([,value]) => value);
  const seen = new Set(), ranked = [];
  // Rows are fastest first, so the first match wins even when filtering by start type.
  for (const row of rows) {
    if (!active.every(([key,value]) => row[key] === value)) continue;
    const run = runKey(row);
    if (seen.has(run)) continue;
    seen.add(run);
    ranked.push({...row, rank:ranked.length + 1});
  }
  return ranked;
}

function loadLeaderboard(laps) {
  standings = leaderboardRows(laps);
  totalRuns = new Set(standings.map(runKey)).size;
  const named = standings.some(row => row.driver !== "Unknown");
  $("driverColumn").hidden = !named;
  for (const select of $("filters").querySelectorAll("select")) {
    const key = select.name, previous = select.value;
    const values = new Set(standings.map(row => row[key]));
    if (key === "source") values.add("Human").add("AI");
    if (key === "driver") {
      select.parentElement.hidden = !named;
      if (!named) values.clear();
    }
    select.replaceChildren(select.options[0]);
    for (const value of [...values].sort()) select.add(new Option(value,value));
    if (values.has(previous)) select.value = previous;
  }
  if (!$("leaderboard").hidden) renderLeaderboard();
}

function renderLeaderboard() {
  const filters = Object.fromEntries(new FormData($("filters")));
  const rows = rankLaps(standings,filters);
  const count = rows.length;
  $("resultCount").textContent = (count === totalRuns ? "" : count + " of ") +
    totalRuns + (totalRuns === 1 ? " run" : " runs");
  $("clockNote").hidden = !(rows.some(row => row.clock === "Wall") && rows.some(row => row.clock === "Simulation"));
  $("noResults").hidden = count > 0;
  $("noResults").textContent = standings.length ? "No laps match these filters." : "No recordings found.";

  const body = $("results");
  const columns = $("leaderboard").querySelectorAll("th[data-field]:not([hidden])");
  body.replaceChildren();
  for (const row of rows) {
    const lap = row.lap, tr = element("tr");
    tr.append(element("td","",row.rank), element("td","",clock(lap.time_s)));
    for (const column of columns) {
      const value = row[column.dataset.field];
      const cell = element("td",value === "Unknown" ? "unknown" : "",value);
      cell.dataset.label = column.textContent;
      tr.append(cell);
    }
    const stamp = recordingStamp(lap) + (lap.clock === "simulation" && lap.lap ? " · Lap " + lap.lap : "");
    tr.append(element("td","muted",stamp));
    body.append(tr);
  }
}

function showLeaderboard(open) {
  $("libraryTab").setAttribute("aria-pressed",!open);
  $("leaderboardTab").setAttribute("aria-pressed",open);
  $("libraryView").hidden = open;
  $("filters").hidden = !open;
  $("leaderboard").hidden = !open || liveMode;
  document.body.classList.toggle("ranking",!$("leaderboard").hidden);
  if (!$("leaderboard").hidden) renderLeaderboard();
}
