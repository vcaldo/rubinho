// Exercise the details page with UI fixtures or replay saved API replies with Node.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("web/lap.js", "utf8");
const html = fs.readFileSync("web/lap.html", "utf8");

function element() {
  return {hidden: true, textContent: "", lastChild: {}, append() {}, querySelector: element};
}

async function render(lap, updates = []) {
  const nodes = {}, timers = [];
  let current = lap;
  const find = name => nodes[name] ??= element();
  const url = "/laps/" + lap.id;
  const context = {
    document: {querySelector: find, createElement: element},
    navigator: {language: "en"},
    location: {pathname: url},
    setTimeout: fn => timers.push(fn),
    fetch: async requested => {
      assert.equal(requested, "/api" + url);
      return {ok: true, json: async () => current};
    }
  };
  find(".hero figure").hidden = false;
  await vm.runInNewContext(script, context);
  assert.equal(find("article").hidden, false);
  assert.equal(find("#configuration").hidden, !lap.has_setup);
  if (lap.has_setup) {
    assert.equal(find("#configuration").href, "/api" + url + "/configuration");
    assert.equal(find("#zip").href, "/api" + url + "/package");
  }
  assert.equal(find("#finish").hidden, true);
  const img = find("#finish img");
  if (["external", "current"].includes(lap.photo)) {
    assert.equal(img.src, "/api" + url + "/photo");
    assert.equal(find("#finish a").href, img.src);
    img.onload();
    assert.equal(find("#finish").hidden, false);
    assert.equal(find(".hero figure").hidden, true);
    assert.match(find("#finish figcaption").textContent, lap.photo === "current" ? /Driver/ : /External/);
  } else {
    assert.equal(img.src, undefined);
    assert.equal(find("#photo-status").hidden, !lap.photo);
  }
  for (const [update, expected] of updates) {
    current = {...current, ...update};
    assert.equal(timers.length, 1);
    await timers.shift()();
    assert.equal(find("#eligibility").textContent, expected);
    if (current.photo === "external") {
      img.onload();
      assert.equal(find("#finish").hidden, false);
      assert.equal(find("#photo-status").hidden, true);
    }
  }
  if (updates.length) assert.equal(timers.length, 0);
}

function analysisSetups(context, find) {
  const base = {vehicle:"sunburst2", parts:{engine:"i4", turbo:"sport", paint_design:"red"},
    tuning:{$toe:0, $fuel:50}, overrides:{}, path:"a.pc", name:"A", sha256:"a".repeat(64)};
  const same = {...base, path:"b.pc", configuration:"custom", name:"B", sha256:"b".repeat(64),
    overrides:{$toe:0}, tuning:{$fuel:50, $toe:0}};
  const paint = {...base, parts:{...base.parts, paint_design:"blue", skin_interior:"red", color:"blue"}};
  const swap = {...base, parts:{engine:"i4", turbo:"race", wing:"sport"}};
  const tune = {...base, tuning:{$toe:0.01, $fuel:50}};
  const legacy = {vehicle:base.vehicle};
  const compare = (...setups)=>context.setupComparison(setups);
  const check = (a,b,expected)=>assert.equal(compare(a,b).status[1],expected);
  check(base,same,"same");
  check(base,paint,"same");
  check(base,swap,"changed");
  check(base,tune,"changed");
  check(base,{...base,vehicle:"etk800"},"changed");
  check(base,{...base,parts:{engine:"i4"}},"changed");
  check(base,legacy,"unknown");
  check(legacy,legacy,"unknown");
  check(legacy,{vehicle:"etk800"},"changed");
  check(base,{...base,tuning:null},"unknown");
  check(base,{...base,parts:null},"unknown");
  check(base,{...base,vehicle:null},"unknown");
  check(base,{...base,tuning:{$fuel:50}},"unknown");
  check({...base,tuning:{$fuel:50}},base,"unknown");
  check(base,{...swap,tuning:null},"changed");
  check(base,{...tune,parts:null},"changed");
  check(base,{...base,parts:{...base.parts,wing:""}},"same");
  check(swap,base,"changed");
  assert.deepEqual(Array.from(compare(base,same,{...tune,tuning:{$toe:1,$extra:2}},legacy).status),
    ["reference","same","changed","unknown"]);

  const {groups,status}=compare(base,same,{...swap,tuning:tune.tuning},legacy);
  const labels=["Reference setup","Same car and setup","Different car or setup","Insufficient setup data"];
  context.laps=labels.map((label,i)=>{
    const lap={id:i+1,distance_m:4250,corners:[],splits:[]};
    context.card(lap,i,status[i]);
    const badge=find("summary").children.at(-1).children.at(-1);
    assert.equal(badge.textContent,label);
    assert.equal(badge.href,"#setups");
    return lap;
  });
  context.tables(groups);
  const rows=find("tables").children.filter(el=>el.tag==="details")
    .flatMap(panel=>panel.children.at(-1).children[0].children.slice(1))
    .map(row=>row.children);
  assert.deepEqual(rows.map(row=>row[0].textContent),["Vehicle","turbo","wing","engine","$toe","$fuel"]);
  for (const [index,a,c] of [[1,"sport","race"],[2,"Empty slot","sport"],[4,0,0.01]]) {
    const cells=rows[index].slice(1);
    assert.deepEqual(cells.map(cell=>cell.textContent),[a,a,"≠ "+c,"Unknown"]);
    assert.deepEqual(cells.map(cell=>cell.className==="different"),[false,false,true,false]);
  }
}

async function analysisPhotos() {
  const nodes = {}, calls = [];
  function node(tag, className, textContent="") {
    return {tag, className, textContent, children: [], style: {setProperty() {}}, classList: {add() {}},
      append(...items) { this.children.push(...items); }, add() {}, setAttribute() {},
      remove() { this.removed = true; }};
  }
  const find = id => nodes[id] ??= node();
  const states = ["external", "pending", "current", null, "failed"];
  const context = {
    $: find, viewer: {}, element: node, message() {}, clock: String, Option: class {}, Node: class {},
    window: {addEventListener() {}}, document: {addEventListener() {}, createElementNS: node},
    URLSearchParams, location: {search: ""}, colors: [], letters: ["A", "B", "C", "D"],
    chartDashes: [[], [6,4], [2,5], [12,4,2,4]],
    request: async path => {
      calls.push(path);
      const id = Number(path.split("/")[3]);
      return path.endsWith("/analysis") ? {id, distance_m: 4250, events: [],
        eligible:id!==2, validity:id===2?"exit":"unknown", reason:id===2?"Track exit":null}
        : {photo: states[id-1], setup: {id}};
    }
  };
  vm.runInNewContext(fs.readFileSync("web/analyze.js", "utf8"), context);
  function chart(gears, times) {
    const points=gears.map((gear,i)=>({gear,t:times?.[i] ?? i/10}));
    context.prepareGearChart({points,maxGap:0.15});
    assert.deepEqual(points.map(p=>p.gear),gears);
    return points.map(p=>p.chartGear);
  }
  assert.deepEqual(chart([0,2,0,0,3,0,2,0]),[0,2,2,2,3,3,2,0]);
  assert.deepEqual(chart([3,0,0,0,0,0,0,2]),[3,3,3,3,3,3,3,2]);
  for (const gears of [[3,0,0,0,0,0,0,0,2],[2,0,2],[2,0,-1],[2,0,null,3]]) {
    assert.deepEqual(chart(gears),gears);
  }
  assert.deepEqual(chart([2,0,3],[0,0.05,0.3]),[2,0,3]);
  context.laps = [{clock:"simulation",start:"rolling"},{clock:"simulation",start:"standing"}];
  assert.equal(context.difference(1,10,12), "—");
  context.laps[1].start = "rolling";
  assert.equal(context.difference(1,10,12).className, "gain");
  for (const [i, state] of states.entries()) {
    const id = i+1, base = "/api/laps/"+id;
    const lap = await context.loadLap(id);
    assert.deepEqual(calls.splice(0), [base+"/analysis", base]);
    assert.equal(lap.setup.id, id);
    context.card(lap, i%4);
    const card = find("summary").children.at(-1);
    assert.equal(card.children.find(child=>child.tag==="p").textContent,
      "4250.0 m · "+(id===2?"Track exit":"Valid"));
    const shot = card.children.find(child => child.className === "lapShot");
    if (state !== "external" && state !== "current") {
      assert.equal(shot, undefined);
      continue;
    }
    const [image] = shot.children;
    assert.equal(shot.href, base+"/photo");
    assert.equal(image.src, shot.href);
    assert.equal(shot.target, "_blank");
    assert.equal(shot.rel, "noopener");
    image.onerror();
    assert.equal(shot.removed, true);
    assert.equal(card.children[0].href, "/laps/"+id);
  }
  analysisSetups(context,find);
}

async function test() {
  await analysisPhotos();
  assert.match(html, /<figure id="finish" hidden>/);
  assert.match(html, /<a id="configuration"[^>]+download hidden>/);
  const fields = {time_s: 125, distance_m: 4250, top_speed_kmh: 200, setup: {}};
  await render({...fields, id: 21, photo: "pending", eligible: null}, [
    [{eligible: true, validity: "unknown"}, "Ranked · Valid"],
    [{photo: "external"}, "Ranked · Valid"]
  ]);
  await render({...fields, id: 23, eligible: null}, [
    [{eligible: true, validity: "clear"}, "Ranked · Valid"]
  ]);
  await render({...fields, id: 22, eligible: null}, [
    [{eligible: false, reason: "Track exit"}, "Track exit"]
  ]);
  for (const [id, photo] of [null, "failed", "pending", "current", "external"].entries()) {
    await render({...fields, id: id + 1, photo, has_setup: id > 2});
  }
  for (const file of process.argv.slice(2)) await render(JSON.parse(fs.readFileSync(file, "utf8")));
  console.log("Lap photos, configuration links and setup comparisons passed.");
}

test().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
