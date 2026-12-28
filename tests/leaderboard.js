"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

// Load the same classic scripts as the dashboard.
vm.runInThisContext(fs.readFileSync("dashboard/leaderboard.js","utf8"));

const ai = {vehicle:"sunburst2", source:"ai", run_id:"ai_test", start:"rolling", clock:"simulation"};
const laps = [
  {...ai, id:"slower", lap:3, time_s:122.30031, driver_name:"Sam"},
  {...ai, id:"standing", lap:1, time_s:130, start:"standing", label:"Sam"},
  {...ai, id:"faster", lap:2, time_s:122.30021, driver_name:"Sam"},
  {...ai, id:"human", source:"human", run_id:"human_test", lap:1, time_s:121, driver:"Sam"},
  {...ai, id:"human2", source:"human", run_id:"human_test", lap:2, time_s:125, driver:"Sam", track_exit:true},
  {...ai, id:"other", run_id:"ai_other", vehicle:"pessima", time_s:99, driver_name:"Jo"},
  {...ai, id:"next", run_id:"ai_next", lap:2, time_s:124, driver_name:"Sam"},
  {id:"old", source:"human", time_s:123, clock:"wall", start:"recorded"},
  {id:"missing", time_s:123, vehicle:" ", driver_name:" "}
];
const original = laps.slice();
const rows = leaderboardRows(laps);
const ids = filters => rankLaps(rows, filters).map(row => row.lap.id);

assert.deepEqual(laps, original);
assert.equal(rows.length, laps.length);
assert.deepEqual(ids({}), ["other","human","faster","old","missing","next"]);
assert.deepEqual(leaderboardRows([0,-1,null,NaN,Infinity,"20"].map(time_s => ({time_s}))), []);
assert.deepEqual(ids({driver:"Sam"}), ["human","faster","next"]);
assert.deepEqual(ids({vehicle:"Unknown"}), ["old","missing"]);
assert.deepEqual(ids({source:"Unknown",start:"Unknown",clock:"Unknown"}), ["missing"]);
assert.deepEqual(ids({driver:"Unknown"}), ["old","missing","standing"]);
assert.deepEqual(ids({clock:"Wall"}), ["old"]);
assert.deepEqual(ids({source:"AI", clock:"Wall"}), []);
assert.deepEqual(ids({start:"Standing"}), ["standing"]);
const filters = {vehicle:"sunburst2", source:"AI", start:"Rolling", clock:"Simulation", driver:"Sam"};
assert.deepEqual(rankLaps(rows,filters).map(row => [row.rank,row.lap.id]), [[1,"faster"],[2,"next"]]);
assert.deepEqual(ids({...filters,source:"Human"}), ["human"]);
assert.deepEqual(ids({source:"",vehicle:"",driver:"",start:"",clock:""}), ids({}));

// Equal times in one run keep the first catalog entry. Missing run IDs never imply a shared run.
const ties = leaderboardRows([
  {...ai, id:"tie1", time_s:120}, {...ai, id:"tie2", time_s:120},
  {id:"a", run_id:" ", time_s:120}, {id:"b", run_id:"", time_s:120}
]);
assert.deepEqual(rankLaps(ties,{}).map(row => row.lap.id), ["tie1","a","b"]);
assert.deepEqual(rankLaps(ties,{})[0].others.map(row => row.lap.id), ["tie2"]);
assert.deepEqual(rankLaps(rows,{})[2].others.map(row => row.lap.id), ["slower","standing"]);
assert.deepEqual(rankLaps(rows,filters)[0].others.map(row => row.lap.id), ["slower"]);
assert.equal(lapGap(rows[0],{clock:"Wall"}), "");
assert.equal(lapGap(rows[0],{clock:"Simulation",start:"Standing"}), "");

// Exercise the actual card buttons and selection code without rendering the track.
function node() {
  return {
    classList:{toggle(){}}, children:[], attrs:{},
    set textContent(text) { this.text=text; this.children=[]; },
    get textContent() { return this.text + this.children.map(c=>c.textContent).join(""); },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children=items; },
    setAttribute(name,value) { this.attrs[name]=String(value); },
    querySelectorAll() { return []; }
  };
}
const nodes = {};
for (const [,id] of fs.readFileSync("dashboard/index.html","utf8").matchAll(/ id="(\w+)"/g)) nodes[id]=node();
global.document = {body:node(), createElement:node, getElementById:id=>nodes[id]};
global.ResizeObserver = class { observe(){} };
let activeFilters = {};
global.FormData = class { constructor() { return Object.entries(activeFilters); } };
vm.runInThisContext(fs.readFileSync("dashboard/viewer.js","utf8"));
vm.runInThisContext(fs.readFileSync("dashboard/app.js","utf8"));
showRecording = () => {};
global.Option = class { constructor(text,value) { this.text=text; this.value=value; } };
global.sessionStorage = {getItem(){},setItem(){}};
const courses = [{label:"Interlagos GP",level:"gheo_interlagos",layout:"gp"},
  {label:"Spa GP",level:"gheo_spa_2026",layout:"gp"}];
const catalog = laps.slice(0,6).map(lap => ({...lap,course:courses[0].label,
  wheels:true,distance_m:4200,top_speed_kmh:200}));
const spaLap = {...catalog[3],course:courses[1].label,id:"spa",time_s:100};
global.fetch = async path => ({
  ok:true, json:async () => path === "/api/laps" ? {courses,laps:[...catalog,spaLap],skipped:[]} : {}
});
const cards = () => $("list").children.filter(node => node.className==="lap");

async function checkCards() {
  $("leaderboard").hidden=true;
  await refresh();
  assert.equal($("count").textContent,"3 runs");
  assert.deepEqual(selection,["faster"]);
  assert.deepEqual(cards().map(card=>card.children[0].children[0].title),["faster","other","human"]);
  assert.equal(cards()[1].children.length,1);
  const [,toggle,panel] = cards()[0].children;
  assert.equal(toggle.textContent,"2 more laps");
  assert.equal(toggle.attrs["aria-controls"],panel.id);
  assert.equal(toggle.attrs["aria-expanded"],"false");
  assert.ok(panel.hidden);
  toggle.onclick();
  assert.equal(toggle.attrs["aria-expanded"],"true");
  assert.equal(panel.hidden,false);
  assert.equal(cards()[2].children[2].hidden,true);
  assert.doesNotMatch(cards()[2].children[0].textContent,/Track limits/);
  assert.equal(panel.children.length,2);
  const actions = panel.children[1].children[1];
  assert.equal(actions.children[1].href,"/download?id=standing");
  await actions.children[0].onclick();
  assert.deepEqual(selection,["faster","standing"]);
  assert.equal(cards()[0].children[2].hidden,false);
  cards()[0].children[1].onclick();
  assert.ok(cards()[0].children[2].hidden);
  assert.ok(cards()[0].children[1].textContent.includes("B"));
  assert.deepEqual(selection,["faster","standing"]);

  // Only the sample panel can request a full image, even for selected laps.
  recordingView.laps[0].photo={view:"external", upload:"uploaded"};
  recordingView.laps[1].photo={view:"current", upload:"local"};
  library();
  const hasPhoto=n=>!!n.src || n.children.some(hasPhoto);
  assert.equal(hasPhoto($("list")),false);
  assert.equal($("photoContent").children.length,0);
  $("lapPhotos").showModal=()=>{};
  $("showPhotos").onclick();
  const photos=$("photoContent").children;
  assert.deepEqual(photos.map(f=>f.children[0].children[0].src),
    ["/api/photo?id=faster","/api/photo?id=standing"]);
  assert.match(photos[0].children[1].textContent,/A · .*Uploaded/);
  assert.match(photos[1].children[1].textContent,/B · .*Driver view · Saved locally/);

  $("leaderboardTab").onclick();
  const board = $("results");
  assert.equal(hasPhoto(board),false);
  assert.equal(board.children.length,3);
  assert.equal(board.children[0].children.length,1);
  assert.equal(board.children[2].children[2].hidden,true);
  assert.equal(board.children[1].children.length,1);
  $("includeExits").checked=true;
  $("filters").onchange();
  const [best,more,rest] = board.children[1].children;
  assert.match(best.textContent,/2:01.000/);
  assert.equal(more.textContent,"1 more lap");
  more.onclick();
  assert.match(rest.children[0].textContent,/\+4.000 s/);
  assert.match(rest.children[0].textContent,/Track limits/);
  await rest.children[0].onclick();
  assert.ok($("leaderboard").hidden);
  assert.deepEqual(selection,["human2"]);
  assert.equal(cards()[2].children[2].hidden,false);
  assert.match(cards()[2].children[2].textContent,/Track limits/);
  assert.equal(cards()[2].children[2].children[0].className,"lapEntry selected");

  $("leaderboardTab").onclick();
  assert.equal(board.children[1].children[2].hidden,false);
  activeFilters={start:"Standing"};
  $("filters").onchange();
  assert.equal(board.children.length,1);
  assert.equal(board.children[0].children.length,1);
  assert.match(board.children[0].textContent,/2:10.000/);
  activeFilters={};
  catalog[4].reason="Track exit";
  $("includeExits").checked=false;
  await refresh();
  assert.equal(board.children[1].children.length,1);
  assert.match(cards()[2].children[2].textContent,/Track limits/);
  catalog[4].time_s=95;
  await refresh();
  assert.match(board.children[0].textContent,/1:39.000/);
  $("includeExits").checked=true;
  $("filters").onchange();
  assert.match(board.children[0].textContent,/1:35.000/);
  catalog[4].reason="Position jump";
  await refresh();
  assert.match(board.children[0].textContent,/1:39.000/);
  catalog[4].time_s=125;
  $("includeExits").checked=false;
  $("filters").reset=()=>{};
  $("course").value=courses[1].label;
  await $("course").onchange();
  assert.deepEqual(selection,["spa"]);
  assert.equal(board.children.length,1);
  assert.equal(cards().length,1);
  $("course").value=courses[0].label;
  await $("course").onchange();
  assert.deepEqual(selection,["faster"]);
}
async function checkFolderForm() {
  const saved = new Map();
  global.sessionStorage = {
    getItem:key=>saved.get(key),
    setItem:(key,value)=>saved.set(key,value)
  };
  const custom = {...catalog[2], id:"folders/token/nested/lap_002.json", file:"nested/lap_002.json"};
  const requests = [];
  global.fetch = async (path,options) => {
    if (path !== "/api/laps") return {ok:true,json:async()=>({})};
    if (!options) return {ok:true,json:async()=>({courses,laps:catalog,skipped:[]})};
    assert.equal(options.method,"POST");
    const folders = JSON.parse(options.body);
    requests.push(folders);
    if (folders.ai === false) return {ok:true,json:async()=>({courses,laps:[catalog[3]],skipped:[]})};
    if (folders.ai === "missing") return {ok:false,json:async()=>({error:"AI folder could not be opened."})};
    return {ok:true,json:async()=>({courses,laps:[custom],skipped:[]})};
  };
  $("humanFolder").value = "";
  $("aiFolder").value = " experiments ";
  const submit = () => $("folderForm").onsubmit({preventDefault(){}});
  await submit();
  assert.deepEqual(requests[0],{human:"",ai:"experiments"});
  assert.deepEqual(selection,[custom.id]);
  assert.equal(cards()[0].children[0].children[0].title,custom.file);
  assert.equal(JSON.parse(saved.get(folderStorage)).ai,"experiments");
  $("skipAI").checked = true;
  await $("skipAI").onchange();
  assert.equal(requests.at(-1).ai,false);
  assert.deepEqual(selection,["human"]);
  $("skipAI").checked = false;
  await $("skipAI").onchange();
  assert.equal(requests.at(-1).ai,"experiments");
  $("aiFolder").value = "missing";
  await submit();
  assert.equal($("folderError").hidden,false);
  assert.deepEqual(selection,[custom.id]);
  await refresh();
  assert.equal(requests.at(-1).ai,"experiments");
  $("aiFolder").value = "";
  await submit();
  assert.equal($("count").textContent,"3 runs");
}

checkCards().then(checkFolderForm).catch(error => { console.error(error); process.exitCode=1; });
