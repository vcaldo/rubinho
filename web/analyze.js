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
  if (viewer.span && x!=null && !visibleX(x)) centerCharts();
  highlight();
}
function centerCharts() {
  viewer.zoom=Number($("range").value);
  viewer.span=viewer.zoom===1 ? null : distanceMax/viewer.zoom;
  $("pan").hidden=!viewer.span;
  $("pan").max=distanceMax-(viewer.span||distanceMax);
  $("pan").value=(getX(laps[focus].points[index]) ?? 0)-viewer.span/2;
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
    const label=$("copy").querySelector("span");
    label.textContent="Link copied";
    setTimeout(()=>{label.textContent="Copy link";},2500);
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
  const link=element("a","lapLink");
  link.href="/laps/"+lap.id;
  const line=element("span","dash");
  line.setAttribute("aria-hidden","true");
  link.append(line,element("span","",letters[i]+" · "+lap.author+" / "+lap.vehicle+" · #"+lap.id+" ↗"));
  const stats=element("div","lapStats");
  stats.append(element("strong","",clock(lap.time_s)),element("span","",lap.clock==="wall"?"Wall time":"Simulation"));
  const limits={clear:"No exit detected",exit:"Estimated track exit",unknown:"Limits unknown"};
  const speeds=element("div","speeds");
  for (const [label,v] of [["Min",lap.minimum],["Avg",lap.average],["Max",lap.top_speed_kmh]]) {
    const item=element("span","",label+" ");
    item.append(element("b","",format(v)));
    speeds.append(item);
  }
  speeds.append("km/h");
  box.append(link,stats,element("p","",lap.distance_m.toFixed(1)+" m · "+limits[lap.validity]),speeds);
  $("summary").append(box);
  $("inspectLap").add(new Option(letters[i],i));
  $("reference").add(new Option(letters[i]+" · "+lap.author+" · #"+lap.id,lap.id));
}

function channel(name,id,series) {
  const heading=element("label","signalHeading");
  const toggle=element("input");
  toggle.type="checkbox";
  toggle.checked=true;
  toggle.setAttribute("aria-label","Show "+name);
  toggle.setAttribute("aria-controls",id);
  const output=element("output");
  heading.append(toggle,element("h2","",name),output);
  const graph=element("div","graph"), canvas=element("canvas");
  canvas.id=id;
  canvas.setAttribute("aria-label",name);
  graph.append(canvas);
  $("split").before(heading,graph);
  toggle.onchange=()=>{graph.hidden=!toggle.checked; redraw();};
  let min=0,max=0;
  for (const rows of series) for (const [,v] of rows) {
    if (Number.isFinite(v)) { min=Math.min(min,v); max=Math.max(max,v); }
  }
  // Use evenly spaced ticks around zero, even for small negative deltas.
  const target=(max-min || 1)/4;
  const step=Math.max(id==="delta" ? .0001 : 1,tickStep(target));
  const low=Math.floor(min/step), high=Math.ceil(max/step);
  const ticks=Array.from({length:Math.max(1,high-low)+1},(_,k)=>(low+k)*step);
  extra.push({canvas,graph,series,output,ticks,id});
}
viewer.charts=()=>{
  for (const plot of extra) {
    if (plot.graph.hidden) continue;
    const {ticks,id}=plot;
    const min=ticks[0],max=ticks.at(-1);
    plot.base=buffer(plot.canvas);
    const {c,h}=plot.base;
    const {x,width}=chartArea;
    const y=v=>12+(h-36)*(max-v)/(max-min);
    distanceGrid(c,12,h-36);
    c.textAlign="right";
    const digits=id==="delta" ? Math.max(2,-Math.floor(Math.log10(ticks[1]-min))) : 0;
    for (const v of ticks) {
      line(c,[x,y(v)],[x+width,y(v)],v===0?"#64717f":"#2b323b");
      c.fillText(format(v,digits),x-7,y(v)+3,x-10);
    }
    clipChart(c);
    plot.series.forEach((rows,i)=>{
      let prev=null;
      c.beginPath();
      for (const [d,v,t] of rows) {
        if (d==null || !Number.isFinite(v)) {prev=null; continue;}
        const px=axisX(d);
        if (!prev || (id!=="delta" && wrapsCircuit(prev.px,px)) || t-prev.t>laps[i].maxGap) c.moveTo(px,y(v));
        else {
          if (id==="gears") c.lineTo(px,y(prev.v));
          c.lineTo(px,y(v));
        }
        prev={px,v,t};
      }
      strokeSeries(c,i,colors[i]);
    });
  }
};
viewer.sample=(p,map,chart)=>{
  $("inspectLap").value=focus;
  $("active").style.setProperty("--current",colors[focus]);
  const x=distanceX(p);
  const matches=laps.map((l,i)=>i===focus ? p : l.points[nearest(l,p.s)]);
  const position=getX(p)==null ? "Off reference" : format(getX(p))+" m";
  $("readout").replaceChildren(element("span","",position));
  matches.forEach((q,i)=>{
    const value=element("span","",letters[i]+" "+(q ? format(q.v)+" km/h" : "—"));
    value.style.color=colors[i];
    $("readout").append(value);
    if (!q || i===focus) return;
    circle(map,...project(q.x,q.y),4,colors[i]);
    const point=chartPoint(q);
    if (point && visibleX(point[0])) circle(chart,...point,3,colors[i]);
  });
  $("speedReading").style.color=colors[focus];

  for (const plot of extra) {
    if (plot.graph.hidden) { plot.output.replaceChildren(); continue; }
    const c=restore(plot.canvas,plot.base);
    if (visibleX(x)) line(c,[x,12],[x,plot.base.h-24],"#ffffffaa");
    const k=p.s==null ? -1 : Math.floor(p.s/laps[0].section);
    plot.output.replaceChildren(...matches.map((q,i)=>{
      const value=plot.id==="delta" ? signed(comparison.delta_s[i][k]) : format(q?.[plot.id==="rpmPlot"?"rpm":"gear"],0);
      const item=element("span","",letters[i]+" "+value);
      item.style.color=colors[i];
      return item;
    }));
  }
};

function table(name,labels,note="",open=false) {
  const panel=element("details","card");
  panel.open=open;
  panel.append(element("summary","",name));
  if (note) panel.append(element("p","",note));
  const box=element("div","scroll"), grid=element("table"), head=element("tr");
  box.tabIndex=0;
  box.setAttribute("role","region");
  box.setAttribute("aria-label",name);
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
    if (![...keys].some(key=>sets.some(set=>Object.hasOwn(set,key) && set[key]!=null))) continue;
    const add=table(title,["Field",...headers],laps.length>1 ? "Differences appear first." : "",field==="vehicle");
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
    return unavailable("Choose one to four different laps from the library.");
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
  if (ids.length>1) $("pageTitle").textContent="Lap comparison";
  // Keep the sticky sample card within the telemetry row as the tables scroll up.
  const rail=element("div","sampleRail");
  const detail=document.querySelector(".detail");
  detail.before(rail);
  rail.append(detail);
  $("lab").hidden=false;
  $("readout").classList.toggle("multiple",ids.length>2);
  new ResizeObserver(()=>{
    $("lab").style.setProperty("--cursor-height",$("cursor").offsetHeight+"px");
  }).observe($("cursor"));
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
    show.setAttribute("aria-controls",plot.id);
    show.onchange=()=>{graph.hidden=!show.checked; redraw();};
    heading.prepend(show);
  }
  for (const canvas of document.querySelectorAll(".card:not(article) canvas")) navigate(canvas);
  $("events").addEventListener("click",event=>{
    if (!event.target.closest(".event")) return;
    jump(focus,index);
    $("plot").scrollIntoView({block:"center"});
  });
  tables();
  paint();
  message();
}
function unavailable(text) {
  $("lab").hidden=true;
  message(text);
  const back=element("a","btn accent","Back to library");
  back.href="/";
  $("message").append(back);
}
start().catch(e=>{ console.error(e); unavailable("Analysis unavailable. Check the recording links or retry shortly."); });
