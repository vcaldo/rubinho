"use strict";

const ids = new URLSearchParams(location.search).get("ids")?.split(",") || [];
const format = (v, digits=1) => Number.isFinite(v) ? v.toFixed(digits) : "—";
const signed = v => (v>0 ? "+" : "") + format(v,3);
const extra = [];
let pinned=false, comparison;
viewer.overlay=true;

function hold(on) {
  pinned=on;
  $("pin").textContent=on ? "Unpin" : "Pin";
  $("pin").setAttribute("aria-pressed",on);
}
function jump(i,j) {
  if (j<0) return;
  focus=i;
  index=Math.max(0,Math.min(laps[i].points.length-1,j));
  message();
  hold(true);
  const selected=laps[i].points[index];
  reveal(selected);
  const x=distanceX(selected);
  if (viewer.span && x!=null && (x<chartArea.x || x>chartArea.x+chartArea.width)) centerCharts();
  highlight();
}
function centerCharts() {
  viewer.zoom=Number($("range").value);
  viewer.span=viewer.zoom===1 ? null : distanceMax/viewer.zoom;
  $("pan").hidden=!viewer.span;
  $("pan").max=Math.ceil(distanceMax-(viewer.span||distanceMax));
  $("pan").value=getX(laps[focus].points[index])-viewer.span/2;
  $("pan").oninput();
}
$("range").onchange=centerCharts;
$("pan").oninput=()=>{
  viewer.start=Number($("pan").value);
  drawChart();
  highlight();
};
function nearest(lap,s) {
  let best=Infinity, answer=-1;
  if (s==null) return answer;
  lap.points.forEach((p,j)=>{
    if (p.s==null) return;
    const d=Math.abs(p.s-s);
    if (d<best) { best=d; answer=j; }
  });
  return best<5 ? answer : -1;
}
function navigate(canvas) {
  const map=canvas.id==="map";
  canvas.tabIndex=0;
  canvas.onkeydown=e=>{
    if (e.key==="Escape") hold(false);
    if (!["ArrowLeft","ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    jump(focus,index+(e.key==="ArrowLeft" ? -1 : 1));
  };
  const down=canvas.onpointerdown;
  canvas.onpointerdown=e=>{
    if (down) down(e);
    else inspect(e,true,true);
    hold(true);
  };
  canvas.onpointermove=e=>{
    if (!pinned || e.buttons) inspect(e,!map,!map && canvas.id!=="chart");
  };
}
$("pin").onclick=()=>hold(!pinned);
$("prev").onclick=()=>jump(focus,index-1);
$("next").onclick=()=>jump(focus,index+1);
$("copy").onclick=async()=>{
  try {
    await navigator.clipboard.writeText(location.href);
    $("copy").textContent="Link copied";
  } catch { message("Copy this page’s address to share."); }
};
$("reference").onchange=()=>{
  const id=$("reference").value;
  location.assign("/analyze?ids="+[id,...ids.filter(k=>k!==id)].join(","));
};
$("threshold").onchange=()=>{
  for (const lap of laps) {
    const exits=lap.exits[$("threshold").value];
    lap.events=exits ? lap.original.filter(e=>e.kind==="kerb").concat(exits).sort((a,b)=>a.index-b.index) : lap.original;
  }
  events();
  highlight();
};

viewer.color=(p,i)=>{
  const mode=$("paint").value;
  if (mode==="lap") return colors[i];
  if (mode==="speed") return speedColor(p.v);
  const v=p[mode];
  if (!Number.isFinite(v)) return "#59616c";
  const hue=mode==="brake" || v<0 ? 6 : 152;
  return "hsl("+hue+" 86% "+(22+38*Math.min(1,Math.abs(v)))+"%)";
};
function paint() {
  const mode=$("paint").value;
  document.querySelector(".scale").hidden=mode!=="speed";
  $("paintKey").textContent=mode==="gLong" ? "Red −1 g · Green +1 g · Gray unavailable" :
    ["brake","throttle"].includes(mode) ? "Dark 0% · Bright 100% · Gray unavailable" : "";
  redraw();
}
$("paint").onchange=paint;

function card(lap,i) {
  const box=element("article","card");
  box.style.setProperty("--lap",colors[i]);
  const link=element("a","",letters[i]+" · "+lap.author+" / "+lap.vehicle+" ↗");
  link.href="/laps/"+lap.id;
  const line=element("canvas");
  line.width=42; line.height=14;
  line.style.position="static";
  line.style.width="42px";
  line.style.height="14px";
  line.style.display="inline";
  const c=line.getContext("2d");
  if (i) c.setLineDash([4*i,4]);
  c.strokeStyle=colors[i]; c.lineWidth=3;
  c.beginPath(); c.moveTo(0,9); c.lineTo(39,9); c.stroke();
  const stats=element("p");
  stats.append(element("strong","",clock(lap.time_s)),lap.clock==="wall"?"Wall time":"Simulation");
  const limits={clear:"No exit detected",exit:"Estimated track exit",unknown:"Limits unknown"};
  box.append(line,link,stats,element("p","muted",lap.distance_m.toFixed(1)+" m · "+limits[lap.validity]),
    element("b","",format(lap.minimum)+" min / "+format(lap.average)+" avg / "+format(lap.top_speed_kmh)+" max km/h"));
  $("summary").append(box);
  $("inspectLap").add(new Option(letters[i],i));
  $("reference").add(new Option(letters[i]+" · "+lap.author,lap.id));
}

function channel(name,id,series) {
  const heading=element("label","signalHeading");
  const toggle=element("input");
  toggle.type="checkbox";
  toggle.checked=true;
  const output=element("output");
  heading.append(toggle,element("h2","",name),output);
  const graph=element("div","graph"), canvas=element("canvas");
  canvas.id=id;
  canvas.setAttribute("aria-label",name);
  graph.append(canvas);
  $("split").before(heading,graph);
  toggle.onchange=()=>{graph.hidden=!toggle.checked; redraw();};
  let min=0,max=1;
  for (const rows of series) for (const [,v] of rows) {
    if (Number.isFinite(v)) { min=Math.min(min,v); max=Math.max(max,v); }
  }
  extra.push({canvas,graph,series,output,min,max,id});
}
viewer.charts=()=>{
  for (const plot of extra) {
    if (plot.graph.hidden) continue;
    const {min,max,id}=plot;
    plot.base=buffer(plot.canvas);
    const {c,h}=plot.base;
    const {x,width}=chartArea;
    const y=v=>12+(h-36)*(max-v)/(max-min);
    distanceGrid(c,12,h-36);
    c.textAlign="right";
    for (const v of new Set([min,0,max])) {
      line(c,[x,y(v)],[x+width,y(v)],v===0?"#64717f":"#2b323b");
      c.fillText(format(v,id==="delta"?2:0),x-7,y(v)+3);
    }
    clipChart(c);
    plot.series.forEach((rows,i)=>{
      let prev=null;
      c.beginPath();
      for (const [d,v,t] of rows) {
        if (d==null || !Number.isFinite(v)) {prev=null; continue;}
        const px=axisX(d);
        if (!prev || Math.abs(d-prev.d)>distanceMax/2 || t-prev.t>laps[i].maxGap) c.moveTo(px,y(v));
        else {
          if (id==="gears") c.lineTo(px,y(prev.v));
          c.lineTo(px,y(v));
        }
        prev={d,v,t};
      }
      c.lineWidth=1.6; c.strokeStyle=colors[i]; c.stroke();
    });
  }
};
viewer.sample=(p,map,chart)=>{
  $("inspectLap").value=focus;
  $("active").style.setProperty("--current",colors[focus]);
  const x=distanceX(p);
  const matches=laps.map((l,i)=>i===focus ? p : l.points[nearest(l,p.s)]);
  $("readout").textContent=(getX(p)==null ? "Off reference" : format(getX(p))+" m")+" · "+
    matches.map((q,i)=>{
      if (!q) return letters[i]+" —";
      if (i!==focus) {
        circle(map,...project(q.x,q.y),4,colors[i]);
        circle(chart,...chartPoint(q),3,colors[i]);
      }
      return letters[i]+" "+format(q.v)+" km/h";
    }).join(" · ");

  for (const plot of extra) {
    if (plot.graph.hidden) continue;
    const c=restore(plot.canvas,plot.base);
    if (x!=null) line(c,[x,12],[x,plot.base.h-24],"#ffffffaa");
    const k=p.s==null ? -1 : Math.floor(p.s/laps[0].section);
    plot.output.textContent=matches.map((q,i)=>{
      const value=plot.id==="delta" ? signed(comparison.delta_s[i][k]) : format(q?.[plot.id==="rpmPlot"?"rpm":"gear"],0);
      return letters[i]+" "+value;
    }).join("  ·  ");
  }
};

function table(name,labels,note="",open=false) {
  const panel=element("details","card");
  panel.open=open;
  panel.append(element("summary","",name));
  if (note) panel.append(element("p","",note));
  const box=element("div","scroll"), grid=element("table"), head=element("tr");
  for (const label of labels) head.append(element("th","",label));
  grid.append(head); box.append(grid); panel.append(box); $("tables").append(panel);
  return (cells,different=false)=>{
    const row=element("tr",different?"different":"");
    for (const cell of cells) {
      const td=element("td");
      if (cell instanceof Node) td.append(cell);
      else td.textContent=cell??"—";
      row.append(td);
    }
    grid.append(row);
  };
}
function go(label,i,s) {
  if (s==null) return label;
  const button=element("button","",label);
  button.onclick=()=>{
    const j=nearest(laps[i],s);
    if (j<0) return message("No nearby sample.");
    message();
    jump(i,j);
    camera.x=laps[i].points[j].x;
    camera.y=laps[i].points[j].y;
    camera.zoom=3;
    redraw();
    $("plot").scrollIntoView({block:"center"});
  };
  return button;
}
function difference(i,v,base) {
  if (!i || !Number.isFinite(v) || !Number.isFinite(base) || laps[i].clock!==laps[0].clock) return "—";
  const delta=v-base;
  return element(Math.abs(delta)>=.1?"strong":"span",delta<0?"gain":delta>0?"loss":"",signed(delta));
}
function tables() {
  const headers=laps.map((l,i)=>letters[i]+" · "+l.author);
  const corners=table("Corner groups",["Turn","Lap","Time (s)","Δ vs A (s)","Entry","Apex est.","Exit","Min speed","Gear at min","Brake (m)","Power (m)"],
    "Speeds in km/h at group boundaries and near the strongest reference bend. Brake ≥10%, power ≥90% from minimum speed. Green gains time on A. Differences of 0.1 s or more appear in bold.",true);
  laps[0].corners.forEach((base,k)=>laps.forEach((lap,i)=>{
    const r=lap.corners[k];
    corners([go(r.name,i,r.slow),letters[i],format(r.time,3),difference(i,r.time,base.time),
      format(r.entry),go(format(r.apex),i,r.apex_m),format(r.exit),format(r.minimum),r.gear,
      go(format(r.brake),i,r.brake),go(format(r.power),i,r.power)]);
  }));
  const sections=table("Section times",["Reference (m)",...headers],"Seconds per section. Differences are relative to A.");
  laps[0].splits.forEach((v,k)=>{
    const start=k*laps[0].section;
    sections([go(start+"–"+Math.round(Math.min(start+laps[0].section,track.length)),0,start),
      ...laps.map((lap,i)=>{
        const cell=element("span","",format(lap.splits[k],4)+" ");
        if (i) cell.append(difference(i,lap.splits[k],v));
        return cell;
      })]);
  });
  for (const [title,field] of [["Vehicles","vehicle"],["Selected parts","parts"],["Effective tuning","tuning"],["Saved overrides","overrides"]]) {
    const sets=laps.map(l=>field==="vehicle" ? {Vehicle:l.setup.vehicle,Configuration:l.setup.path||l.setup.configuration,
      Name:l.setup.name,Game:l.setup.game,"Setup SHA-256":l.setup.sha256} : l.setup[field]||{});
    const keys=new Set(sets.flatMap(s=>Object.keys(s)));
    if (!keys.size) continue;
    const add=table(title,["Field",...headers],"Differences appear first.",field==="vehicle");
    const rows=[...keys].map(key=>{
      const values=sets.map(s=>Object.hasOwn(s,key)?s[key]:null);
      return {key,values,diff:new Set(values).size>1};
    });
    for (const {key,values,diff} of rows.sort((a,b)=>b.diff-a.diff||a.key.localeCompare(b.key))) {
      if (values.some(v=>v!=null)) add([key,...values.map(v=>v===""?"Empty slot":v)],diff);
    }
  }
}

async function start() {
  if (!/^[1-9]\d{0,17}(,[1-9]\d{0,17}){0,3}$/.test(ids.join(",")) || new Set(ids).size!==ids.length) {
    return message("Choose one to four different laps from the library.");
  }
  track=await request("/api/track");
  if (ids.length>1) comparison=await request("/api/compare?ids="+ids.join(","));
  const recordings=await Promise.all(ids.map(async id=>{
    const lap=await request("/api/laps/"+id+"/analysis");
    lap.original=lap.events;
    lap.setup=(await request("/api/laps/"+id)).setup;
    return lap;
  }));
  $("warning").hidden=recordings.every(l=>l.clock===recordings[0].clock);
  $("referenceLabel").hidden=$("inspectLap").hidden=ids.length===1;
  $("inspectLap").onchange=()=>{
    const i=Number($("inspectLap").value);
    const j=nearest(laps[i],laps[focus].points[index].s);
    if (j>=0) jump(i,j);
    else {
      $("inspectLap").value=focus;
      message("No nearby sample for that lap.");
    }
  };
  $("add").href="/?compare="+ids[0];
  $("lab").hidden=false;
  document.title=recordings.map(l=>l.author).join(" vs ")+" · Rubinho";
  recordings.forEach(card);
  for (const option of [...$("paint").options].slice(2)) {
    if (!recordings.some(l=>l.points.some(p=>Number.isFinite(p[option.value])))) option.remove();
  }
  $("paint").value=ids.length===1?"speed":"lap";
  recordingView={laps:recordings,focus:0,index:0,camera:null};
  showRecording();
  if (comparison?.delta_s.some((d,i)=>i && d.length>1)) {
    channel("Cumulative Δ vs A (s) · section start","delta",
      comparison.delta_s.map(series=>series.map((v,k)=>[Math.min(track.length,k*comparison.section),v,0])));
  }
  for (const [name,id,key] of [["Gear","gears","gear"],["Engine RPM","rpmPlot","rpm"]]) {
    if (laps.some(l=>l.points.some(p=>Number.isFinite(p[key])))) {
      channel(name,id,laps.map(l=>l.points.map(p=>[getX(p),p[key],p.t])));
    }
  }
  for (const plot of plots) {
    const graph=$(plot.id).parentElement, heading=graph.previousElementSibling;
    if (!laps.some(l=>l.points.some(p=>plot.series.some(s=>Number.isFinite(p[s.key]) ||
        (plot.id==="pedals" && Number.isFinite(p[s.key+"Input"])))))) {
      heading.hidden=graph.hidden=true;
      continue;
    }
    const show=element("input");
    show.type="checkbox";
    show.checked=true;
    show.setAttribute("aria-label","Show "+plot.id);
    show.onchange=()=>{graph.hidden=!show.checked; redraw();};
    heading.prepend(show);
  }
  for (const canvas of document.querySelectorAll(".card:not(article) canvas")) navigate(canvas);
  $("events").addEventListener("click",()=>hold(true));
  tables();
  paint();
  message();
}
start().catch(e=>{ console.error(e); message("Analysis unavailable. Check the recording links or retry shortly."); });
