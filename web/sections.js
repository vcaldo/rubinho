"use strict";

// Use the same centre line as Track.locate, including the closing segment.
// Split it at the timed gates so the colours never depend on the driven line.
function fastestSections(recordings,rows) {
  const sections=recordings[0].corners.map(({name,start,end},k)=>{
    // Match the millisecond precision shown in the corner table.
    const times=recordings.map(l=>{
      const t=l.corners[k].time;
      return Number.isFinite(t) ? Number(t.toFixed(3)) : null;
    });
    const complete=times.every(Number.isFinite);
    const [best,second]=complete ? times.slice().sort((a,b)=>a-b) : [];
    const tie=complete && best===second;
    const winner=complete && !tie ? times.indexOf(best) : null;
    return {name,start,end,times,complete,tie,winner,margin:complete ? second-best : null,path:[]};
  });
  const centers=rows.map(([x,y,u,v])=>[(x+u)/2,(y+v)/2]);
  let k=0, distance=0;
  for (let j=0;j<centers.length;j++) {
    const a=centers[j], b=centers[(j+1)%centers.length];
    sections[k].path.push(a);
    const dx=b[0]-a[0], dy=b[1]-a[1], length=Math.hypot(dx,dy);
    if (k+1<sections.length && distance+length>=sections[k].end) {
      const t=(sections[k].end-distance)/length;
      const gate=[a[0]+t*dx,a[1]+t*dy];
      sections[k].path.push(gate);
      k++;
      if (t<1) sections[k].path.push(gate);
    }
    distance+=length;
  }
  sections.at(-1).path.push(centers[0]);
  return sections;
}

function sectionReading(sections,s) {
  const group=sections.find(g=>s!=null && s>=g.start && s<g.end);
  if (!group) return "Off reference · Section times unavailable";
  const {name,complete,tie,winner,margin}=group;
  const result=!complete ? "Incomplete timing" : tie ? "Tie" :
    letters[winner]+" faster by "+margin.toFixed(3)+" s";
  const times=group.times.map((v,i)=>letters[i]+" "+(v==null ? "—" : v.toFixed(3)+" s"));
  return [name,result,...times].join(" · ");
}

function drawSections(c,sections) {
  // Offsets in label radii and an optional anchor fraction along the group.
  const offsets={
    T1:[0,-1.4], T2:[1,0], T3:[0,-1.5], T4:[0,1.15], T5:[-1,1],
    "T6–7":[-1,0], T8:[-1.4,1.4], T9:[0,1], T10:[-1.6,-.85,.4], T11:[1,0],
    T12:[-.25,1.45], "T13–14":[1.1,-.8,.75], T15:[0,-1.15]
  };
  const compact=camera.scale<.68;
  const width=Math.max(compact ? 6 : 8,Math.min(14,12*camera.scale));
  const ink="#0b121c";
  const color=g=>!g.complete ? unavailableColor : g.tie ? "#fff" : colors[g.winner];
  c.save();
  c.lineCap="butt";
  for (const group of sections) {
    c.beginPath();
    for (const p of group.path) c.lineTo(...project(...p));
    c.lineWidth=width+4; c.strokeStyle=ink; c.stroke();
    c.lineWidth=width; c.strokeStyle=color(group); c.stroke();
  }
  c.textAlign="center";
  c.textBaseline="middle";
  c.font="bold "+(compact ? 10 : 12)+"px Segoe UI, sans-serif";
  for (const {start,path} of sections) {
    const [x,y]=project(...path[0]), [u,v]=project(...path[1]);
    const half=width/2+(start ? 4 : 7);
    c.save();
    c.translate(x,y);
    c.rotate(Math.atan2(v-y,u-x));
    line(c,[0,-half],[0,half],ink,4);
    if (!start) c.setLineDash([3,3]);
    line(c,[0,-half],[0,half],"#fff",2);
    c.restore();
    if (!start) {
      c.fillStyle="#fff";
      c.fillText("S/F",x,y-half-8);
    }
  }
  if (camera.scale<.22) return c.restore();
  for (const group of sections) {
    const {path,name,winner,tie}=group;
    const turn=name.split(" ")[0];
    const [dx,dy,anchor=.5]=camera.scale<.36 ? [0,0] : offsets[turn] || [0,-1];
    const label=compact ? turn.slice(1) : turn+"  "+(tie ? "=" : letters[winner] ?? "—");
    const w=c.measureText(label).width+(compact ? 10 : 16), h=compact ? 17 : 22;
    const [u,v]=project(...path[Math.floor(path.length*anchor)]);
    const x=u+dx*(w/2+width/2+6), y=v+dy*(h/2+width/2+5);
    c.beginPath();
    c.roundRect(x-w/2,y-h/2,w,h,6);
    c.fillStyle=ink; c.fill();
    c.strokeStyle=color(group); c.lineWidth=1.3; c.stroke();
    c.fillStyle=color(group);
    c.fillText(label,x,y);
  }
  c.restore();
}
