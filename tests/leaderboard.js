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
  {...ai, id:"human", source:"human", time_s:121, driver:"Sam"},
  {...ai, id:"other", vehicle:"pessima", time_s:99, driver_name:"Jo"},
  {id:"old", source:"human", time_s:123, clock:"wall", start:"recorded"},
  {id:"missing", time_s:123, vehicle:" ", driver_name:" "}
];
const original = laps.slice();
const rows = leaderboardRows(laps);
const ids = filters => rankLaps(rows, filters).map(row => row.lap.id);

assert.deepEqual(laps, original);
assert.deepEqual(ids({}), ["other","human","faster","slower","old","missing","standing"]);
assert.deepEqual(leaderboardRows([0,-1,null,NaN,Infinity,"20"].map(time_s => ({time_s}))), []);
assert.deepEqual(ids({driver:"Sam"}), ["human","faster","slower"]);
assert.deepEqual(ids({vehicle:"Unknown"}), ["old","missing"]);
assert.deepEqual(ids({source:"Unknown",start:"Unknown",clock:"Unknown"}), ["missing"]);
assert.deepEqual(ids({driver:"Unknown"}), ["old","missing","standing"]);
assert.deepEqual(ids({clock:"Wall"}), ["old"]);
assert.deepEqual(ids({source:"AI", clock:"Wall"}), []);
assert.deepEqual(ids({start:"Standing"}), ["standing"]);
const filters = {vehicle:"sunburst2", source:"AI", start:"Rolling", clock:"Simulation", driver:"Sam"};
assert.deepEqual(rankLaps(rows,filters).map(row => [row.rank,row.lap.id]), [[1,"faster"],[2,"slower"]]);
assert.deepEqual(ids({...filters,source:"Human"}), ["human"]);
assert.equal(ids({source:"",vehicle:"",driver:"",start:"",clock:""}).length, laps.length);
