"use strict";

// Feed the HTTP response into the actual canvas handlers. Keep the drawn coordinates
// so the test can distinguish a moving cursor from a change to the text alone.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const [lap, ai] = JSON.parse(fs.readFileSync(0,"utf8"));
const nodes = {};
function node() {
  const ctx = {
    scale(){}, resetTransform(){}, clearRect(){ this.markers=[]; }, drawImage(){},
    beginPath(){ this.path=[]; }, moveTo(x,y){ this.path.push(["move",x,y]); },
    lineTo(x,y){ this.path.push(["line",x,y]); }, stroke(){ this.strokePath=this.path; }, fillText(){},
    arc(x,y){ this.markers.push([x,y]); }, fill(){}, markers:[]
  };
  return {
    classList:{toggle(){}}, style:{setProperty(){}}, children:[],
    set id(id){ nodes[id]=this; },
    append(...items){ this.children.push(...items); },
    replaceChildren(){ this.children=[]; },
    getContext(){ return ctx; }, clientWidth:700, clientHeight:180
  };
}
global.document = {
  body:node(), createElement:node, createTextNode:text=>text,
  getElementById:id=>nodes[id]
};
for (const [,id] of fs.readFileSync("dashboard/index.html","utf8").matchAll(/ id="(\w+)"/g)) nodes[id]=node();
global.window = {devicePixelRatio:1};
global.ResizeObserver = class { observe(){} };
for (const name of ["leaderboard","viewer","app","signals"]) vm.runInThisContext(fs.readFileSync("dashboard/"+name+".js","utf8"));

laps=[{...lap,level:"gheo_interlagos",vehicle:"test-car",wheels:true,events:[]}];
track={length:0,road:[]};
aligned=false;
maxSpeed=100;
distanceMax=lap.points.at(-1).d;
camera={x:60,y:0,scale:1};
mapBase=buffer($("map"));
chartBase=buffer($("chart"));
chartArea={x:44,width:633,y:14,height:140};
$("pedalMode").value="Input";
setDriverView(true);
drawSignals();

// Hidden charts have zero-sized canvases and cannot be copied with drawImage.
$("pedals").parentElement={hidden:true};
plots[0].base=null;
updateSignals();
assert.equal(plots[0].base,null);
$("pedals").parentElement.hidden=false;
updateSignals();
assert.ok(plots[0].base);

const charts=["chart","pedals","steering","forces"];
for (const id of charts) {
  for (const i of [0,1,2]) {
    const p=lap.points[i], x=distanceX(p);
    $(id).onpointermove({offsetX:x,offsetY:110});
    assert.equal(index,i);
    assert.deepEqual($("map").getContext().markers[0],project(p.x,p.y));
    for (const name of charts) assert.equal($(name).getContext().strokePath[0][1],x);
    assert.equal($("gear").textContent,p.gear);
    assert.equal($("rpm").textContent,[5100,0,"—"][i]);
    assert.equal($("abs").textContent,["Active","Inactive","Unavailable"][i]);
    assert.equal($("tc").textContent,"Inactive");
    assert.equal($("brakeReading").textContent,["30%","0%","—"][i]);
    assert.equal($("steeringInputReading").textContent,["40.0% L","0.0%","—"][i]);
    assert.equal($("gLongReading").textContent,["-0.70 g","0.00 g","—"][i]);
  }
}

$("forces").onkeydown({key:"ArrowRight",preventDefault(){}});
assert.equal(index,3);
const [offsetX,offsetY]=project(lap.points[0].x,lap.points[0].y);
$("map").onpointermove({offsetX,offsetY});
assert.equal(index,0);
assert.equal($("clutchReading").textContent,"0%");
$("pedalMode").value="";
$("pedalMode").onchange();
assert.equal($("clutchReading").textContent,"100%");
assert.equal($("steeringDegReading").textContent,"54.0° L");
const steering=plots[1];
steering.series[1].toggle.checked=false;
steering.series[2].toggle.checked=true;
steering.series[2].toggle.onchange();
assert.ok(steering.y(-54)>steering.y(0));
assert.ok(steering.y(54)<steering.y(0));
assert.equal(signalText("steeringDeg",54),"54.0° R");

// A missing channel and a time gap each require a new subpath.
const forces=plots[2];
drawSignal(forces.base.c,forces,forces.series[0],laps[0]);
assert.deepEqual(forces.base.c.path.map(p=>p[0]),["move","line","move","move","line"]);
for (const p of lap.points) delete p.gLat;
forces.series[0].toggle.checked=false;
forces.series[0].toggle.onchange();
assert.equal($("gLatReading").textContent,"Unavailable");
assert.equal(forces.series[1].toggle.disabled,true);
assert.equal($("forces").getContext().markers.length,2);
aligned=true;
distanceMax=100;
$("pedals").onpointerdown({offsetX:distanceX(lap.points[1]),offsetY:12});
assert.equal(index,1);
assert.equal($("chart").getContext().markers[0][0],distanceX(lap.points[1]));
assert.equal($("forces").getContext().markers[0][0],distanceX(lap.points[1]));

laps.push({...laps[0],...ai});
focus=1;
$("pedalMode").value="Input";
highlight();
assert.equal($("pedalMode").value,"");
assert.equal($("rawPedals").disabled,true);
assert.equal($("steeringInputReading").textContent,"Unavailable");
assert.equal($("brakeReading").textContent,"0%");
const tyreCells=$("wheels").children[0].children;
assert.deepEqual(tyreCells.slice(1,4).map(cell=>cell.textContent),["0.0","0.0","0"]);
index=2;
highlight();
assert.deepEqual($("wheels").children[0].children.slice(1,3).map(cell=>cell.textContent),["—","—"]);
setDriverView(false);
assert.equal($("gearBox").hidden,true);

// Zoom must not turn a continuous run into gaps or draw offscreen markers on labels.
viewer.zoom=16;
viewer.span=distanceMax/viewer.zoom;
viewer.start=20;
const series={driverTelemetry:true,maxGap:.15,points:[
  {s:20,t:0,v:50}, {s:20.001,t:.02,v:50}, {s:25,t:.04,v:53},
  {s:26,t:1,v:52}, {s:null,t:1.02,v:51}, {s:99,t:1.04,v:50}, {s:1,t:1.06,v:49}
]};
drawLap(chartBase.c,series,0,chartPoint,true);
assert.deepEqual(chartBase.c.strokePath.map(p=>p[0]),["move","line","line","move","move","move"]);
assert.equal(visibleX(axisX(19.99)),false);
assert.equal(visibleX(axisX(20)),true);
assert.equal(visibleX(axisX(26.26)),false);
assert.equal(visibleX(null),false);

// The same pedal must identify different laps without changing its sample path.
const throttle=plots[0].series[0];
const pedalRow={signal:throttle,y:plots[0].y};
const strokes=[];
const pen=node().getContext();
pen.setLineDash=pattern=>{pen.dashes=pattern;};
pen.stroke=()=>strokes.push({path:pen.path,color:pen.strokeStyle,alpha:pen.globalAlpha,dashes:pen.dashes});
viewer.overlay=true;
drawSignal(pen,pedalRow,throttle,lap,0);
const reference=strokes.at(-1);
assert.equal(reference.color,colors[0]);
for (const i of [1,2,3]) {
  drawSignal(pen,pedalRow,throttle,lap,i);
  assert.deepEqual(strokes.at(-1).path,reference.path);
  assert.equal(strokes.at(-1).color,colors[i]);
  assert.deepEqual(strokes.at(-1).dashes,chartDashes[i]);
  assert.equal(pen.globalAlpha,1);
  assert.deepEqual(pen.dashes,[]);
}
viewer.emphasis=1;
drawSignal(pen,pedalRow,throttle,lap,0);
assert.ok(strokes.at(-1).alpha<1);
drawSignal(pen,pedalRow,throttle,lap,1);
assert.equal(strokes.at(-1).alpha,1);
assert.deepEqual(strokes.at(-1).path,reference.path);
viewer.emphasis=null;
viewer.overlay=false;
drawSignal(pen,plots[0],throttle,lap);
assert.equal(strokes.at(-1).color,throttle.color);

// A transiently hidden plot must not replace a usable canvas with a zero-size copy.
const beforeResize=mapBase;
$("map").clientHeight=0;
redraw();
assert.equal(mapBase,beforeResize);
