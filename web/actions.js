"use strict";

const actionStates={
  full:{name:"Full throttle",color:"#39d6a4"},
  partial:{name:"Partial throttle",color:"#47bdfa"},
  coast:{name:"Coast",color:"#b499ff"},
  brake:{name:"Brake",color:"#ff596e"},
  clutch:{name:"Clutch",color:"#f6c454"},
  handbrake:{name:"Handbrake",color:"#ff944c"}
};
const actionTop=27, actionHeight=40; // CSS pixels

function driverAction(p,mode) {
  const throttle=p?.["throttle"+mode], brake=p?.["brake"+mode];
  if (!Number.isFinite(throttle) || !Number.isFinite(brake)) return null;
  // Braking takes priority during downshifts. Ignore the first 2% of pedal travel.
  if (p["parkingbrake"+mode]>=.02) return actionStates.handbrake;
  if (brake>=.02) return actionStates.brake;
  if (p["clutch"+mode]>=.5) return actionStates.clutch;
  if (throttle>=.98) return actionStates.full;
  return throttle>=.02 ? actionStates.partial : actionStates.coast;
}

function actionRow(y) {
  return Math.max(0,Math.min(laps.length-1,Math.floor((y-actionTop)/actionHeight)));
}

function actionPanel() {
  const available=mode=>laps.some(l=>l.points.some(p=>driverAction(p,mode)));
  if (!available("")) {
    if (!available("Input")) return null;
    $("pedalMode").value="Input";
  }
  const plot=chartPanel("Driver actions","actions",$("pedalMode").parentElement);
  plot.canvas.style.height=(actionTop+actionHeight*laps.length+24)+"px";
  plot.legend=element("div","actionKey");
  plot.graph.append(plot.legend);
  plot.source=element("small");
  plot.heading.querySelector("h2").append(" ",plot.source);
  // Both the pedal traces and the action strips depend on this selector.
  $("pedalMode").onchange=()=>{drawChart(); highlight();};
  return plot;
}

// Merge runs before rasterizing. Drawing one rectangle per sample leaves
// translucent seams and obscures short pedal changes at full-lap scale.
function actionRuns(lap,mode) {
  const runs=[];
  let prev=null, run=null;
  for (const p of lap.points) {
    const state=driverAction(p,mode), d=getX(p);
    if (!state || d==null) { prev=run=null; continue; }
    if (!prev || p.t-prev.t>lap.maxGap || d<prev.d) {
      run={state,start:d,end:d};
      runs.push(run);
    } else if (run.state!==state) {
      run.end=(prev.d+d)/2;
      run={state,start:run.end,end:d};
      runs.push(run);
    } else run.end=d;
    prev={d,t:p.t};
  }
  return runs;
}

function drawActions(plot,groups) {
  const {c,h}=plot.base, {x,width}=chartArea;
  const mode=$("pedalMode").value;
  if (mode!==plot.mode) {
    plot.mode=mode;
    plot.source.textContent=mode ? "Driver input" : "Applied";
    plot.runs=laps.map(l=>actionRuns(l,mode));
    const used=new Set(plot.runs.flat().map(r=>r.state));
    plot.legend.replaceChildren();
    for (const state of Object.values(actionStates)) {
      if (!used.has(state)) continue;
      const item=element("span","",state.name);
      item.style.setProperty("--state",state.color);
      plot.legend.append(item);
    }
  }
  const height=h-actionTop-24;
  distanceGrid(c,actionTop,height);
  c.font="bold 13px Segoe UI, sans-serif";
  c.textAlign="right";
  laps.forEach((_,i)=>{
    c.fillStyle=colors[i];
    c.fillText(letters[i],x-12,actionTop+actionHeight*(i+.5)+5);
  });
  clipChart(c);
  c.font="600 11px Segoe UI, sans-serif";
  c.textAlign="center";
  if (aligned) {
    for (const g of groups ?? laps[0].corners) {
      const left=Math.max(x,axisX(g.start)), right=Math.min(x+width,axisX(g.end));
      if (right<=left) continue;
      const color=colors[g.winner] ?? "#a9b5c5";
      c.fillStyle=color+"18";
      c.fillRect(left,actionTop,right-left,height);
      line(c,[left,actionTop-4],[left,h-24],color+"77");
      const turn=g.name.split(" ")[0];
      if (right-left>=c.measureText(turn).width+3) {
        c.fillStyle=color;
        c.fillText(turn,(left+right)/2,actionTop-9);
      }
    }
  }
  plot.runs.forEach((runs,i)=>{
    const top=actionTop+i*actionHeight;
    c.globalAlpha=lapOpacity(i);
    if (!runs.length) {
      c.fillStyle="#bbc8d8";
      c.fillText("Pedals unavailable",x+width/2,top+actionHeight/2+4);
    }
    for (const {start,end,state} of runs) {
      const left=axisX(start), right=axisX(end);
      if (right<=x || left>=x+width || right<=left) continue;
      c.fillStyle=state.color;
      c.fillRect(left,top+7,right-left,actionHeight-14);
    }
    c.globalAlpha=1;
  });
}
