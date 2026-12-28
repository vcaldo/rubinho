"use strict";

let standings = [], libraryRuns = [];
const expandedBoard = new Set(), expandedLibrary = new Set();

function recordedText(value) {
  const text = typeof value === "string" ? value.trim() : "";
  return text && text.toLowerCase() !== "unknown" ? text : "Unknown";
}

function leaderboardRows(laps) {
  // Keep the library in catalog order. Only round times for display.
  return laps.filter(lap => Number.isFinite(lap.time_s) && lap.time_s > 0).map((lap,order) => ({
    lap, order,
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
  const runs = new Map();
  // Rows are fastest first, so the first match wins even when filtering by start type.
  for (const row of rows) {
    if (!active.every(([key,value]) => row[key] === value)) continue;
    const key = runKey(row), run = runs.get(key);
    if (run) {
      run.others.push(row);
      run.order = Math.min(row.order,run.order);
    } else {
      runs.set(key,{...row, rank:runs.size + 1, others:[]});
    }
  }
  return [...runs.values()];
}

function loadLeaderboard(laps) {
  standings = leaderboardRows(laps);
  libraryRuns = rankLaps(standings,{}).sort((a,b)=>a.order-b.order);
  const named = standings.some(row => row.driver !== "Unknown");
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

function runCard(run, view) {
  const ranked = view === "leaderboard";
  const card = ranked ? element("li","rankCard") : element("div","lap");
  const render = ranked ? rankedLap : libraryLap;
  card.append(render(run,run));
  if (!run.others.length) return card;

  // Keep the two views independent, even when filters change the winning lap.
  const expanded = ranked ? expandedBoard : expandedLibrary;
  const key = runKey(run), count = run.others.length;
  const label = count + " more lap" + (count === 1 ? "" : "s");
  const button = element("button","lapToggle");
  const panel = element("div","otherLaps");
  panel.id = view + "Laps" + run.rank;
  button.type = "button";
  button.setAttribute("aria-controls",panel.id);
  function display(open) {
    if (open && !panel.children.length) {
      for (const row of run.others) panel.append(render(row,run));
    }
    panel.hidden = !open;
    button.setAttribute("aria-expanded",String(open));
    button.textContent = open ? "Hide other laps" : label;
    if (!ranked && !open) {
      selection.forEach((id,i) => {
        if (run.others.some(row => row.lap.id === id)) button.append(tag(i));
      });
    }
  }
  display(expanded.has(key));
  button.onclick = () => {
    if (panel.hidden) expanded.add(key);
    else expanded.delete(key);
    display(panel.hidden);
  };
  card.append(button,panel);
  return card;
}

function lapGap(row, best) {
  if (row.clock!==best.clock || row.start!==best.start || row.clock==="Unknown") return "";
  return "+"+(row.lap.time_s-best.lap.time_s).toFixed(3)+" s";
}

function rankedLap(row, run) {
  const lap=row.lap, best=row===run;
  const button=element("button","rankedLap");
  button.title="Open in Library";
  button.onclick=()=>{
    showLeaderboard(false);
    return select([lap.id]);
  };
  const time=element("span","rankTime",clock(lap.time_s));
  const number=lap.lap ? "Lap "+lap.lap : "Lap";
  time.append(element("small","",best ? "Best · "+number : number+"  "+lapGap(row,run)));
  markExit(time,lap);
  const car=element("span","",row.vehicle);
  car.append(element("small","",row.source+(row.driver==="Unknown" ? "" : " · "+row.driver)));
  const start=element("span","rankStart",row.start);
  const approach = lap.outlap?.mode==="short" ? " · short "+Math.round(lap.outlap.distance_m)+" m" : "";
  start.append(element("small","",row.clock+" time"+approach));
  button.append(element("span","rank",best ? "#"+run.rank : ""),time,car,start,
    element("span","muted",recordingStamp(lap)));
  return button;
}

function renderLeaderboard() {
  const filters = Object.fromEntries(new FormData($("filters")));
  const include = $("includeExits").checked;
  const rows = rankLaps(standings.filter(({lap}) =>
    lap.reason ? include && lap.reason==="Track exit" : include || !lap.track_exit),filters);
  const count = rows.length, totalRuns = libraryRuns.length;
  $("resultCount").textContent = (count === totalRuns ? "" : count + " of ") +
    totalRuns + (totalRuns === 1 ? " run" : " runs");
  const clocks=new Set(rows.flatMap(run=>[run,...run.others].map(row=>row.clock)));
  $("clockNote").hidden = !(clocks.has("Wall") && clocks.has("Simulation"));
  $("noResults").hidden = count > 0;
  $("noResults").textContent = standings.length ? "No laps match these filters." : "No recordings found.";

  const body = $("results");
  body.replaceChildren();
  for (const run of rows) body.append(runCard(run,"leaderboard"));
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
