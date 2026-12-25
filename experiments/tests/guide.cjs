// Optional offline JavaScript regression check using a generated, self-contained guide.
// Run with node experiments/tests/guide.cjs experiments/interlagos/drive.html.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(process.argv[2], "utf8");
const json = html.match(/<script id="data" type="application\/json">([\s\S]*?)<\/script>/)[1];
const payload = JSON.parse(json);
const code = html.match(/<script>([\s\S]*?)<\/script>/)[1];

function check(width, height) {
  let strokes = 0;
  const handlers = {};
  const elements = {};
  const canvas = {
    beginPath() {}, closePath() {}, clearRect() {}, save() {}, restore() {}, fill() {},
    setLineDash() {}, stroke() { strokes++; },
  };
  for (const key of ["setTransform", "scale", "translate", "moveTo", "lineTo", "arc", "roundRect", "rotate", "fillRect"]) {
    canvas[key] = (...values) => assert.ok(values.every(Number.isFinite), key + " needs finite coordinates");
  }
  canvas.fillText = (text, x, y) => assert.ok(text != null && Number.isFinite(x) && Number.isFinite(y));

  function element(id) {
    return {
      clientWidth: width, clientHeight: id === "chart" ? 224 : height, style: {}, checked: id !== "showHuman",
      textContent: "", children: [], append(child) { this.children.push(child); },
      classList: { toggle() {} }, setAttribute(key, value) { this[key] = value; },
      setPointerCapture() {}, hasPointerCapture() { return true; }, getContext() { return canvas; },
      getBoundingClientRect() { return { left: 0, top: 0 }; },
    };
  }
  for (const match of html.matchAll(/\bid="([^"]+)"/g)) elements[match[1]] = element(match[1]);
  elements.data.textContent = json;
  const events = { location: { hash: "#T7" }, addEventListener(key, callback) { handlers[key] = callback; } };
  const doc = { ...events, getElementById(id) { return elements[id]; }, createElement: element };
  let scheduled;
  const timer={
    requestAnimationFrame(fn) { scheduled=fn; return 42; },
    cancelAnimationFrame(id) { assert.equal(id,42); scheduled=null; }
  };
  vm.runInNewContext(code, { document: doc, window: events, devicePixelRatio: 2, ...timer }, { timeout: 5000 });
  const e = elements;
  if (handlers.hashchange) {
    const number = d => String(d.number).split("–");
    const double = payload.turns.find(t => number(t).includes("7"));
    if (double) assert.equal(e.station.textContent, double.slow_m);
    for (const t of payload.turns) {
      events.location.hash = "#T" + number(t)[0];
      handlers.hashchange();
      assert.equal(e.station.textContent, t.slow_m);
    }
    events.location.hash = "#T1000";
    handlers.hashchange();
    assert.equal(e.station.textContent, payload.turns[0].slow_m);
  }
  assert.equal(e.turns.children.length, payload.turns.length);
  assert.equal(e.gain.textContent, payload.comparison.gain_pct.toFixed(2) + "%");
  assert.ok(e.provenance.textContent.includes(payload.id));
  assert.ok(e.print.innerHTML.includes("Min km/h"));
  assert.ok(strokes > 6);
  const pedal = n => n == null ? "—" : n + "%";
  const gear = n => n === 0 ? "N" : n ?? "—";
  function signals() {
    const row = payload.samples[e.station.textContent];
    assert.equal(e.speed.textContent, row[2].toFixed(1));
    assert.equal(e.gear.textContent, gear(row[4]));
    assert.equal(e.brakePct.textContent, pedal(row[5]));
    assert.equal(e.gasPct.textContent, pedal(row[6]));
    assert.ok(e.baselineSignals.textContent.includes(row[3].toFixed(1) + " km/h"));
    assert.ok(e.baselineSignals.textContent.includes("Gear " + gear(row[8])));
    assert.ok(e.baselineSignals.textContent.includes("Brake " + pedal(row[9])));
    assert.ok(e.baselineSignals.textContent.includes("Throttle " + pedal(row[10])));
    assert.ok(e.difference.textContent.includes((row[2]-row[3]).toFixed(1) + " km/h"));
  }
  signals();
  if(payload.details?.length && payload.details.every(d=>Number.isFinite(d.minimum_whole))){
    const least=Math.min(...payload.details.map(d=>d.minimum_whole));
    assert.ok(e.wholeCount.textContent.includes(least+" of 4"));
    const alerts=payload.details.filter(d=>d.soft);
    assert.equal(e.contactJumps.children.length,alerts.length);
    for(const [i,d] of alerts.entries()){
      const b=e.contactJumps.children[i];
      assert.ok(b.textContent.includes(d.soft_frames+" frames"));
      b.onclick();
      assert.ok(e.wheelInfo.textContent.includes(d.soft.s.toFixed(2)+" m"));
      assert.ok(e.wheelInfo.textContent.includes(d.soft.whole+" whole inside"));
      const index=payload.timeline.frames.findIndex(r=>r[0]===Math.round(d.soft.t*1000));
      assert.equal(e.speed.textContent,payload.timeline.frames[index][3].toFixed(1));
      e.inspect.onclick();
      assert.ok(e.wheelInfo.textContent.includes(d.tightest.s.toFixed(2)+" m"));
    }
  }
  for (const [i,button] of e.turns.children.entries()) {
    button.onclick();
    assert.equal(button["aria-pressed"], true);
    const t = payload.turns[i];
    assert.equal(e.station.textContent, t.slow_m);
    assert.ok(e.chartRange.textContent.includes("T" + t.number));
    assert.ok(e.seek.max-e.seek.min < payload.samples.length/2);
    const section = payload.details?.[i];
    if(section){
      assert.equal(e.section.hidden,false);
      assert.ok(e.sectionTimes.textContent.includes(section.base.toFixed(3)));
      assert.ok(e.sectionTimes.textContent.includes(section.candidate.toFixed(3)));
      assert.ok(e.sectionShift.textContent.includes(Math.abs(section.base-section.candidate).toFixed(3)));
      const f=section.tightest;
      if(f){
        assert.ok(e.support.textContent.includes(f.support.toFixed(3)));
        e.inspect.onclick();
        assert.equal(e.wheelInfo.hidden,false);
        assert.ok(e.wheelInfo.textContent.includes(f.s.toFixed(2)+" m"));
        assert.ok(Math.abs(e.station.textContent-f.s)<1);
        assert.ok(e.station.textContent>=e.seek.min && e.station.textContent<=e.seek.max);
        for(const [name] of f.wheels) assert.ok(e.contacts.textContent.includes(name));
        handlers.keydown({key:"ArrowRight",preventDefault() {}});
        assert.equal(e.wheelInfo.hidden,true);
        button.onclick();
      }
    }else{
      assert.equal(e.section.hidden,true);
    }
    const chart = { currentTarget:e.chart, clientX:58+(width-78)/2,clientY:100,pointerId:1 };
    const mid = Math.round((e.seek.min+e.seek.max)/2);
    e.chart.onpointerdown(chart);
    assert.equal(e.station.textContent,mid);
    button.onclick();
    for (const [name,value] of [["Brake",t.brake_m],["Power",t.power_m],["Low",t.slow_m]]) {
      const jump = e["jump"+name];
      assert.equal(jump.disabled, value == null);
      if (value == null) continue;
      jump.onclick();
      assert.equal(e.station.textContent, value);
      signals();
      button.onclick();
    }
    signals();
  }
  e.next.onclick();
  assert.equal(e.station.textContent,payload.turns[0].slow_m);
  e.prev.onclick();
  assert.equal(e.station.textContent,payload.turns.at(-1).slow_m);
  handlers.keydown({ key:"]",preventDefault() {} });
  assert.equal(e.station.textContent,payload.turns[0].slow_m);
  e.fit.onclick();
  assert.equal(e.seek.min,0);
  assert.equal(e.seek.max,payload.samples.length-1);
  e.focus.onclick();
  e.plus.onclick();
  e.minus.onclick();
  e.showHuman.checked = true;
  e.showHuman.onchange();
  e.seek.oninput({ target: { value: 0 } });
  handlers.keydown({ key: "ArrowLeft", preventDefault() {} });
  assert.equal(e.station.textContent, payload.samples.length - 1);
  handlers.keydown({ key: "ArrowRight", shiftKey: true, preventDefault() {} });
  assert.equal(e.station.textContent, 9);
  const pointer = { currentTarget: e.map, clientX: width / 2, clientY: height / 2, pointerId: 1 };
  e.map.onpointerdown(pointer);
  e.map.onpointerup(pointer);
  signals();
  e.chart.onpointerdown({ ...pointer, currentTarget: e.chart, clientX: width - 20 });
  assert.equal(e.station.textContent, payload.samples.length - 1);
  signals();
  if(payload.timeline){
    const {frames,nearest,zones}=payload.timeline;
    assert.equal(e.replay.hidden,false);
    assert.equal(frames.length,payload.driven.length);
    assert.equal(nearest.length,payload.samples.length);
    for(let i=0;i<nearest.length;i++){
      const row=frames[nearest[i]], p=payload.samples[i];
      assert.deepEqual([...payload.driven[nearest[i]],row[3],...row.slice(4)], [...p.slice(0,3),...p.slice(4,8)]);
    }
    const at=i=>{
      const f=frames[i];
      assert.equal(e.station.textContent,f[2]);
      assert.equal(e.speed.textContent,f[3].toFixed(1));
      assert.equal(e.gear.textContent,gear(f[4]));
      assert.equal(e.brakePct.textContent,pedal(f[5]));
      assert.equal(e.gasPct.textContent,pedal(f[6]));
      assert.equal(e.elapsed.textContent,Math.floor(f[0]/60000)+":"+((f[0]%60000)/1000).toFixed(3).padStart(6,"0"));
    };
    e.restart.onclick();
    at(0);
    e.rate.onclick();
    assert.equal(e.rate.textContent,"0.5×");
    e.play.onclick();
    assert.ok(e.play["aria-pressed"]);
    scheduled(12000);
    scheduled(14000);
    at(frames.findLastIndex(f=>f[0]<=1000));
    e.play.onclick();
    assert.ok(!scheduled);
    e.restart.onclick();
    let last=0;
    for(const [begin,,number] of zones){
      assert.ok(e.nextZone.textContent.includes("T"+number+" in "+Math.round((frames[begin][1]-frames[last][1])/10)+" m"));
      e.nextZone.onclick();
      at(begin);
      last=begin;
    }
    if(zones.length){
      e.nextZone.onclick();
      at(zones[0][0]);
    }
    e.play.onclick();
    scheduled(100);
    scheduled(100+frames.at(-1)[0]*2);
    at(frames.length-1);
    assert.equal(e.play["aria-pressed"],false);
    assert.ok(!scheduled);
    e.play.onclick();
    at(0);
    handlers.keydown({ key: "ArrowLeft", preventDefault() {} });
    assert.equal(e.play["aria-pressed"],false);
    signals();
  }
  handlers.resize();
  handlers.beforeprint();
  console.log("Guide logic checked at " + width + " px with " + payload.turns.length + " groups and "
              + payload.samples.length + " measured stations");
}

check(930, 555);
check(340, 365);
