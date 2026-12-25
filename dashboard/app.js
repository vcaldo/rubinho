"use strict";

let archiveMap;
const maps = new Map();
async function courseMap(level,layout="gp") {
  const key = new URLSearchParams({level:level.toLowerCase(),layout}).toString();
  if (!maps.has(key)) maps.set(key,await request("/api/map?"+key));
  return maps.get(key);
}
function useMap(map) {
  track=map;
  $("lines").disabled=$("paving").disabled=!track.length;
}

function recordingStamp(lap) {
  const id = lap.run_id || lap.id;
  const date = id.match(/(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)/);
  return date ? date[3]+"/"+date[2]+" · "+date.slice(4,7).join(":") : id;
}
function libraryLap(row,run) {
  const lap=row.lap, i=selection.indexOf(lap.id);
  const entry=element("div","lapEntry" + (i < 0 ? "" : i ? " second" : " selected"));
  const button=element("button","pick");
  const heading=element("span","lapTitle",title(lap));
  if (i>=0) heading.append(tag(i));
  const time=element("strong","",clock(lap.time_s));
  if (run.others.length) time.append(element("small","",row===run ? "Best" : lapGap(row,run)));
  button.append(heading,time);
  markExit(button,lap);
  if (lap.reason && !lap.track_exit) button.append(element("span","trackExit",lap.reason));
  if (row===run) {
    button.append(element("span","muted",recordingStamp(lap)+" · "+lap.clock+" time"));
    if (lap.label) button.append(element("span","muted",lap.label));
  }
  button.append(element("span","muted",Math.round(lap.distance_m)+" m · "+lap.top_speed_kmh.toFixed(1)+" km/h"+
    (lap.source==="ai" ? " · "+lap.start : "")+
    (lap.outlap?.mode==="short" ? " · short "+Math.round(lap.outlap.distance_m)+" m" : "")));
  button.title=lap.file || lap.id;
  button.onclick=()=>select([lap.id]);
  const actions=element("div","actions");
  const link=element("a","","JSON ↓");
  link.href="/download?id=" + encodeURIComponent(lap.id);
  if (i===0) actions.append(element("span","primary","Primary lap"));
  else {
    const compare=element("button","",i===1 ? "− Remove" : "+ Compare");
    compare.onclick=()=>select(i===1 ? [selection[0]] : [selection[0],lap.id]);
    actions.append(compare);
  }
  actions.append(link);
  entry.append(button,actions);
  return entry;
}

$("showPhotos").onclick=()=>{
  const {laps}=recordingView;
  const content=$("photoContent");
  content.replaceChildren();
  for (const [i,lap] of laps.entries()) {
    const photo=lap.photo;
    if (!photo) continue;
    const frame=element("figure");
    const label=letters[i]+" · "+title(lap)+" · ";
    const caption=element("figcaption","muted",label+"Photo capture failed");
    if (photo.view!=="failed") {
      const full=element("a","lapPhoto");
      full.href="/api/photo?id="+encodeURIComponent(lap.id);
      full.target="_blank";
      full.rel="noopener";
      const img=element("img");
      img.alt="Finish photo for "+title(lap);
      img.onerror=()=>{ full.remove(); caption.textContent=label+"Photo unavailable"; };
      img.src=full.href;
      full.append(img);
      frame.append(full);
      caption.textContent=label+(photo.view==="current" ? "Driver view" : "Finish photo")+" · "+
        ({local:"Saved locally", pending:"Upload pending", rejected:"Upload rejected", uploaded:"Uploaded"}[photo.upload] || "Saved");
    }
    frame.append(caption);
    content.append(frame);
  }
  $("lapPhotos").showModal();
};

function library() {
  const list = $("list");
  list.replaceChildren();
  $("count").textContent = libraryRuns.length+(libraryRuns.length===1 ? " run" : " runs");
  $("libraryHint").hidden = !archive.length;
  if (!archive.length) list.append(element("p","hint","No recordings found. Record a lap and refresh."));
  for (const source of ["ai","human"]) {
    const group = libraryRuns.filter(run => run.lap.source === source);
    if (!group.length) continue;
    list.append(element("p","group",source === "ai" ? "AI runs" : "Human runs"));
    for (const run of group) list.append(runCard(run,"library"));
  }
}
async function readArchive(folders) {
  const skipAI = $("skipAI").checked;
  if (!skipAI && !folders.human && !folders.ai) return request("/api/laps");
  const response = await fetch("/api/laps", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify(skipAI ? {...folders,ai:false} : folders)
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "Could not read recording folders.");
  return data;
}
async function refresh(openId, folders=archiveFolders) {
  const version = ++archiveRevision;
  message("Reading recordings…");
  $("folderError").hidden = true;
  try {
    const data = await readArchive(folders);
    if (openId && (folders.human || folders.ai) && !data.laps.some(lap => lap.id === openId)) {
      const defaults = await readArchive({});
      const opened = defaults.laps.find(lap => lap.id === openId);
      if (opened) data.laps.push(opened);
    }
    if (version !== archiveRevision) return;
    revision++;
    cache.clear();
    if (folders !== archiveFolders) {
      archiveFolders = folders;
      sessionStorage.setItem(folderStorage, JSON.stringify(folders));
    }
    const field = $("course");
    const requested = data.laps.find(l=>l.id===openId)?.course || field.value ||
      sessionStorage.getItem("rubinho-course");
    field.replaceChildren(...data.courses.map(c=>new Option(c.label,c.label)));
    const course = data.courses.find(c=>c.label===requested) ||
      data.courses.find(c=>data.laps.some(l=>l.course===c.label)) || data.courses[0];
    field.value = course.label;
    sessionStorage.setItem("rubinho-course",course.label);
    const map = await courseMap(course.level,course.layout);
    if (version !== archiveRevision) return;
    archiveMap = map;
    if (!liveMode) useMap(map);
    archive = data.laps.filter(l=>l.course===course.label);
    loadLeaderboard(archive);
    $("skipped").textContent = data.skipped.length ? "Skipped invalid files · " + data.skipped.join(", ") : "";
    if (!archive.length) {
      selection = [];
      recordingView = null;
      $("showPhotos").hidden=true;
      if (!liveMode) showRecording();
      library();
      return message();
    }
    const available = id => archive.some(lap => lap.id === id);
    const ids = openId && available(openId) ? [openId] : selection.filter(available);
    const initial=libraryRuns.find(run=>run.lap.wheels) || libraryRuns[0];
    await select(ids.length ? ids : [initial.lap.id]);
    if (openId && !available(openId) && version === archiveRevision) message("Recording unavailable.");
  } catch(e) {
    if (version !== archiveRevision) return;
    $("folderError").textContent = e.message;
    $("folderError").hidden = false;
    message(e.message);
  }
}
function loadRecordingFolders() {
  try {
    $("skipAI").checked = sessionStorage.getItem("rubinho-skip-ai") === "true";
    archiveFolders = JSON.parse(sessionStorage.getItem(folderStorage)) || {};
  } catch {
    archiveFolders = {};
  }
  $("humanFolder").value = archiveFolders.human || "";
  $("aiFolder").value = archiveFolders.ai || "";
  $("aiFolder").disabled = $("skipAI").checked;
  $("recordingFolders").open = !!(archiveFolders.human || archiveFolders.ai);
  refresh();
}
$("skipAI").onchange = () => {
  $("aiFolder").disabled = $("skipAI").checked;
  sessionStorage.setItem("rubinho-skip-ai", String($("skipAI").checked));
  return refresh();
};
$("folderForm").onsubmit = event => {
  event.preventDefault();
  return refresh(undefined, {
    human:$("humanFolder").value.trim(), ai:$("aiFolder").value.trim()
  });
};
async function select(ids) {
  const version = ++revision;
  message("Loading lap…");
  try {
    const next = await Promise.all(ids.map(async id => {
      const threshold = liveMode ? controls.archive.threshold : $("threshold").value;
      const url = "/api/lap?" + new URLSearchParams({id,threshold});
      if (!cache.has(url)) {
        if (cache.size >= 6) cache.delete(cache.keys().next().value);
        cache.set(url, await request(url));
      }
      return {...archive.find(x => x.id === id), ...cache.get(url)};
    }));
    if (version !== revision) return;
    // A lap opened from Live or the leaderboard can be behind a collapsed card.
    for (const run of libraryRuns) {
      if (run.others.some(row=>ids.includes(row.lap.id))) expandedLibrary.add(runKey(run));
    }
    selection = ids;
    recordingView = {laps:next, focus:0, index:0, camera:null};
    $("showPhotos").hidden=!next.some(lap=>lap.photo);
    library();
    if (!liveMode) showRecording();
    message();
  } catch(e) { if (version === revision) message(e.message); }
}
$("threshold").onchange=()=>{if (!liveMode) select(selection);};
$("refresh").onclick=()=>refresh();
$("course").onchange=()=>{
  $("filters").reset();
  selection=[];
  return refresh();
};
$("libraryTab").onclick=()=>showLeaderboard(false);
$("leaderboardTab").onclick=()=>showLeaderboard(true);
$("filters").onchange=renderLeaderboard;
$("clearFilters").onclick=()=>{
  $("filters").reset();
  renderLeaderboard();
};
