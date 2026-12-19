"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

// Load the same classic script as the dashboard, without a DOM or a game.
vm.runInThisContext(fs.readFileSync("dashboard/leaderboard.js","utf8"));

const ai = {vehicle:"sunburst2", source:"ai", run_id:"ai_test", start:"rolling", clock:"simulation"};
const laps = [
  {...ai, id:"slower", lap:3, time_s:122.30031, driver_name:"Sam"},
  {...ai, id:"standing", lap:1, time_s:130, start:"standing", label:"Sam"},
  {...ai, id:"faster", lap:2, time_s:122.30021, driver_name:"Sam"},
  {...ai, id:"human", source:"human", run_id:"human_test", lap:1, time_s:121, driver:"Sam"},
  {...ai, id:"human2", source:"human", run_id:"human_test", lap:2, time_s:125, driver:"Sam"},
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
