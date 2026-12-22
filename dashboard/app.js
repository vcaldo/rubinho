"use strict";

const $ = id => document.getElementById(id);
const letters = ["A", "B"];
const wheelNames = ["FL", "FR", "RL", "RR"];
const colors = ["#ff764c", "#79cfff"];
const palette = [[87,126,255], [58,207,255], [79,226,175], [255,224,106], [255,102,70]];
const cache = new Map();
let archive = [], track, laps = [], selection = [], focus = 0, index = 0, revision = 0;
let maxSpeed, distanceMax, aligned, camera, mapBase, chartBase, chartArea, dragging;
let liveMode = false, recordingView;
let archiveFolders = {}, archiveRevision = 0;
const folderStorage = "rubinho-recording-folders";
const clock = seconds => {
  const ms = Math.round(seconds * 1000);
  return Math.floor(ms / 60000) + ":" + ((ms % 60000) / 1000).toFixed(3).padStart(6,"0");
};
const tag = i => element("span", "tag" + (i ? " b" : ""), letters[i]);
const title = lap => (lap.source === "ai" ? "AI" : "Human") +
  (lap.clock==="simulation" && lap.lap ? " · Lap "+lap.lap : "");
function element(name, cls = "", text = "") {
  const el = document.createElement(name);
  el.className = cls;
  el.textContent = text;
  return el;
}
function message(text = "") {
  $("message").textContent = text;
  $("message").hidden = !text || liveMode;
}
async function request(path) {
  const res = await fetch(path);
  if (!res.ok) throw Error("Could not read telemetry. Refresh the archive.");
  return res.json();
}
function recordingStamp(lap) {
  const id = lap.run_id || lap.id;
  const date = id.match(/(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)/);
  return date ? date[3]+"/"+date[2]+" · "+date.slice(4,7).join(":") : id;
}
function markExit(container, lap) {
  if (!lap.track_exit) return;
  const badge=element("span","trackExit","⚠ Track limits");
  badge.title="Estimated exit with all four tyres outside the track";
  container.append(badge);
}
function libraryLap(row,run) {
  const lap=row.lap, i=selection.indexOf(lap.id);
  const entry=element("div","lapEntry" + (i < 0 ? "" : i ? " second" : " selected"));
  const button=element("button","pick");
  const heading=element("span","lapTitle",title(lap));
  if (i>=0) heading.append(tag(i));
  const time=element("strong","",clock(lap.time_s));
  if (run.others.length) time.append(element("small","",row===run ? "Best" : lapGap(row,run)));
  button.append(heading,time);
  markExit(button,lap);
  if (row===run) {
    button.append(element("span","muted",recordingStamp(lap)+" · "+lap.clock+" time"));
    if (lap.label) button.append(element("span","muted",lap.label));
  }
  button.append(element("span","muted",Math.round(lap.distance_m)+" m · "+lap.top_speed_kmh.toFixed(1)+" km/h"+
    (lap.source==="ai" ? " · "+lap.start : "")+
    (lap.outlap?.mode==="short" ? " · short "+Math.round(lap.outlap.distance_m)+" m" : "")));
  button.title=lap.file || lap.id;
  button.onclick=()=>select([lap.id]);
  const actions=element("div","actions");
  const link=element("a","","JSON ↓");
  link.href="/download?id=" + encodeURIComponent(lap.id);
  if (i===0) actions.append(element("span","primary","Primary lap"));
  else {
    const compare=element("button","",i===1 ? "− Remove" : "+ Compare");
    compare.onclick=()=>select(i===1 ? [selection[0]] : [selection[0],lap.id]);
    actions.append(compare);
  }
  actions.append(link);
  entry.append(button,actions);
  return entry;
}
function library() {
  const list = $("list");
  list.replaceChildren();
  $("count").textContent = libraryRuns.length+(libraryRuns.length===1 ? " run" : " runs");
  $("libraryHint").hidden = !archive.length;
  if (!archive.length) list.append(element("p","hint","No recordings found. Record a lap and refresh."));
  for (const source of ["ai","human"]) {
    const group = libraryRuns.filter(run => run.lap.source === source);
    if (!group.length) continue;
    list.append(element("p","group",source === "ai" ? "AI runs" : "Human runs"));
    for (const run of group) list.append(runCard(run,"library"));
  }
}
async function readArchive(folders) {
  const skipAI = $("skipAI").checked;
  if (!skipAI && !folders.human && !folders.ai) return request("/api/laps");
  const response = await fetch("/api/laps", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify(skipAI ? {...folders,ai:false} : folders)
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "Could not read recording folders.");
  return data;
}
async function refresh(openId, folders=archiveFolders) {
  const version = ++archiveRevision;
  message("Reading recordings…");
  $("folderError").hidden = true;
  try {
    const data = await readArchive(folders);
    if (openId && (folders.human || folders.ai) && !data.laps.some(lap => lap.id === openId)) {
      const defaults = await readArchive({});
      const opened = defaults.laps.find(lap => lap.id === openId);
      if (opened) data.laps.push(opened);
    }
    if (version !== archiveRevision) return;
    revision++;
    cache.clear();
    if (folders !== archiveFolders) {
      archiveFolders = folders;
      sessionStorage.setItem(folderStorage, JSON.stringify(folders));
    }
    archive = data.laps;
    loadLeaderboard(archive);
    $("skipped").textContent = data.skipped.length ? "Skipped invalid files · " + data.skipped.join(", ") : "";
    if (!archive.length) {
      selection = [];
      recordingView = null;
      if (!liveMode) showRecording();
      library();
      return message();
    }
    const available = id => archive.some(lap => lap.id === id);
    const ids = openId && available(openId) ? [openId] : selection.filter(available);
    const initial=libraryRuns.find(run=>run.lap.wheels) || libraryRuns[0];
    await select(ids.length ? ids : [initial.lap.id]);
    if (openId && !available(openId) && version === archiveRevision) message("Recording unavailable.");
  } catch(e) {
    if (version !== archiveRevision) return;
    $("folderError").textContent = e.message;
    $("folderError").hidden = false;
    message(e.message);
  }
}
function loadRecordingFolders() {
  try {
    $("skipAI").checked = sessionStorage.getItem("rubinho-skip-ai") === "true";
    archiveFolders = JSON.parse(sessionStorage.getItem(folderStorage)) || {};
  } catch {
    archiveFolders = {};
  }
  $("humanFolder").value = archiveFolders.human || "";
  $("aiFolder").value = archiveFolders.ai || "";
  $("aiFolder").disabled = $("skipAI").checked;
  $("recordingFolders").open = !!(archiveFolders.human || archiveFolders.ai);
  refresh();
}
$("skipAI").onchange = () => {
  $("aiFolder").disabled = $("skipAI").checked;
  sessionStorage.setItem("rubinho-skip-ai", String($("skipAI").checked));
  return refresh();
};
$("folderForm").onsubmit = event => {
  event.preventDefault();
  return refresh(undefined, {
    human:$("humanFolder").value.trim(), ai:$("aiFolder").value.trim()
  });
};
async function select(ids) {
  const version = ++revision;
  message("Loading lap…");
  try {
    const next = await Promise.all(ids.map(async id => {
      const threshold = liveMode ? controls.archive.threshold : $("threshold").value;
      const url = "/api/lap?" + new URLSearchParams({id,threshold});
      if (!cache.has(url)) {
        if (cache.size >= 6) cache.delete(cache.keys().next().value);
        cache.set(url, await request(url));
      }
      return {...archive.find(x => x.id === id), ...cache.get(url)};
    }));
    if (version !== revision) return;
    // A lap opened from Live or the leaderboard can be behind a collapsed card.
    for (const run of libraryRuns) {
      if (run.others.some(row=>ids.includes(row.lap.id))) expandedLibrary.add(runKey(run));
    }
    selection = ids;
    recordingView = {laps:next, focus:0, index:0, camera:null};
    library();
    if (!liveMode) showRecording();
    message();
  } catch(e) { if (version === revision) message(e.message); }
}
function showRecording() {
  setDriverView(!!recordingView?.laps.some(l => l.driverTelemetry));
  if (!recordingView) {
    laps = [];
    camera = null;
    $("map").width = $("chart").width = 0;
    $("key").replaceChildren();
    events();
    sample();
    return;
  }
  ({laps,focus,index,camera} = recordingView);
  aligned = laps.length === 2 && laps.every(l => l.splits.length);
  distanceMax = aligned ? track.length : Math.max(...laps.map(l => l.points.at(-1).d));
  maxSpeed = Math.max(20, ...laps.map(l => Math.ceil(l.top_speed_kmh / 20) * 20));
  $("max").textContent = maxSpeed;
  $("key").replaceChildren();
  laps.forEach((l,i) => {
    const row = element("div");
    row.append(tag(i), element("i"), document.createTextNode(title(l) + " · " + clock(l.time_s)));
    markExit(row,l);
    $("key").append(row);
  });
  $("targetLabel").hidden = !laps[0].target;
  $("alignment").textContent = aligned ? "Common circuit distance (m)" : "Driven distance (m)";
  events();
  if (camera) redraw();
  else fit();
}
function events() {
  const container = $("events");
  container.replaceChildren();
  let total = 0;
  laps.forEach((lap,i) => {
    total += lap.events.length;
    if (!lap.events.length) container.append(element("p","hint",(liveMode ? "" : letters[i] + " · ") +
      (liveMode && !lap.points.length ? "Waiting for samples." :
      !lap.wheels ? "No wheel telemetry." : track.length ? "No events detected." : "No kerb contacts. Limits unavailable.")));
    for (const e of lap.events) container.append(eventRow(e,i));
  });
  $("eventCount").textContent = total;
}
function eventRow(e,i,row=element("button","event")) {
  const p = laps[i].points[e.index];
  const left = element("span",e.kind,(laps.length > 1 ? letters[i]+" · " : "") +
    (e.kind === "kerb" ? "Kerb" : "Exit est.")+" · "+Math.round(p.d)+" m");
  left.append(element("small","",e.wheels.join("  ")));
  const right = element("span","",e.duration.toFixed(3)+" s");
  right.append(element("small","",Math.round(p.v)+" km/h"));
  row.replaceChildren(left,right);
  row.title = "Peak " + e.peak.toFixed(1) + " km/h · Go to " + clock(p.t);
  row.onclick = () => {
    if (liveMode) follow(false);
    camera.x = p.x;
    camera.y = p.y;
    camera.zoom = 14;
    focus = i;
    index = e.index;
    redraw();
  };
  e.row = row;
  return row;
}
function surface(name) {
  if (!name) return "Unknown";
  if (name === "RUMBLE_STRIP") return "Kerb";
  return name[0] + name.slice(1).toLowerCase().replaceAll("_"," ");
}
function sample(p) {
  const lap = laps[focus];
  $("atTime").textContent = !p ? "—" : liveMode ? liveClock(p.t) : clock(p.t);
  $("active").className = "tag" + (focus ? " b" : "");
  $("active").textContent = liveMode ? (watch.follow ? "LIVE" : "Held") : letters[focus];
  $("distance").textContent = p ? p.d.toFixed(1) : "—";
  $("speed").textContent = p ? p.v.toFixed(1) : "—";
  $("gearBox").hidden = !driverView && !liveMode && !Number.isFinite(p?.gear);
  $("gear").textContent = p?.gear ?? "—";
  $("position").textContent = Number.isFinite(p?.z) ?
    "XYZ "+[p.x,p.y,p.z].map(v=>v.toFixed(1)).join(", ")+" m" : "";
  $("wheels").replaceChildren();
  for (const name of new Set([...wheelNames,...Object.keys(p?.wheels ?? {})])) {
    const w = p?.wheels?.[name] || {};
    const blank = !p || (liveMode && !lap.wheels);
    const row = element("tr"), limit = w.limit || "unknown";
    row.append(element("td","",name));
    if (driverView) row.append(element("td","",w.wheelSpeed?.toFixed(1) ?? "—"),
      element("td","",w.steerDeg?.toFixed(1) ?? "—"));
    row.append(element("td","",w.load?.toFixed(0) ?? "—"));
    row.append(element("td",!w.surface ? "unknown" : w.surface === "RUMBLE_STRIP" ? "kerb" : "",blank ? "—" : surface(w.surface)),
      element("td",limit,blank ? "—" : limit[0].toUpperCase()+limit.slice(1)));
    $("wheels").append(row);
  }
  if (!p) {
    $("trackMeta").textContent = $("accuracy").textContent = $("split").textContent = "";
    $("trackName").textContent = "Gheo Interlagos";
    return;
  }
  $("accuracy").textContent = !lap.wheels ? "This recording has no wheel data." :
    !track.length ? "No calibrated white lines. Limits unknown." :
    "Limits estimated from tyre width and painted lines. Uncertainty allowance ±" + track.margin.toFixed(2) + " m.";
  const car = (lap.configuration || "").split("/").pop().replace(/\.pc$/,"") || lap.vehicle;
  $("trackName").textContent = lap.level.toLowerCase() === "gheo_interlagos" ? "Gheo Interlagos" : lap.level;
  $("trackMeta").textContent = (!track.road.length ? "Reference map missing" : !track.length ?
      "Road guide only · uncalibrated" : lap.clock === "wall" ? "MotionSim · wall time" :
      lap.vehicle + " · " + car + (p.gearbox ? " · "+p.gearbox : ""));
  for (const l of laps) for (const e of l.events) {
    e.row.classList.toggle("current",l===lap && e.index<=index && index<e.end);
  }
  let note = "Move across either view to inspect a sample.";
  if (driverView) note = "Move across any chart or the map. Use ← and → on a chart to step through samples.";
  if (liveMode) note = watch.follow ? "Select a point on the map or chart to inspect it." :
    "Inspecting " + liveClock(p.t) + " · Select Follow live to return to the latest sample.";
  if (laps.length === 2) {
    const [a,b] = laps;
    const k = Math.floor(p.s / a.section);
    const start = k * a.section;
    if (!aligned || p.s == null) note = "No shared reference here. Section times unavailable.";
    else if (a.clock !== b.clock) note = "Different clocks · wall and simulation times cannot be compared.";
    else if (a.splits[k] == null || b.splits[k] == null) note = "Incomplete crossing data for this section.";
    else {
      const delta = b.splits[k] - a.splits[k];
      note = start+"–"+Math.round(Math.min(start+a.section,track.length))+" m  ·  A "+a.splits[k].toFixed(3)+
        " s  ·  B "+b.splits[k].toFixed(3)+" s  ·  B − A "+(delta>=0?"+":"")+delta.toFixed(3)+" s";
    }
  }
  $("split").textContent = note;
}

// Paint static geometry once per camera change. Scrubbing only copies two bitmaps.
function buffer(canvas) {
  const ratio = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const copy = document.createElement("canvas");
  copy.width = canvas.width = Math.round(w * ratio);
  copy.height = canvas.height = Math.round(h * ratio);
  const c = copy.getContext("2d");
  c.scale(ratio,ratio);
  c.lineCap = c.lineJoin = "round";
  c.font = "11px Segoe UI, sans-serif";
  return {c,w,h,copy,ratio};
}
function restore(canvas, base) {
  const c = canvas.getContext("2d");
  c.resetTransform();
  c.clearRect(0,0,canvas.width,canvas.height);
  c.drawImage(base.copy,0,0);
  c.scale(base.ratio,base.ratio);
  return c;
}
function fit() {
  if (!laps.length) return;
  let left=Infinity, right=-Infinity, bottom=Infinity, top=-Infinity;
  if (liveMode) {
    // Keep the entire circuit in view even before the first sample.
    left=-561; right=123; bottom=-544; top=515;
  }
  for (const lap of laps) for (const p of lap.points) {
    left=Math.min(left,p.x); right=Math.max(right,p.x);
    bottom=Math.min(bottom,p.y); top=Math.max(top,p.y);
  }
  camera = {x:(left+right)/2, y:(bottom+top)/2, height:right-left+70, width:top-bottom+70, zoom:1};
  redraw();
}
function project(x,y) {
  return [mapBase.w/2+(y-camera.y)*camera.scale, mapBase.h/2+(x-camera.x)*camera.scale];
}
function line(c,a,b,color,width=1) {
  c.beginPath(); c.moveTo(...a); c.lineTo(...b);
  c.strokeStyle=color; c.lineWidth=width; c.stroke();
}
function circle(c,x,y,r,color) {
  c.beginPath(); c.arc(x,y,r,0,Math.PI*2); c.fillStyle=color; c.fill();
}
function speedColor(v) {
  const f = Math.max(0,Math.min(3.999,v/maxSpeed*4)), i = Math.floor(f);
  return "rgb("+palette[i].map((x,k)=>Math.round(x+(palette[i+1][k]-x)*(f-i))).join(",")+")";
}
function terrain(c) {
  $("terrainKey").hidden = !track.length || !$("paving").checked;
  if (!track.length) {
    for (let i=0;i<track.road.length;i++) {
      const row = track.road[i];
      line(c,project(...row),project(...track.road[(i+1)%track.road.length]),"#49505a",row[3]*camera.scale);
    }
    return;
  }
  if ($("paving").checked) {
    const fills = {grass:"#1a332e", paving:"#282f39",gravel:"#64523f",kerb:"#b26553"};
    for (const [group,fill] of Object.entries(fills)) {
      c.beginPath();
      for (const ring of track.outlines[group] || []) {
        c.moveTo(...project(...ring[0]));
        for (const p of ring) c.lineTo(...project(...p));
        c.closePath();
      }
      c.fillStyle=fill; c.fill("evenodd");
    }
  }
  const rows = track.sections;
  c.beginPath();
  for (const offset of [0,2]) {
    c.moveTo(...project(rows[0][offset],rows[0][offset+1]));
    for (const r of rows) c.lineTo(...project(r[offset],r[offset+1]));
    c.closePath();
  }
  c.fillStyle="#3a424c"; c.fill("evenodd");
  if ($("lines").checked) {
    for (let i=0;i<rows.length;i++) {
      const a=rows[i], b=rows[(i+1)%rows.length];
      if (!a[4] || !b[4]) continue;
      for (const j of [0,2]) line(c,project(a[j],a[j+1]),project(b[j],b[j+1]),
        camera.zoom > 3 ? "#ebedf0" : "#969fa9",Math.max(.7,.22*camera.scale));
    }
  }
}
function drawLap(c,lap,i,coords,chart=false,first=0) {
  const width = chart ? 2 : Math.max(3,Math.min(6,camera.scale*.65));
  const parts = [];
  const base = chart ? chartBase : mapBase;
  let prev=first ? base.tail : null, total=0;
  for (let j=first;j<lap.points.length;j++) {
    const p = lap.points[j];
    const next = coords(p);
    if (chart && lap.driverTelemetry && j && p.t-lap.points[j-1].t>lap.maxGap) prev=null;
    if (prev && next && (!chart || Math.abs(next[0]-prev[0]) < chartArea.width/2)) {
      const len = Math.hypot(next[0]-prev[0],next[1]-prev[1]);
      if (len < .45) continue;
      const color = chart ? colors[i] : speedColor(p.v);
      if (!i) parts.push([prev,next,color]);
      else {
        // Split long segments too, so B stays dashed at any zoom.
        const period=chart ? 16 : 24;
        const at = d => [prev[0]+(next[0]-prev[0])*d/len, prev[1]+(next[1]-prev[1])*d/len];
        for (let d=0; d<len;) {
          const phase=(total+d)%period;
          const visible=phase<period/2;
          const end=Math.min(len,d+Math.max(.001,(visible ? period/2 : period)-phase));
          if (visible) parts.push([at(d),at(end),color]);
          d=end;
        }
      }
      total += len;
    }
    prev = next;
  }
  base.tail=prev;
  // Stroke the full outline first so short adjacent segments cannot erase one another.
  if (i && !chart) for (const [a,b] of parts) line(c,a,b,"#10151f",width+2.5);
  for (const [a,b,color] of parts) line(c,a,b,color,width);
}
function drawMap() {
  mapBase = buffer($("map"));
  const {c,w,h} = mapBase;
  camera.scale = Math.min((w-32)/camera.width,(h-40)/camera.height)*camera.zoom;
  terrain(c);
  laps.forEach((lap,i) => {
    if (!i && $("target").checked && lap.target) {
      c.beginPath();
      for (const p of lap.target) c.lineTo(...project(...p));
      c.closePath();
      c.setLineDash([6,5]); c.strokeStyle="#f1f3fc"; c.lineWidth=1.6; c.stroke(); c.setLineDash([]);
    }
    drawLap(c,lap,i,p=>project(p.x,p.y));
    const gate = lap.gate || (!liveMode && lap.points[0]);
    if (!gate || (!gate.dir && !lap.points[8])) return;
    const dir = gate.dir || {x:lap.points[8]?.x-gate.x,y:lap.points[8]?.y-gate.y};
    const [x,y] = project(gate.x,gate.y);
    c.save(); c.translate(x,y); c.rotate(Math.atan2(dir.x,dir.y));
    const half = Math.max(10,17.5*camera.scale);
    line(c,[0,-half],[0,half],"#080b10",4);
    c.setLineDash([3,3]); line(c,[0,-half],[0,half],i?colors[i]:"#fff",2.5);
    c.restore();
    if (!i) {
      c.fillStyle="#fff"; c.fillText("S / F",x-10,y-half-6);
      if (liveMode) return;
      for (const fraction of [.09,.32,.6,.87]) {
        const j=Math.floor(fraction*lap.points.length), a=lap.points[j], b=lap.points[j+5];
        if (!b) continue;
        c.save(); c.translate(...project(a.x,a.y)); c.rotate(Math.atan2(b.x-a.x,b.y-a.y));
        for (const dy of [-4,4]) {
          line(c,[-4,dy],[3,0],"#141a20",4); line(c,[-4,dy],[3,0],"#fff",2);
        }
        c.restore();
      }
    }
  });
  const units = [1,2,5,10,20,50,100,200,500].filter(d=>d*camera.scale<88).pop() || 1;
  c.fillStyle="#c1cbd4"; c.fillText(units+" m",18,h-20);
  line(c,[18,h-14],[18+units*camera.scale,h-14],"#c1cbd4",2);
  c.fillText("N →",w-43,22);
}
function getX(p) { return aligned ? p.s : p.d; }
function distanceX(p) {
  const d=getX(p);
  return d == null ? null : chartArea.x+d/distanceMax*chartArea.width;
}
function chartPoint(p) {
  const x=distanceX(p);
  return x == null ? null : [x,chartArea.y+chartArea.height*(1-p.v/maxSpeed)];
}
function plotSpeed(lap,i,first=0) {
  const {c}=chartBase, {x,y,width,height}=chartArea;
  if (!i && laps.length===1 && lap.points.length) {
    const grad=c.createLinearGradient(0,y,0,y+height);
    grad.addColorStop(0,"#ff764c45"); grad.addColorStop(1,"#ff764c02");
    const start=Math.max(0,first-1);
    c.fillStyle=grad; c.beginPath(); c.moveTo(chartPoint(lap.points[start])[0],y+height);
    for (let j=start;j<lap.points.length;j++) {
      const p=lap.points[j];
      if (lap.driverTelemetry && j && p.t-lap.points[j-1].t>lap.maxGap) {
        c.lineTo(distanceX(lap.points[j-1]),y+height);
        c.closePath();
        c.moveTo(distanceX(p),y+height);
      }
      c.lineTo(...chartPoint(p));
    }
    c.lineTo(liveMode ? chartPoint(lap.points.at(-1))[0] : x+width,y+height);
    c.closePath(); c.fill();
  }
  drawLap(c,lap,i,chartPoint,true,first);
}
function drawChart() {
  chartBase = buffer($("chart"));
  const {c,w,h} = chartBase;
  const left=driverView ? 55 : 44;
  chartArea = {x:left,y:14,width:w-left-23,height:h-40};
  const {x,y,width,height} = chartArea;
  c.fillStyle="#a1adbb"; c.textAlign="right";
  for (let i=0;i<=4;i++) {
    const yp = y + height*i/4;
    line(c,[x,yp],[x+width,yp],"#2b323b");
    c.fillText(maxSpeed*(1-i/4),x-9,yp+4);
  }
  distanceGrid(c,y,height);
  laps.forEach((lap,i)=>plotSpeed(lap,i));
  if (driverView) drawSignals();
}
function distanceGrid(c,y,height) {
  const {x,width}=chartArea;
  c.fillStyle="#a1adbb"; c.textAlign="center";
  const step = width>620 ? 500 : 1000;
  for (let d=0;d<=distanceMax;d+=step) {
    const xp=x+d/distanceMax*width;
    line(c,[xp,y],[xp,y+height],"#252b33");
    c.fillText(d,xp,y+height+17);
  }
}
function highlight() {
  if (!laps.length) return;
  const retained=laps[focus].points[index];
  const p=(liveMode && watch.follow && watch.meta?.cursor) || retained;
  const m=restore($("map"),mapBase);
  const c=restore($("chart"),chartBase);
  if (!p) return sample();
  const [x,y]=project(p.x,p.y);
  if (p!==retained) {
    line(m,project(retained.x,retained.y),[x,y],speedColor(p.v),3);
    line(c,chartPoint(retained),chartPoint(p),colors[0],2);
  }
  circle(m,x,y,8,"#10161e"); circle(m,x,y,6,"white"); circle(m,x,y,4,speedColor(p.v));
  if (camera.scale>3) {
    for (const [name,w] of Object.entries(p.wheels)) {
      if (w.x==null || w.y==null) continue;
      const [a,b]=project(w.x,w.y);
      circle(m,a,b,4,"#12171c");
      circle(m,a,b,3,w.limit==="outside"?"#ff764c":w.limit==="inside"?"#61dec1":"#aaa");
      if (camera.scale>12) {
        m.fillStyle="#fff"; m.fillText(name,a+5,b-3);
      }
    }
  }
  const q=chartPoint(p);
  if (q) {
    line(c,[q[0],chartArea.y],[q[0],chartArea.y+chartArea.height],"#ffffffaa");
    circle(c,...q,5,"#fff"); circle(c,...q,3,colors[focus]);
  }
  if (driverView) highlightSignals(p);
  sample(p);
}
function redraw() {
  if (!laps.length || !$("leaderboard").hidden) return;
  drawMap(); drawChart(); highlight();
}

function zoom(factor,x=mapBase?.w/2,y=mapBase?.h/2) {
  if (!camera) return;
  const prev=camera.zoom;
  camera.zoom=Math.max(.65,Math.min(80,prev*factor));
  const move=(1-prev/camera.zoom)/camera.scale;
  camera.x+=(y-mapBase.h/2)*move;
  camera.y+=(x-mapBase.w/2)*move;
  drawMap(); highlight();
}
function reveal(p) {
  if (!p) return;
  const [px,py]=project(p.x,p.y);
  if (px<8 || py<8 || px>mapBase.w-8 || py>mapBase.h-8) {
    camera.x=p.x; camera.y=p.y; drawMap();
  }
}
function inspect(event,chart,signals=false) {
  if (!laps.length) return;
  const x=event.offsetX, y=event.offsetY;
  if (dragging && !chart) {
    camera.x=dragging.cx-(y-dragging.y)/camera.scale;
    camera.y=dragging.cy-(x-dragging.x)/camera.scale;
    drawMap(); highlight(); return;
  }
  if (!laps[focus].points.length) return;
  let best=Infinity, pick=focus, ix=index;
  // On the shared distance axis, use speed only to distinguish overlapping laps.
  const yWeight = !chart ? 1 : !signals && (liveMode || laps.length>1) ? .002 : 0;
  laps.forEach((lap,i)=>{
    if (signals && i!==focus) return;
    lap.points.forEach((p,j)=>{
      const q=chart ? chartPoint(p) : project(p.x,p.y);
      if (!q) return;
      const d=(q[0]-x)**2+(q[1]-y)**2*yWeight;
      if (d<best) { best=d; pick=i; ix=j; }
    });
  });
  if (!chart && best>32**2) return;
  if (liveMode) follow(false);
  focus=pick; index=ix;
  if (chart) reveal(laps[focus].points[index]);
  highlight();
}
$("map").onwheel=e=>{e.preventDefault(); zoom(e.deltaY<0?1.25:.8,e.offsetX,e.offsetY);};
$("map").onpointerdown=e=>{
  if (!camera) return;
  inspect(e,false);
  dragging={x:e.offsetX,y:e.offsetY,cx:camera.x,cy:camera.y};
  $("map").setPointerCapture(e.pointerId);
};
$("map").onlostpointercapture=()=>{dragging=null;};
$("map").onpointermove=e=>{if (!liveMode || dragging) inspect(e,false);};
$("chart").onpointermove=e=>{if (!liveMode || e.buttons) inspect(e,true);};
$("chart").onpointerdown=e=>inspect(e,true);
$("fit").onclick=fit;
$("in").onclick=()=>zoom(1.5);
$("out").onclick=()=>zoom(1/1.5);
$("threshold").onchange=()=>{if (!liveMode) select(selection);};
for (const id of ["lines","paving","target"]) $(id).onchange=redraw;
$("refresh").onclick=()=>refresh();
$("libraryTab").onclick=()=>showLeaderboard(false);
$("leaderboardTab").onclick=()=>showLeaderboard(true);
$("filters").onchange=renderLeaderboard;
$("clearFilters").onclick=()=>{
  $("filters").reset();
  renderLeaderboard();
};
new ResizeObserver(redraw).observe($("plot"));
new ResizeObserver(redraw).observe($("chart"));
