// Exercise the details page with UI fixtures or replay saved API replies with Node.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("web/lap.js", "utf8");
const html = fs.readFileSync("web/lap.html", "utf8");

function element() {
  return {hidden: true, textContent: "", lastChild: {}, append() {}, querySelector: element};
}

async function render(lap) {
  const nodes = {};
  const find = name => nodes[name] ??= element();
  const url = "/laps/" + lap.id;
  const context = {
    document: {querySelector: find, createElement: element},
    navigator: {language: "en"},
    location: {pathname: url},
    fetch: async requested => {
      assert.equal(requested, "/api" + url);
      return {ok: true, json: async () => lap};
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
}

async function test() {
  assert.match(html, /<figure id="finish" hidden>/);
  assert.match(html, /<a id="configuration"[^>]+download hidden>/);
  const fields = {time_s: 125, distance_m: 4250, top_speed_kmh: 200, setup: {}};
  for (const [id, photo] of [null, "failed", "pending", "current", "external"].entries()) {
    await render({...fields, id: id + 1, photo, has_setup: id > 2});
  }
  for (const file of process.argv.slice(2)) await render(JSON.parse(fs.readFileSync(file, "utf8")));
  console.log("Lap photos and configuration links passed.");
}

test().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
