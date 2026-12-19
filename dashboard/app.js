"use strict";

const $ = id => document.getElementById(id);
const letters = ["A", "B"];
const wheelNames = ["FL", "FR", "RL", "RR"];
const colors = ["#ff764c", "#79cfff"];
const palette = [[87,126,255], [58,207,255], [79,226,175], [255,224,106], [255,102,70]];
const cache = new Map();
let archive = [], track, laps = [], selection = [], focus = 0, index = 0, revision = 0;
let maxSpeed, distanceMax, aligned, camera, mapBase, chartBase, chartArea, dragging;
const clock = seconds => {
  const ms = Math.round(seconds * 1000);
  return Math.floor(ms / 60000) + ":" + ((ms % 60000) / 1000).toFixed(3).padStart(6,"0");
};
const tag = i => element("span", "tag" + (i ? " b" : ""), letters[i]);
const title = lap => lap.source === "ai" ? "AI · Lap " + lap.lap : "Human";
function element(name, cls = "", text = "") {
  const el = document.createElement(name);
  el.className = cls;
  el.textContent = text;
  return el;
}
function message(text = "") {
  $("message").textContent = text;
  $("message").hidden = !text;
}
async function request(path) {
  const res = await fetch(path);
  if (!res.ok) throw Error("Could not read telemetry. Refresh the archive.");
  return res.json();
}
function library() {
  const list = $("list");
  list.replaceChildren();
  $("count").textContent = archive.length;
  for (const source of ["ai","human"]) {
    const group = archive.filter(lap => lap.source === source);
    if (!group.length) continue;
    list.append(element("p","group",source === "ai" ? "AI runs" : "Human laps"));
    for (const lap of group) {
      const i = selection.indexOf(lap.id);
      const card = element("div","lap" + (i < 0 ? "" : i ? " second" : " selected"));
      const button = element("button","pick");
      const heading = element("span","lapTitle",title(lap) + (lap.source === "ai" ? " · " + lap.start : ""));
      if (i >= 0) heading.append(tag(i));
      const date = lap.run_id.match(/(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)/);
      const stamp = date ? date[3]+"/"+date[2]+" · "+date.slice(4,7).join(":") : lap.run_id;
      button.append(heading, element("strong","",clock(lap.time_s)),
        element("span","muted",Math.round(lap.distance_m)+" m  ·  "+lap.top_speed_kmh.toFixed(1)+" km/h"),
        element("span","muted",stamp+" · "+lap.clock+" time"));
      if (lap.label) button.append(element("span","muted",lap.label));
      button.title = lap.id;
      button.onclick = () => select([lap.id]);
      const actions = element("div","actions");
      const link = element("a","","JSON ↓");
      link.href = "/download?id=" + encodeURIComponent(lap.id);
      if (i === 0) actions.append(element("span","primary","Primary lap"));
      else {
        const compare = element("button","",i === 1 ? "− Remove" : "+ Compare");
        compare.onclick = () => select(i === 1 ? [selection[0]] : [selection[0],lap.id]);
        actions.append(compare);
      }
      actions.append(link);
      card.append(button,actions);
      list.append(card);
    }
  }
}
async function refresh() {
  message("Reading recordings…");
  try {
    cache.clear();
    const [data, map] = await Promise.all([request("/api/laps"), request("/api/map")]);
    track = map;
    archive = data.laps;
    $("skipped").textContent = data.skipped.length ? "Skipped invalid files · " + data.skipped.join(", ") : "";
    if (!archive.length) {
      laps = [];
      library();
      return message("No recordings found. Record a lap and refresh.");
    }
    const ids = selection.filter(id => archive.some(lap => lap.id === id));
    await select(ids.length ? ids : [(archive.find(l => l.wheels) || archive[0]).id]);
  } catch(e) { message(e.message); }
}
async function select(ids) {
  const version = ++revision;
  message("Loading lap…");
  try {
    const next = await Promise.all(ids.map(async id => {
      const url = "/api/lap?" + new URLSearchParams({id,threshold:$("threshold").value});
      if (!cache.has(url)) {
        if (cache.size >= 6) cache.delete(cache.keys().next().value);
        cache.set(url, await request(url));
      }
      return {...archive.find(x => x.id === id), ...cache.get(url)};
    }));
    if (version !== revision) return;
    laps = next;
    selection = ids;
    focus = index = 0;
    aligned = laps.length === 2 && laps.every(l => l.splits.length);
    distanceMax = aligned ? track.length : Math.max(...laps.map(l => l.points.at(-1).d));
    maxSpeed = Math.max(20, ...laps.map(l => Math.ceil(l.top_speed_kmh / 20) * 20));
    $("max").textContent = maxSpeed;
    $("key").replaceChildren();
    laps.forEach((l,i) => {
      const row = element("div");
      row.append(tag(i), element("i"), document.createTextNode(title(l) + " · " + clock(l.time_s)));
      $("key").append(row);
    });
    const target = laps[0].target;
    $("targetLabel").hidden = !target;
    $("lines").disabled = $("paving").disabled = !track.length;
    $("alignment").textContent = aligned ? "Common circuit distance (m)" : "Driven distance (m)";
    library();
    events();
    fit();
    message();
  } catch(e) { if (version === revision) message(e.message); }
}
function events() {
  const container = $("events");
  container.replaceChildren();
  let total = 0;
  laps.forEach((lap,i) => {
    total += lap.events.length;
    if (!lap.events.length) container.append(element("p","hint",letters[i] + " · " +
      (!lap.wheels ? "No wheel telemetry." : track.length ? "No events detected." : "No kerb contacts. Limits unavailable.")));
    lap.events.forEach(e => {
      const p = lap.points[e.index];
      const row = element("button","event");
      const left = element("span",e.kind,(laps.length > 1 ? letters[i]+" · " : "") +
        (e.kind === "kerb" ? "Kerb" : "Exit est.")+" · "+Math.round(p.d)+" m");
      left.append(element("small","",e.wheels.join("  ")));
      const right = element("span","",e.duration.toFixed(3)+" s");
      right.append(element("small","",Math.round(p.v)+" km/h"));
      row.append(left,right);
      row.title = "Peak " + e.peak.toFixed(1) + " km/h · Go to " + clock(p.t);
      row.onclick = () => {
        camera.x = p.x;
        camera.y = p.y;
        camera.zoom = 14;
        focus = i;
        index = e.index;
        redraw();
      };
      e.row = row;
      container.append(row);
    });
  });
  $("eventCount").textContent = total;
}
function surface(name) {
  if (!name) return "Unknown";
  if (name === "RUMBLE_STRIP") return "Kerb";
  return name[0] + name.slice(1).toLowerCase().replaceAll("_"," ");
}
function sample() {
  const lap = laps[focus], p = lap.points[index];
  $("atTime").textContent = clock(p.t);
  $("active").className = "tag" + (focus ? " b" : "");
  $("active").textContent = letters[focus];
  $("distance").textContent = p.d.toFixed(1);
  $("speed").textContent = p.v.toFixed(1);
  $("wheels").replaceChildren();
  for (const name of wheelNames) {
    const w = p.wheels[name] || {};
    const row = element("tr"), limit = w.limit || "unknown";
    row.append(element("td","",name),
      element("td",!w.surface ? "unknown" : w.surface === "RUMBLE_STRIP" ? "kerb" : "",surface(w.surface)),
      element("td",limit,limit[0].toUpperCase()+limit.slice(1)));
    $("wheels").append(row);
  }
  $("accuracy").textContent = !lap.wheels ? "This recording has no wheel data." :
    !track.length ? "No calibrated white lines. Limits unknown." :
    "Limits estimated from tyre width and painted lines. Uncertainty allowance ±" + track.margin.toFixed(2) + " m.";
  const car = (lap.configuration || "").split("/").pop().replace(/\.pc$/,"") || lap.vehicle;
  $("trackName").textContent = lap.level.toLowerCase() === "gheo_interlagos" ? "Gheo Interlagos" : lap.level;
  $("trackMeta").textContent = (!track.road.length ? "Reference map missing" : !track.length ?
      "Road guide only · uncalibrated" : lap.clock === "wall" ? "MotionSim · wall time" :
      lap.vehicle + " · " + car + (p.gearbox ? " · "+p.gearbox : "") + (p.gear ? " · G"+p.gear : ""));
  for (const l of laps) for (const e of l.events) {
    e.row.classList.toggle("current",l===lap && e.index<=index && index<e.end);
  }
  let note = "Move across either view to inspect a sample.";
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
function drawLap(c,lap,i,coords,chart=false) {
  const width = chart ? 2 : Math.max(3,Math.min(6,camera.scale*.65));
  const parts = [];
  let prev=null, total=0;
  for (const p of lap.points) {
    const next = coords(p);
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
    const gate = lap.gate || lap.points[0];
    const dir = gate.dir || {x:lap.points[8]?.x-gate.x,y:lap.points[8]?.y-gate.y};
    const [x,y] = project(gate.x,gate.y);
    c.save(); c.translate(x,y); c.rotate(Math.atan2(dir.x,dir.y));
    const half = Math.max(10,17.5*camera.scale);
    line(c,[0,-half],[0,half],"#080b10",4);
    c.setLineDash([3,3]); line(c,[0,-half],[0,half],i?colors[i]:"#fff",2.5);
    c.restore();
    if (!i) {
      c.fillStyle="#fff"; c.fillText("S / F",x-10,y-half-6);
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
function chartPoint(p) {
  const {x,y,width,height} = chartArea;
  return getX(p) == null ? null : [x+getX(p)/distanceMax*width,y+height*(1-p.v/maxSpeed)];
}
function drawChart() {
  chartBase = buffer($("chart"));
  const {c,w,h} = chartBase;
  chartArea = {x:44,y:14,width:w-67,height:h-40};
  const {x,y,width,height} = chartArea;
  c.fillStyle="#a1adbb"; c.textAlign="right";
  for (let i=0;i<=4;i++) {
    const yp = y + height*i/4;
    line(c,[x,yp],[x+width,yp],"#2b323b");
    c.fillText(maxSpeed*(1-i/4),x-9,yp+4);
  }
  c.textAlign="center";
  const step = width>620 ? 500 : 1000;
  for (let d=0;d<=distanceMax;d+=step) {
    const xp=x+d/distanceMax*width;
    line(c,[xp,y],[xp,y+height],"#252b33");
    c.fillText(d,xp,y+height+17);
  }
  laps.forEach((lap,i)=>{
    if (!i && laps.length===1) {
      const grad=c.createLinearGradient(0,y,0,y+height);
      grad.addColorStop(0,"#ff764c45"); grad.addColorStop(1,"#ff764c02");
      c.fillStyle=grad; c.beginPath(); c.moveTo(x,y+height);
      for (const p of lap.points) c.lineTo(...chartPoint(p));
      c.lineTo(x+width,y+height); c.closePath(); c.fill();
    }
    drawLap(c,lap,i,chartPoint,true);
  });
}
function highlight() {
  if (!laps.length) return;
  const p=laps[focus].points[index];
  const m=restore($("map"),mapBase);
  const [x,y]=project(p.x,p.y);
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
  const c=restore($("chart"),chartBase), q=chartPoint(p);
  if (q) {
    line(c,[q[0],chartArea.y],[q[0],chartArea.y+chartArea.height],"#ffffffaa");
    circle(c,...q,5,"#fff"); circle(c,...q,3,colors[focus]);
  }
  sample();
}
function redraw() {
  if (!laps.length) return;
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
function inspect(event,chart) {
  if (!laps.length) return;
  const x=event.offsetX, y=event.offsetY;
  if (dragging && !chart) {
    camera.x=dragging.cx-(y-dragging.y)/camera.scale;
    camera.y=dragging.cy-(x-dragging.x)/camera.scale;
    drawMap(); highlight(); return;
  }
  let best=Infinity, pick=focus, ix=index;
  laps.forEach((lap,i)=>{
    lap.points.forEach((p,j)=>{
      const q=chart ? chartPoint(p) : project(p.x,p.y);
      if (!q) return;
      const d=(q[0]-x)**2+(q[1]-y)**2*(chart ? .002 : 1);
      if (d<best) { best=d; pick=i; ix=j; }
    });
  });
  if (!chart && best>32**2) return;
  focus=pick; index=ix;
  if (chart) {
    const p=laps[focus].points[index], [px,py]=project(p.x,p.y);
    if (px<8 || py<8 || px>mapBase.w-8 || py>mapBase.h-8) {
      camera.x=p.x; camera.y=p.y; drawMap();
    }
  }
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
$("map").onpointermove=e=>inspect(e,false);
$("chart").onpointermove=$("chart").onpointerdown=e=>inspect(e,true);
$("fit").onclick=fit;
$("in").onclick=()=>zoom(1.5);
$("out").onclick=()=>zoom(1/1.5);
$("threshold").onchange=()=>select(selection);
for (const id of ["lines","paving","target"]) $(id).onchange=redraw;
$("refresh").onclick=refresh;
new ResizeObserver(redraw).observe($("plot"));
new ResizeObserver(redraw).observe($("chart"));
refresh();
