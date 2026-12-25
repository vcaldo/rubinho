"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
vm.runInThisContext(fs.readFileSync("web/actions.js","utf8"));

const sample={throttle:1,brake:0,throttleInput:0,brakeInput:.5};
assert.equal(driverAction(sample,""),actionStates.full);
assert.equal(driverAction(sample,"Input"),actionStates.brake);
assert.equal(driverAction({throttle:0,brake:0},"Input"),null);
assert.equal(driverAction({brake:0},""),null);
assert.equal(driverAction(undefined,""),null);
assert.equal(driverAction({throttle:.01,brake:.01},""),actionStates.coast);
assert.equal(driverAction({throttle:.02,brake:0},""),actionStates.partial);
assert.equal(driverAction({throttle:.98,brake:0},""),actionStates.full);
assert.equal(driverAction({...sample,clutch:.5},""),actionStates.clutch);
assert.equal(driverAction({...sample,clutch:1,brake:.02},""),actionStates.brake);
assert.equal(driverAction({...sample,parkingbrake:1,brake:1},""),actionStates.handbrake);

global.getX=p=>p.s;
const point=(s,t,brake=0)=>({s,t,brake,throttle:1});
const lap={maxGap:.15,points:[
  point(94,0),point(96,.05),point(98,.1,1),point(99,.15,1),
  point(1,.2),point(3,.25),point(8,.6),point(9,.65),
  point(null,.7),point(12,.75),point(13,.8),{s:14,t:.85},point(15,.9),point(16,.95)
]};
assert.deepEqual(actionRuns(lap,"").map(r=>[r.start,r.end,r.state.name]),[
  [94,97,"Full throttle"],[97,99,"Brake"],[1,3,"Full throttle"],
  [8,9,"Full throttle"],[12,13,"Full throttle"],[15,16,"Full throttle"]
]);
assert.deepEqual(actionRuns(lap,"Input"),[]);
global.laps=[lap,lap,lap,lap];
assert.equal(actionRow(0),0);
assert.equal(actionRow(actionTop+actionHeight+2),1);
assert.equal(actionRow(500),3);
