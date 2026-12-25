"use strict";

// The distance transform, retained sample and camera belong to the speed chart and map.
let driverView = false, plottedLap;
const plots = [
  {id:"pedals", legend:"pedalSeries", series:[
    {key:"throttle", name:"Throttle", color:"#61dec1"},
    {key:"brake", name:"Brake", color:"#ff7977"},
    {key:"clutch", name:"Clutch", color:"#82baff"},
    {key:"parkingbrake", name:"Handbrake", color:"#f8ce72", off:true}
  ]},
  {id:"steering", legend:"steeringSeries", series:[
    {key:"steeringInput", name:"Driver input", color:"#8fceff", off:true},
    {key:"steeringApplied", name:"Applied", color:"#61dec1"},
    {key:"steeringDeg", name:"Steering wheel", color:"#c8a7ff", off:true}
  ]},
  {id:"forces", legend:"forceSeries", series:[
    {key:"gLong", name:"Longitudinal", color:"#61dec1"},
    {key:"gLat", name:"Lateral", color:"#c8a7ff"},
    {key:"gVert", name:"Vertical", color:"#f8ce72"}
  ]}
];

function setDriverView(on) {
  driverView=on;
  document.body.classList.toggle("withSignals",on);
  $("gearBox").hidden=!on && !liveMode;
  $("chart").tabIndex=on ? 0 : -1;
}

function stepSample(event) {
  if (!driverView || !["ArrowLeft","ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  const points=laps[focus].points;
  index=Math.max(0, Math.min(points.length-1,index+(event.key==="ArrowLeft" ? -1 : 1)));
  reveal(points[index]);
  highlight();
}

function updateSignals() {
  drawSignals();
  highlight();
}

$("chart").onkeydown=stepSample;
$("pedalMode").onchange=updateSignals;
const excludedSignal=document.currentScript?.dataset.exclude;
for (const plot of plots) {
  if (excludedSignal) plot.series=plot.series.filter(s=>s.key!==excludedSignal);
  const canvas=$(plot.id);
  canvas.tabIndex=0;
  canvas.onkeydown=stepSample;
  canvas.onpointermove=canvas.onpointerdown=e=>inspect(e,true,true);
  for (const s of plot.series) {
    const label=element("label");
    label.style.setProperty("--series",s.color);
    s.toggle=element("input");
    s.toggle.type=plot.id==="steering" ? "radio" : "checkbox";
    s.toggle.name=plot.id;
    s.toggle.checked=!s.off;
    s.toggle.onchange=updateSignals;
    s.value=element("output");
    s.value.id=s.key+"Reading";
    label.append(s.toggle,document.createTextNode(s.name),s.value);
    $(plot.legend).append(label);
  }
}

function signalText(field,value) {
  if (!Number.isFinite(value)) return "—";
  if (field.startsWith("g")) return (Math.abs(value)<.005 ? 0 : value).toFixed(2)+" g";
  if (field.startsWith("steering")) {
    const angle=field==="steeringDeg";
    const n=(Math.abs(value)*(angle ? 1 : 100)).toFixed(1);
    return n+(angle ? "°" : "%")+(Number(n)===0 ? "" : value<0 ? " L" : " R");
  }
  return Math.round(value*100)+"%";
}

function drawSignals() {
  plottedLap=laps[focus];
  const sources=viewer.overlay ? laps : [plottedLap];
  const raw=$("rawPedals");
  raw.disabled=!sources.some(l=>l.points.some(p=>plots[0].series.some(s=>Number.isFinite(p[s.key+"Input"]))));
  if (raw.disabled) $("pedalMode").value="";
  for (const plot of plots) {
    if (plot.graph?.hidden || $(plot.id).parentElement?.hidden) continue;
    const steering=plot.id==="steering", pedals=plot.id==="pedals";
    for (const s of plot.series) {
      s.field=s.key+(pedals ? $("pedalMode").value : "");
      s.toggle.disabled=!sources.some(l=>l.points.some(p=>Number.isFinite(p[s.field])));
    }
    if (steering && !plot.series.some(s=>s.toggle.checked && !s.toggle.disabled)) {
      const available=plot.series.find(s=>!s.toggle.disabled);
      if (available) available.toggle.checked=true;
    }
    const visible=plot.series.filter(s=>s.toggle.checked && !s.toggle.disabled);
    const angle=steering && visible[0]?.key==="steeringDeg";
    let max=1;
    if (!pedals) {
      const step=angle ? 30 : steering ? .25 : .5;
      max=step;
      for (const s of visible) for (const lap of sources) for (const p of lap.points) {
        if (Number.isFinite(p[s.field])) max=Math.max(max,Math.abs(p[s.field]));
      }
      max=Math.ceil(max/step)*step;
    }

    const rows=viewer.signalRows?.(plot,visible) || [plot];
    for (const row of rows) {
      const series=row.signal ? [row.signal] : visible;
      drawSignalRow(row,plot,series,sources,max,angle);
    }
  }
}

function drawSignalRow(row,plot,series,sources,max,angle) {
  row.base=buffer(row.canvas || $(plot.id));
  const {c,h}=row.base, {x,width}=chartArea;
  const top=12, height=h-36, min=plot.id==="pedals" ? 0 : -max;
  row.y=v=>top+height*(max-v)/(max-min);
  distanceGrid(c,top,height);
  c.textAlign="right";
  for (const v of [max,(max+min)/2,min]) {
    const y=row.y(v);
    line(c,[x,y],[x+width,y],v===0 ? "#64717f" : "#2b323b");
    const side=plot.id==="steering" && v!==0 ? (v<0 ? "L " : "R ") : "";
    const label=angle ? Math.abs(v)+"°" : plot.id==="forces" ? v+" g" : Math.round(Math.abs(v)*100)+"%";
    c.fillText(side+label,x-8,y+4, x-10);
  }
  if (!series.length) {
    c.textAlign="center";
    c.fillText(plot.series.every(s=>s.toggle.disabled) ? "Signals unavailable" : "Select a series",
      x+width/2,top+height*.35);
  }
  clipChart(c);
  sources.forEach((lap,i)=>{
    for (const s of series) drawSignal(c,row,s,lap,i);
  });
}

function drawSignal(c,plot,s,lap,i=0) {
  let prev=null, prevX;
  c.beginPath();
  for (const p of lap.points) {
    const x=distanceX(p), v=p[s.field];
    if (x==null || !Number.isFinite(v)) {
      prev=null;
      continue;
    }
    const y=plot.y(v);
    if (!prev || p.t-prev.t>lap.maxGap || wrapsCircuit(prevX,x)) c.moveTo(x,y);
    else c.lineTo(x,y);
    prev=p;
    prevX=x;
  }
  strokeSeries(c,i,plot.signal ? colors[i] : s.color);
}

function highlightSignals(p) {
  if (!viewer.overlay && plottedLap!==laps[focus]) drawSignals();
  const x=distanceX(p);
  for (const plot of plots) {
    if (plot.graph?.hidden || $(plot.id).parentElement?.hidden) continue;
    // Comparison rows share the matched samples with the public speed readout.
    if (plot.rows) continue;
    const c=restore($(plot.id),plot.base);
    if (visibleX(x)) line(c,[x,12],[x,plot.base.h-24],"#ffffffaa");
    for (const s of plot.series) {
      const value=p[s.field];
      s.value.textContent=s.toggle.disabled ? "Unavailable" : signalText(s.field,value);
      if (!visibleX(x) || !s.toggle.checked || !Number.isFinite(value)) continue;
      circle(c,x,plot.y(value),4,"#fff");
      circle(c,x,plot.y(value),2.6,s.color);
    }
  }
  $("speedReading").textContent=letters[focus]+" · "+p.v.toFixed(1)+" km/h · "+
    (x==null ? "—" : getX(p).toFixed(1)+" m");
  $("rpm").textContent=Number.isFinite(p.rpm) ? Math.round(p.rpm) : "—";
  $("yaw").textContent=Number.isFinite(p.yawRate) ? p.yawRate.toFixed(2)+" rad/s" : "—";
  for (const [id,value] of [["abs",p.absActive],["tc",p.tcsActive]]) {
    $(id).textContent=value===1 ? "Active" : value===0 ? "Inactive" : "Unavailable";
    $(id).classList.toggle("intervening",value===1);
  }
}
