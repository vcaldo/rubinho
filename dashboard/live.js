"use strict";

// Each tab owns its camera and controls. Only the visible tab uses the canvases.
const controls = {archive:{}, live:{lines:true,paving:true,target:false,threshold:"4"}};
const watch = {lap:{points:[],events:[]}, follow:true, history:[], meta:null, filter:null};
let liveTimer, epoch = 0;
const liveClock = seconds => clock(seconds).padStart(9,"0");
const startLabel = start => start === "standing" ? "Standing start" : start === "rolling" ? "Rolling" : "";

function switchTab(live) {
  if (live === liveMode || !track) return;
  const save = live ? controls.archive : controls.live, load = live ? controls.live : controls.archive;
  for (const id of ["lines","paving","target","threshold"]) {
    const field = id === "threshold" ? "value" : "checked";
    save[id] = $(id)[field];
    $(id)[field] = load[id];
  }
  save.scroll = $("events").scrollTop;
  if (live && recordingView) Object.assign(recordingView,{camera,focus,index});
  if (!live) Object.assign(watch,{camera,index});
  clearTimeout(liveTimer);
  epoch++;
  dragging = null;
  liveMode = live;
  useMap(live && watch.map || archiveMap);
  document.body.classList.toggle("live",live);
  document.body.classList.remove("alert");
  $("recordingsTab").setAttribute("aria-pressed",!live);
  $("liveTab").setAttribute("aria-pressed",live);
  for (const id of ["archive","refresh","local"]) $(id).hidden=live;
  showLeaderboard($("libraryView").hidden);
  for (const id of ["session","liveHeader","follow","gearBox"]) $(id).hidden=!live;
  $("targetName").textContent=live ? "AI target" : "AI target A";
  message();
  if (live) {
    setDriverView(false);
    camera = watch.camera;
    index = watch.index || 0;
    showLive();
    poll(epoch);
  } else showRecording();
  $("events").scrollTop=load.scroll || 0;
}

function follow(on) {
  watch.follow = on;
  $("follow").disabled = on;
  if (on) index = Math.max(0,watch.lap.points.length-1);
}

function showLive() {
  laps=[watch.lap];
  focus=0;
  aligned=false;
  maxSpeed=watch.maxSpeed || 220;
  distanceMax=watch.distanceMax || 4500;
  $("max").textContent=maxSpeed;
  $("alignment").textContent="Driven distance (m)";
  $("targetLabel").hidden=!watch.lap.target;
  $("key").replaceChildren();
  follow(watch.follow);
  sessionStatus();
  events();
  if (camera) redraw();
  else fit();
}

function sessionStatus(disconnected=false) {
  const m=watch.meta;
  const stale=disconnected || m?.stale;
  const source=m ? (m.source==="ai" ? "AI" : "Human") : "";
  const driver=source + (m?.origin==="motionsim" ? " · MotionSim" : " · Telemetry");
  const status=stale ? "No signal · stale" : !m ? "Waiting for session" : {
    waiting:"Waiting for start", recording:"Recording", finished:"Session complete", cancelled:"Attempt cancelled"
  }[m.status];
  document.body.classList.toggle("alert",!!stale || m?.status==="cancelled");
  $("headline").textContent=[source,status,m ? "Lap "+m.lap+" · "+liveClock(m.elapsed) : ""].filter(Boolean).join("  /  ");
  $("badge").textContent=m?.demo ? "LIVE · DEMO" : "LIVE";
  $("driver").textContent=m ? driver : "No recorder";
  if ($("status").textContent!==status) $("status").textContent=status;
  $("lapNumber").textContent=m ? "Lap "+m.lap+(m.total ? " / "+m.total : "")+
    (m.start ? " · "+startLabel(m.start) : "") : "Lap —";
  $("timer").textContent=m ? liveClock(m.elapsed) : "--:--.---";
  $("clock").textContent=m ? (m.clock==="wall" ? "Wall time" : "Simulation time")+
    (m.provisional ? " · Provisional" : "") : "";
  const last=watch.history.at(-1);
  $("lastTime").textContent=last ? liveClock(last.time) : "—";
  $("completed").textContent=last?.lap || 0;
  $("sessionNote").textContent=disconnected ? "Dashboard disconnected. Retrying…" :
    stale ? "Waiting for fresh data. The preview is frozen." :
    !m ? "Start a recorder or an AI test to see telemetry here." :
    m.limited ? "Preview sample limit reached. Recording continues separately." :
    m.status==="cancelled" ? m.reason :
    m.status==="waiting" ? (m.origin==="human" ? "Cross the yellow line to start." : "Waiting for the first sample.") :
    m.reason ? m.reason+" · Previous attempt discarded." :
    m.provisional ? "The first pass will realign when the recorder finds the finish line." : "";
  $("key").textContent=m?.demo ? "Demo · 4× replay" : "";
}

function historyList() {
  const list=$("history");
  list.replaceChildren();
  for (const item of [...watch.history].reverse()) {
    const row=element("div","lap"), line=element("div");
    line.append(element("span","","Lap "+item.lap),element("strong","",liveClock(item.time)));
    row.append(line,element("span","muted",startLabel(item.start)));
    if (item.file && !($("skipAI").checked && item.file.startsWith("ai_runs/"))) {
      const open=element("button","","Open in Recordings →");
      open.onclick=()=>{showLeaderboard(false); switchTab(false); refresh(item.file);};
      row.append(document.createElement("br"),open);
    }
    list.append(row);
  }
}

function updateLive(data,filter) {
  if (!data.session) return sessionStatus(!!watch.meta);
  const changed=data.session!==watch.meta?.session;
  const reset=changed || data.stream!==watch.meta?.stream || data.first===0 && watch.lap.points.length>0;
  if (changed) {
    camera=null;
    watch.maxSpeed=220;
    watch.distanceMax=4500;
  }
  if (reset) {
    const target=changed ? data.target : watch.lap.target;
    watch.lap={points:[],events:[],target,gate:data.gate,clock:data.clock,source:data.source,
      wheels:data.origin!=="motionsim",level:data.level,vehicle:data.vehicle,configuration:data.configuration};
    watch.follow=true;
    index=0;
  }
  const lap=watch.lap;
  if (data.first!==lap.points.length || data.first+data.points.length!==data.size) {
    watch.meta=null; // request a full snapshot on the next poll
    throw Error("Live cursor mismatch");
  }
  const refilter=filter!==watch.filter;
  if (refilter) lap.events=[];
  watch.filter=filter;
  const oldMax=watch.maxSpeed, oldDistance=watch.distanceMax;
  for (const p of data.points) {
    lap.points.push(p);
    if (p.v>watch.maxSpeed) watch.maxSpeed=Math.ceil((p.v+20)/20)*20;
    if (p.d>watch.distanceMax) watch.distanceMax=Math.ceil(p.d/500)*500;
  }
  if (data.cursor?.v>watch.maxSpeed) watch.maxSpeed=Math.ceil((data.cursor.v+20)/20)*20;
  if (data.history) {
    watch.history=data.history;
    historyList();
  }
  watch.meta=data;
  const rebuild=reset || oldMax!==watch.maxSpeed || oldDistance!==watch.distanceMax;
  const firstPoint=data.first===0 && data.size>0;
  const firstEvent=!lap.events.length && Object.keys(data.events).length>0;
  if (rebuild || refilter || firstPoint || firstEvent) {
    Object.assign(lap.events,data.events);
    if (rebuild) return showLive();
    events();
  } else {
    for (const [number,event] of Object.entries(data.events)) {
      const row=lap.events[number]?.row;
      lap.events[number]=event;
      eventRow(event,0,row);
      if (!row) $("events").append(event.row);
    }
    $("eventCount").textContent=lap.events.length;
  }
  sessionStatus();
  if (data.points.length) {
    // Extend only the two new tails. Camera or scale changes rebuild both bitmaps.
    drawLap(mapBase.c,lap,0,p=>project(p.x,p.y),false,data.first);
    plotSpeed(lap,0,data.first);
    if (watch.follow) follow(true);
  }
  if (data.points.length || refilter || data.cursor && watch.follow) highlight();
}

async function poll(version) {
  const m=watch.meta, filter=$("threshold").value;
  const query=new URLSearchParams({session:m?.session || "",stream:m?.stream ?? -1,
    after:watch.lap.points.length,history:m?.historyVersion ?? -1,
    threshold:filter,refilter:filter!==watch.filter ? 1 : 0});
  const start=performance.now();
  let delay=125;
  try {
    const response=await fetch("/api/live?"+query,{signal:AbortSignal.timeout(6000)});
    if (!response.ok) throw Error("Live unavailable");
    const data=await response.json();
    if (version!==epoch) return;
    if (data.level && (data.level.toLowerCase()!==track.level || (data.layout || "gp")!==track.layout)) {
      const map=await courseMap(data.level,data.layout);
      if (version!==epoch) return;
      watch.map=map;
      useMap(map);
    }
    updateLive(data,filter);
    if (!data.session || data.status==="finished" || data.status==="cancelled") delay=500;
  } catch(e) {
    if (version!==epoch) return;
    sessionStatus(true);
    delay=750;
  }
  liveTimer=setTimeout(()=>poll(version),Math.max(20,delay-(performance.now()-start)));
}

$("follow").onclick=()=>{
  follow(true);
  reveal(watch.meta?.cursor || watch.lap.points[index]);
  highlight();
};
$("recordingsTab").onclick=()=>switchTab(false);
$("liveTab").onclick=()=>switchTab(true);
loadRecordingFolders();
