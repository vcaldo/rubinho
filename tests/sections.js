"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
global.letters = ["A","B","C","D"];
vm.runInThisContext(fs.readFileSync("web/sections.js","utf8"));

// A 40 m square with timing gates both on and between reference vertices.
const rows = [[-1,0,1,0],[9,0,11,0],[9,10,11,10],[-1,10,1,10]];
function lap(...times) {
  const gates = [0,7,20,33,40];
  return {corners:times.map((time,i)=>({
    name:"T"+(i+1), start:gates[i], end:gates[i+1], time
  }))};
}

const a=lap(2,3,4.0002,2), b=lap(2.5,2,4.0001,null);
const pair=fastestSections([a,b],rows);
assert.deepEqual(pair.map(g=>g.winner),[0,1,null,null]);
assert.deepEqual(pair.map(g=>g.path),[
  [[0,0],[7,0]], [[7,0],[10,0],[10,10]], [[10,10],[0,10],[0,7]], [[0,7],[0,0]]
]);
assert.match(sectionReading(pair,0),/A faster by 0.500 s/);
assert.match(sectionReading(pair,7),/B faster by 1.000 s/);
assert.match(sectionReading(pair,20),/Tie/);
assert.match(sectionReading(pair,39),/Incomplete timing/);
assert.match(sectionReading(pair,null),/Off reference/);

const four=fastestSections([a,b,lap(1,4,4,2),lap(1.1,1,5,1)],rows);
assert.deepEqual(four.map(g=>g.winner),[2,3,null,null]);
assert.match(sectionReading(four,1),/C faster by 0.100 s/);

// Inspect the actual stroke colours independently of the lap currently in focus.
global.colors = ["orange","blue","purple","yellow"];
global.unavailableColor = "gray";
global.camera = {scale:1};
global.project = (x,y)=>[x,y];
global.line = ()=>{};
const strokes=[], labels=[];
drawSections({
  save(){}, restore(){}, translate(){}, rotate(){}, setLineDash(){},
  beginPath(){}, lineTo(){}, roundRect(){}, fill(){},
  stroke(){strokes.push(this.strokeStyle);},
  measureText(){return {width:24};},
  fillText(text){labels.push(text);}
},pair);
assert.deepEqual(strokes.slice(0,8).filter((_,i)=>i%2),["orange","blue","#fff","gray"]);
assert.deepEqual(labels,["S/F","T1  A","T2  B","T3  =","T4  —"]);
