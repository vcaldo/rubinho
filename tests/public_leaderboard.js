// Reload the public leaderboard with the same tab, a different layout and disabled storage.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync('web/app.js', 'utf8');
const saved = new Map();
const storage = {
  getItem: key => saved.get(key) ?? null,
  setItem: (key, value) => saved.set(key, value),
  removeItem: key => saved.delete(key),
};
const laps = [85, 82, 83].map((time_s, i) => ({
  time_s, id:i+1, clock:'simulation', start:'rolling', author:i===1?'B':'A',
  vehicle:'sunburst2', configuration:'Track', eligible:1, validity:'clear', distance_m:5135, top_speed_kmh:200
}));

async function open(layout, sessionStorage=storage, rows=laps) {
  const elements = {};
  function node() {
    return {
      value:'', children:[], dataset:{}, options:[],
      append(n) { this.children.push(n); }, replaceChildren(...items) { this.children=items; },
      add(item) { this.options.push(item); }, focus() {}, setAttribute() {},
      querySelector:node, querySelectorAll:()=>[node(),node()],
      set innerHTML(html) { this.children = Array.from({length:6},node); },
    };
  }
  const el = key => elements[key] ??= node();
  const course = 'track=nurburgring&layout='+layout;
  el('#course').value=course;
  await vm.runInNewContext(script, {
    document:{querySelector:el, querySelectorAll:()=>[], createElement:node},
    URLSearchParams, sessionStorage, location:{pathname:'/leaderboard', search:'?'+course},
    Option:class {constructor(label, value) {this.label=label;this.value=value;}},
    fetch:async url=>{
      assert.equal(url, '/api/leaderboard?'+course+'&include_exits=1');
      return {ok:true,json:async()=>({laps:rows})};
    }
  });
  return {el, facets:Object.fromEntries(el('#facets').children.map(s=>[s.name,s])),
          times:()=>el('#rows').children.map(row=>row.children[1].textContent)};
}

(async () => {
  const gp=await open('gp');
  assert.deepEqual(gp.times(), ['1:22.000','1:23.000','1:25.000']);
  gp.el('#query').value='SUNBURST';
  gp.el('#query').oninput();
  gp.facets.author.value='A';
  gp.facets.vehicle.value='sunburst2';
  gp.facets.author.onchange();
  assert.deepEqual(gp.times(), ['1:23.000','1:25.000']);
  const other=await open('nordschleife');
  assert.equal(other.times().length,3);
  assert.equal(other.el('#query').value,'');
  const back=await open('gp');
  assert.equal(back.el('#query').value,'SUNBURST');
  assert.equal(back.facets.author.value,'A');
  assert.equal(back.facets.vehicle.value,'sunburst2');
  assert.deepEqual(back.times(),gp.times());
  const stale=await open('gp',storage,[laps[1]]);
  assert.equal(stale.facets.author.value,'');
  assert.equal(stale.times().length,1);
  stale.el('#reset').onclick();
  assert.equal(saved.size,0);
  assert.equal((await open('gp', null)).times().length,3);
  const mixed=[...laps,{...laps[0],id:4,time_s:79,eligible:0,validity:'exit'},
               {...laps[1],id:5,time_s:81,validity:'unknown'}];
  saved.set('rubinho:leaderboard:track=nurburgring&layout=gp',JSON.stringify({validity:'unknown'}));
  const board=await open('gp',storage,mixed);
  assert.deepEqual(board.facets.validity.options.map(o=>o.label),['Valid only','Include exits','Track exit']);
  const badges=()=>board.el('#rows').children.map(row=>row.children[4].children[0].textContent);
  assert.deepEqual(badges(),['Valid','Valid','Valid','Valid']);
  assert.deepEqual(board.times(),['1:21.000','1:22.000','1:23.000','1:25.000']);
  assert.equal(board.el('#rows').children[0].children[2].textContent,'+0.000 s');
  board.facets.validity.value='all';
  board.facets.validity.onchange();
  assert.equal(board.times()[0],'1:19.000');
  assert.equal(board.el('#rows').children[1].children[2].textContent,'+2.000 s');
  assert.deepEqual((await open('gp',storage,mixed)).times(),board.times());
  board.facets.validity.value='exit';
  board.facets.validity.onchange();
  assert.deepEqual(board.times(),['1:19.000']);
  assert.deepEqual(badges(),['Track exit']);
  board.el('#reset').onclick();
  assert.equal(board.times().length,4);
  assert.equal(saved.size,0);
})().catch(error=>{console.error(error);process.exitCode=1;});
