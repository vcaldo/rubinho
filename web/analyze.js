"use strict";

const ids = new URLSearchParams(location.search).get("ids")?.split(",") || [];
const format = (v, digits=1) => Number.isFinite(v) ? v.toFixed(digits) : "—";
const signed = v => (v>0 ? "+" : "") + format(v,3);
const extra = [];
const shiftNeutralLimit = 0.6; // seconds in neutral between forward gears
let pinned=false, comparison, sections;
viewer.overlay=true;

function measurement(lap) {
  return (lap.clock==="wall" ? "Wall time" : "Simulation") + " · " + lap.finish;
}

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
  const seek=e=>{
    const row=canvas.id==="actions" ? actionRow(e.offsetY) : focus;
    inspect(e,!map,!map && canvas.id!=="chart",row);
  };
  canvas.onpointerdown=e=>{
    if (down) down(e);
    else seek(e);
    hold(true);
  };
  canvas.onpointermove=e=>{
    if (!pinned || e.buttons) seek(e);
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

// Keep zero visible against both the asphalt and the grass.
const scales={
  throttle:["#8faade","#26d4bb","#acff65"],
  brake:["#8faade","#ff6963","#ffe96b"],
  gLong:["#ff765d","#d6dcff","#35f7ae"]
};
const unavailableColor="#777e88";
function mapColor(mode,v) {
  if (!Number.isFinite(v)) return unavailableColor;
  const stops=scales[mode];
  const t=Math.max(0,Math.min(2,mode==="gLong" ? 1+v : v*2));
  const i=Math.min(1,Math.floor(t));
  const rgb=[1,3,5].map(k=>{
    const a=parseInt(stops[i].slice(k,k+2),16), b=parseInt(stops[i+1].slice(k,k+2),16);
    return Math.round(a+(b-a)*(t-i));
  });
  return "rgb("+rgb.join(",")+")";
}
viewer.color=(p,i)=>{
  const mode=$("paint").value;
  if (mode==="lap" || mode==="sections") return colors[i];
  if (mode==="speed") return speedColor(p.v);
  return mapColor(mode,p[mode]);
};
function paint() {
  const mode=$("paint").value;
  document.querySelector(".scale").hidden=mode!=="speed";
  const key=$("paintKey");
  key.replaceChildren();
  const bySection=mode==="sections";
  viewer.drawRoute=bySection ? c=>drawSections(c,sections) : null;
  viewer.trackMeta=bySection ? p=>sectionReading(sections,p.s) : null;
  $("map").setAttribute("aria-label",$("paint").selectedOptions[0].textContent+". Drag to pan and scroll to zoom.");
  if (bySection) {
    key.append("Groups won");
    laps.forEach((lap,i)=>{
      const count=sections.filter(s=>s.winner===i).length;
      const label=element("strong","",letters[i]+" · "+count);
      label.style.color=colors[i];
      label.title=lap.author;
      key.append(label);
    });
    if (sections.some(s=>s.tie)) key.append("White · Tie");
    if (sections.some(s=>!s.complete)) key.append("Gray · Unavailable");
  }
  if (scales[mode]) {
    const ramp=element("i","ramp");
    ramp.style.background="linear-gradient(90deg,"+scales[mode].join(",")+")";
    const missing=element("i","missing");
    missing.style.background=unavailableColor;
    key.append(mode==="gLong" ? "−1 g" : "0%",ramp,mode==="gLong" ? "+1 g" : "100%",missing,"Unavailable");
  }
  redraw();
}

$("paint").onchange=paint;

function swatch(i) {
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 32 6");
  svg.setAttribute("aria-hidden","true");
  svg.classList.add("dash");
  const path=document.createElementNS(svg.namespaceURI,"path");
  path.setAttribute("d","M1 3H31");
  if (i) path.setAttribute("stroke-dasharray",chartDashes[i].join(" "));
  svg.append(path);
  return svg;
}

function lapValue(i,tag="span") {
  const item=element(tag,"lapValue");
  item.style.color=colors[i];
  item.append(swatch(i),element("span"));
  return item;
}

function setupReadout(recordings) {
  const position=element("span");
  const values=recordings.map((lap,i)=>{
    const value=lapValue(i,comparison ? "button" : "span");
    if (comparison) {
      value.setAttribute("aria-pressed","false");
      value.setAttribute("aria-label","Highlight lap "+letters[i]+", "+lap.author);
      value.setAttribute("aria-describedby","lapSpeed"+i);
      value.lastChild.id="lapSpeed"+i;
      value.title="Highlight lap "+letters[i]+" on the map and charts";
      value.onclick=()=>{
        viewer.emphasis=viewer.emphasis===i ? null : i;
        values.forEach((v,j)=>v.setAttribute("aria-pressed",viewer.emphasis===j));
        redraw();
      };
    }
    return value;
  });
  $("readout").replaceChildren(position,...values);
  return {position,values};
}

const signalHints={
  throttle:"A rising line means more throttle. Compare how soon each driver returns to full throttle on exit.",
  brake:"The first rise marks brake application. Follow the taper to see how gradually the driver releases the brake.",
  parkingbrake:"Handbrake application in percent. Zero means released.",
  steeringInput:"The steering command before filtering or assistance. Negative values turn left, positive values turn right.",
  steeringApplied:"Steering after filtering and assistance. Compare with Driver input to see how the command changed.",
  steeringDeg:"Steering wheel rotation in degrees from center. Negative is left and positive is right.",
  gLong:"Positive means accelerating forward. Negative means slowing down, which can happen even with the brake released.",
  gLat:"Sideways acceleration in g. Right turns are positive and left turns are negative.",
  gVert:"Vertical load includes gravity. A level car at rest reads about +1 g. Look for spikes over bumps."
};

let activeTip;
function hideTip() {
  if (!activeTip) return;
  activeTip.hidden=true;
  activeTip=null;
}
document.addEventListener("keydown",e=>{if (e.key==="Escape") hideTip();});
document.addEventListener("pointerdown",e=>{
  if (activeTip && !activeTip.parentElement.contains(e.target)) hideTip();
});
window.addEventListener("scroll",hideTip,{passive:true});
window.addEventListener("resize",hideTip);

function chartHelp(key,name) {
  const wrap=element("span","chartHelp"), button=element("button","","?");
  const tip=element("span","chartTip",signalHints[key] ?? $("hint-"+key).textContent);
  tip.id="tip-"+key;
  tip.hidden=true;
  tip.setAttribute("role","tooltip");
  button.type="button";
  button.setAttribute("aria-label","About "+name);
  button.setAttribute("aria-describedby",tip.id);
  wrap.append(button,tip);
  const show=()=>{
    hideTip();
    activeTip=tip;
    tip.hidden=false;
    // The chart card clips overflow. Position the tip in the viewport instead.
    const r=button.getBoundingClientRect();
    const left=Math.min(r.left-12,document.documentElement.clientWidth-tip.offsetWidth-10);
    tip.style.left=Math.max(10,left)+"px";
    tip.style.top=(r.bottom+tip.offsetHeight+10<=innerHeight ? r.bottom : r.top-tip.offsetHeight)+"px";
  };
  wrap.onpointerenter=e=>{if (e.pointerType==="mouse") show();};
  wrap.onpointerleave=e=>{
    if (activeTip===tip && e.pointerType==="mouse" && !button.matches(":focus-visible")) hideTip();
  };
  button.onfocus=()=>{if (button.matches(":focus-visible")) show();};
  button.onblur=()=>{if (activeTip===tip) hideTip();};
  button.onclick=e=>{
    if (activeTip===tip && e.pointerType!=="mouse") hideTip();
    else show();
  };
  return wrap;
}

function helpByTitle(title,key,name) {
  const group=element("div","chartTitle");
  title.before(group);
  group.append(title,chartHelp(key,name));
}

// A color always identifies the same lap, even when several channels are enabled.
function signalRows(plot,visible) {
  if (!plot.rows) {
    const first=$(plot.id);
    plot.graph=first.parentElement;
    plot.graph.classList.add("byLap");
    plot.rows=plot.series.map((_,i)=>{
      const container=element("div","signalRow"), title=element("div","rowTitle");
      const canvas=i ? element("canvas") : first;
      const name=element("strong");
      const readings=laps.map((_,j)=>lapValue(j));
      title.append(name,...readings);
      container.append(title,canvas);
      plot.graph.append(container);
      if (i) navigate(canvas);
      return {container,title,name,readings,canvas};
    });
  }
  plot.rows.forEach((row,i)=>{
    const changed=row.signal!==visible[i];
    row.signal=visible[i];
    row.container.hidden=i>0 && !row.signal;
    row.title.hidden=!row.signal;
    if (changed) {
      row.name.textContent=row.signal?.name || "";
      if (row.signal) row.name.append(chartHelp(row.signal.key,row.signal.name));
    }
    row.canvas.setAttribute("aria-label",(row.signal?.name || plot.id)+" by distance");
  });
  return plot.rows.slice(0,Math.max(1,visible.length));
}

function compareSignals(matches,x) {
  for (const plot of plots) {
    if (!plot.rows || plot.graph.hidden) continue;
    for (const row of plot.rows) {
      if (!row.signal) continue;
      const c=restore(row.canvas,row.base);
      if (visibleX(x)) line(c,[x,12],[x,row.base.h-24],"#ffffffaa");
      const field=row.signal.field;
      matches.forEach((q,i)=>{
        const value=q?.[field];
        row.readings[i].lastChild.textContent=letters[i]+" "+signalText(field,value);
        if (!Number.isFinite(value)) return;
        const px=distanceX(q);
        if (!visibleX(px)) return;
        circle(c,px,row.y(value),4,"#0b0f15");
        circle(c,px,row.y(value),2.8,colors[i]);
      });
      const value=matches[focus]?.[field];
      if (visibleX(x) && Number.isFinite(value)) {
        circle(c,x,row.y(value),5,"white");
        circle(c,x,row.y(value),3.4,colors[focus]);
      }
    }
  }
}

function card(lap,i,status) {
  const box=element("article","card");
  box.style.setProperty("--lap",colors[i]);
  const link=element("a","lapLink");
  link.href="/laps/"+lap.id;
  link.append(swatch(i),element("span","",letters[i]+" · "+lap.author+" / "+lap.vehicle+" · #"+lap.id+"\u00a0↗"));
  const stats=element("div","lapStats");
  stats.append(element("strong","",clock(lap.time_s)),element("span","",measurement(lap)));
  const limits={clear:"No exit detected",exit:"Estimated track exit",unknown:"Limits unknown"};
  const speeds=element("div","speeds");
  for (const [label,v] of [["Min",lap.minimum],["Avg",lap.average],["Max",lap.top_speed_kmh]]) {
    const item=element("span","",label+" ");
    item.append(element("b","",format(v)));
    speeds.append(item);
  }
  speeds.append("km/h");
  box.append(link,stats,element("p","",lap.distance_m.toFixed(1)+" m · "+
    (lap.reason || limits[lap.validity]) + (lap.start ? " · " + lap.start : "")),speeds);
  if (status) {
    const badge=element("a","setupStatus "+status,{
      reference:"Reference setup",same:"Same car and setup",
      changed:"Different car or setup",unknown:"Insufficient setup data"
    }[status]);
    badge.href="#setups";
    box.append(badge);
  }
  if (lap.photo==="external" || lap.photo==="current") {
    const shot=element("a","lapShot");
    shot.href="/api/laps/"+lap.id+"/photo";
    shot.target="_blank";
    shot.rel="noopener";
    shot.title="Open full-size finish photo in a new tab";
    const image=element("img");
    const view=lap.photo==="current" ? "Driver view" : "Finish photo";
    image.alt=view+" · "+lap.vehicle+" · "+lap.author+" · #"+lap.id;
    image.decoding="async";
    image.onerror=()=>shot.remove();
    shot.append(image);
    box.append(shot);
    image.src=shot.href;
  }
  $("summary").append(box);
  $("inspectLap").add(new Option(letters[i],i));
  $("reference").add(new Option(letters[i]+" · "+lap.author+" · #"+lap.id,lap.id));
}

function chartPanel(name,id) {
  const heading=element("div","signalHeading");
  const toggle=element("input");
  toggle.type="checkbox";
  toggle.id="show-"+id;
  toggle.checked=true;
  toggle.setAttribute("aria-label","Show "+name);
  toggle.setAttribute("aria-controls",id);
  const output=element("output");
  const readings=laps.map((_,i)=>lapValue(i));
  output.append(...readings);
  const title=element("h2"), label=element("label","",name);
  label.htmlFor=toggle.id;
  title.append(label);
  heading.append(toggle,title,output);
  helpByTitle(title,id,name);
  const graph=element("div","graph"), canvas=element("canvas");
  canvas.id=id;
  canvas.setAttribute("aria-label",name);
  graph.append(canvas);
  $("split").before(heading,graph);
  toggle.onchange=()=>{graph.hidden=!toggle.checked; redraw();};
  return {canvas,graph,output,readings,id,heading};
}

function prepareGearChart({points,maxGap}) {
  // Keep the measured gear intact for sample inspection and corner statistics.
  let start=null;
  for (let i=0;i<points.length;i++) {
    const p=points[i], prev=points[i-1];
    p.chartGear=p.gear;
    if (!prev || p.t-prev.t>maxGap) {
      start=null;
      continue;
    }
    if (p.gear===0) {
      if (prev.gear>0) start=i;
      continue;
    }
    if (start!==null && p.gear>0 && p.gear!==points[start-1].gear &&
        p.t<=points[start].t+shiftNeutralLimit) {
      for (let j=start;j<i;j++) points[j].chartGear=points[start-1].gear;
    }
    start=null;
  }
}

function channel(name,id,series) {
  let min=0,max=0;
  for (const rows of series) for (const [,v] of rows) {
    if (Number.isFinite(v)) { min=Math.min(min,v); max=Math.max(max,v); }
  }
  // Use evenly spaced ticks around zero, even for small negative deltas.
  const target=(max-min || 1)/4;
  const step=Math.max(id==="delta" ? .0001 : 1,tickStep(target));
  const low=Math.floor(min/step), high=Math.ceil(max/step);
  const ticks=Array.from({length:Math.max(1,high-low)+1},(_,k)=>(low+k)*step);
  extra.push({...chartPanel(name,id),series,ticks});
}
viewer.charts=()=>{
  for (const plot of extra) {
    if (plot.graph.hidden) continue;
    const {ticks,id}=plot;
    plot.base=buffer(plot.canvas);
    if (id==="actions") {
      drawActions(plot,sections);
      continue;
    }
    const min=ticks[0],max=ticks.at(-1);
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
  viewer.readout.position.textContent=position;
  matches.forEach((q,i)=>{
    viewer.readout.values[i].lastChild.textContent=letters[i]+" "+(q ? format(q.v)+" km/h" : "—");
    if (!q || i===focus) return;
    circle(map,...project(q.x,q.y),4,colors[i]);
    const point=chartPoint(q);
    if (point && visibleX(point[0])) circle(chart,...point,3,colors[i]);
  });
  $("speedReading").style.color=colors[focus];
  if (comparison) compareSignals(matches,x);

  for (const plot of extra) {
    plot.output.hidden=plot.graph.hidden;
    if (plot.graph.hidden) continue;
    const c=restore(plot.canvas,plot.base);
    if (visibleX(x)) line(c,[x,12],[x,plot.base.h-24],"#ffffffaa");
    const k=p.s==null ? -1 : Math.floor(p.s/laps[0].section);
    matches.forEach((q,i)=>{
      if (plot.id==="actions") {
        plot.readings[i].lastChild.textContent=letters[i]+" "+(driverAction(q,plot.mode)?.name ?? "—");
        return;
      }
      const value=plot.id==="delta" ? signed(comparison.delta_s[i][k]) : format(q?.[plot.id==="rpmPlot"?"rpm":"chartGear"],0);
      plot.readings[i].lastChild.textContent=letters[i]+" "+value;
    });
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
  for (const label of labels) {
    const th=element("th");
    th.append(label);
    head.append(th);
  }
  grid.append(head); box.append(grid); panel.append(box); $("tables").append(panel);
  return (cells,changed=[])=>{
    const row=element("tr");
    for (const [i,cell] of cells.entries()) {
      const td=element("td");
      if (changed[i]) {
        td.className="different";
        td.textContent="≠ "+cell;
      } else if (cell instanceof Node) td.append(cell);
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
  if (!i || !Number.isFinite(v) || !Number.isFinite(base) ||
      laps[i].clock!==laps[0].clock || laps[i].start!==laps[0].start) return "—";
  const delta=v-base;
  return element(Math.abs(delta)>=.1?"strong":"span",delta<0?"gain":delta>0?"loss":"",signed(delta));
}
function setupComparison(setups) {
  const comparing=setups.length>1;
  const groups=[];
  const partsLists=setups.map(s=>s.parts && Object.keys(s.parts).length ? s.parts : null);
  const cosmetic=/(^|[\/_$-])(paint|skin|livery|colou?rs?)\d*($|[\/_-])/i;
  function group(title,sets,parts=false) {
    const keys=new Set(sets.flatMap(set=>Object.keys(set||{})));
    const rows=[];
    for (const key of keys) {
      if (comparing && cosmetic.test(key)) continue;
      const values=sets.map(set=>{
        if (!set) return null;
        // An omitted slot in a recorded parts list is empty. Tuning has no such default.
        if (!Object.hasOwn(set,key)) return parts ? "" : null;
        return set[key] ?? null;
      });
      if (!comparing && values[0]==null) continue;
      const changed=values.map(value=>value!=null && values[0]!=null && value!==values[0]);
      rows.push({key,values,changed,diff:changed.some(Boolean)});
    }
    rows.sort((a,b)=>b.diff-a.diff||a.key.localeCompare(b.key));
    if (rows.length) groups.push({title,rows});
  }
  group("Vehicles",setups.map(s=>comparing ? {Vehicle:s.vehicle||null} : {
    Vehicle:s.vehicle,Configuration:s.path||s.configuration,Name:s.name,Game:s.game,"Setup SHA-256":s.sha256
  }));
  group("Selected parts",partsLists,true);
  group("Effective tuning",setups.map(s=>s.tuning));
  if (!comparing) group("Saved overrides",setups.map(s=>s.overrides));
  const rows=groups.flatMap(group=>group.rows);
  const complete=setups.map((s,i)=>Boolean(s.vehicle && partsLists[i] && s.tuning));
  const status=complete.map((available,i)=>{
    if (!i) return "reference";
    if (rows.some(row=>row.changed[i])) return "changed";
    if (!complete[0] || !available) return "unknown";
    // Only one-sided gaps matter. A tuning key exclusive to C cannot affect A vs B.
    if (rows.some(({values})=>values[0]!==values[i])) return "unknown";
    return "same";
  });
  return {groups,status};
}

function tables(groups) {
  function lapLabel(i,label) {
    const name=element("span","",label);
    name.style.color=colors[i];
    return name;
  }
  const headers=()=>laps.map((l,i)=>lapLabel(i,letters[i]+" · "+l.author));
  const corners=table("Corner groups",["Turn","Lap","Time (s)","Δ vs A (s)","Entry","Apex est.","Exit","Min speed","Gear at min","Brake (m)","Power (m)"],
    "Speeds in km/h at group boundaries and near the strongest reference bend. Brake ≥10%, power ≥90% from minimum speed. Green gains time on A. Differences of 0.1 s or more appear in bold.",true);
  laps[0].corners.forEach((base,k)=>laps.forEach((lap,i)=>{
    const r=lap.corners[k];
    corners([go(r.name,i,r.slow),lapLabel(i,letters[i]),format(r.time,3),difference(i,r.time,base.time),
      format(r.entry),go(format(r.apex),i,r.apex_m),format(r.exit),format(r.minimum),r.gear,
      go(format(r.brake),i,r.brake),go(format(r.power),i,r.power)]);
  }));
  const sections=table("Section times",["Reference (m)",...headers()],"Seconds per section. Differences are relative to A.");
  laps[0].splits.forEach((v,k)=>{
    const start=k*laps[0].section;
    sections([go(start+"–"+Math.round(Math.min(start+laps[0].section,track.length)),0,start),
      ...laps.map((lap,i)=>{
        const cell=element("span","",format(lap.splits[k],4)+" ");
        if (i) cell.append(difference(i,lap.splits[k],v));
        return cell;
      })]);
  });
  if (laps.length>1) {
    const heading=element("h2","","Car and setup");
    heading.id="setups";
    $("tables").append(heading,element("p","","≠ marks differences from A. Changed rows appear first. Livery and colors are excluded. Unknown means the recording lacks that value."));
  }
  for (const {title,rows} of groups) {
    const count=rows.filter(row=>row.diff).length;
    const label=count ? title+" · "+count+" changed" : title;
    const add=table(label,["Field",...headers()],"",title==="Vehicles" || count>0);
    for (const {key,values,changed} of rows) {
      add([key,...values.map(v=>v==="" ? "Empty slot" : v??"Unknown")],[false,...changed]);
    }
  }
}

async function loadLap(id) {
  const lap=await request("/api/laps/"+id+"/analysis");
  // A photo can arrive after the server has cached the telemetry.
  const details=await request("/api/laps/"+id);
  lap.original=lap.events;
  lap.setup=details.setup;
  lap.photo=details.photo;
  return lap;
}

async function start() {
  if (!/^[1-9]\d{0,17}(,[1-9]\d{0,17}){0,3}$/.test(ids.join(",")) || new Set(ids).size!==ids.length) {
    return unavailable("Choose one to four different laps from the library.");
  }
  track=await request("/api/track?"+$("course").value);
  if (ids.length>1) comparison=await request("/api/compare?ids="+ids.join(","));
  const recordings=await Promise.all(ids.map(loadLap));
  const sameClock=recordings.every(l=>l.clock===recordings[0].clock);
  const sameStart=recordings.every(l=>l.start===recordings[0].start);
  const sameGate=recordings.every(l=>measurement(l)===measurement(recordings[0]));
  $("warning").hidden=sameClock && sameStart && sameGate;
  $("warning").textContent=[
    sameClock ? "" : "Wall and simulation clocks differ. Cross-clock deltas are unavailable.",
    sameStart ? "" : "Start types differ. Compare speeds and paths separately.",
    sameGate ? "" : "Finish lines differ. Compare corresponding sections by distance."
  ].filter(Boolean).join(" ");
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
  $("add").href="/?compare="+ids[0]+"&"+$("course").value;
  if (ids.length>1) {
    $("pageTitle").textContent="Lap comparison";
    document.querySelector(".tip").textContent="Select a speed below to highlight a lap. Tap a point to pin it.";
  }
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
  const setups=setupComparison(recordings.map(l=>l.setup||{}));
  recordings.forEach((lap,i)=>card(lap,i,comparison && setups.status[i]));
  viewer.readout=setupReadout(recordings);
  for (const option of [...$("paint").options].slice(2)) {
    if (!recordings.some(l=>l.points.some(p=>Number.isFinite(p[option.value])))) option.remove();
  }
  if (comparison && sameClock && sameStart) {
    sections=fastestSections(recordings,track.sections);
    $("paint").add(new Option("Fastest by section","sections"),1);
  }
  $("paint").value=sections ? "sections" : comparison ? "lap" : "speed";
  helpByTitle($("trackName"),"map","Track map");
  helpByTitle(document.querySelector(".speed h2"),"chart","Speed");
  recordingView={laps:recordings,focus:0,index:0,camera:null};
  showRecording();
  if (comparison?.delta_s.some((d,i)=>i && d.length>1)) {
    channel("Cumulative Δ vs A (s) · section start","delta",
      comparison.delta_s.map(series=>series.map((v,k)=>[Math.min(track.length,k*comparison.section),v,0])));
  }
  const actions=actionPanel();
  if (actions) extra.push(actions);
  laps.forEach(prepareGearChart);
  for (const [name,id,key] of [["Engine RPM","rpmPlot","rpm"],["Gear","gears","chartGear"]]) {
    if (laps.some(l=>l.points.some(p=>Number.isFinite(p[key])))) {
      channel(name,id,laps.map(l=>l.points.map(p=>[getX(p),p[key],p.t])));
    }
  }
  // Keep the shared dashboard panels after the primary charts in keyboard order too.
  for (const id of ["steering","pedals","forces"]) {
    const plot=plots.find(p=>p.id===id);
    const graph=$(id).parentElement, heading=graph.previousElementSibling;
    $("split").before(heading,graph);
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
    const title=heading.querySelector("h2");
    helpByTitle(title,id,title.textContent);
  }
  for (const canvas of document.querySelectorAll(".card:not(article) canvas")) navigate(canvas);
  if (comparison) {
    document.querySelector(".speed").classList.add("comparison");
    viewer.signalRows=signalRows;
  }
  $("events").addEventListener("click",event=>{
    if (!event.target.closest(".event")) return;
    jump(focus,index);
    $("plot").scrollIntoView({block:"center"});
  });
  tables(setups.groups);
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
