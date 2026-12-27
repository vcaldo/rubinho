const el = selector => document.querySelector(selector);
const base = '/api' + location.pathname;
const refreshDelay = 5000; // ms, the server's idle analysis interval
const refreshCount = 12; // keep checking new uploads for up to a minute

function showPhoto(lap) {
  const status = el('#photo-status');
  if (!lap.photo) return;
  if (lap.photo === 'failed' || lap.photo === 'pending') {
    status.textContent = lap.photo === 'failed' ? 'Photo capture failed' : 'Photo upload pending';
    status.hidden = false;
    return;
  }
  const picture = el('#finish img');
  picture.alt = 'Finish photo for lap #' + lap.id;
  picture.onload = () => {
    status.hidden = true;
    el('.hero figure').hidden = true;
    el('.lap-course img').hidden = false;
    el('#finish').hidden = false;
  };
  picture.onerror = () => {
    status.textContent = 'Photo unavailable';
    status.hidden = false;
  };
  el('#finish figcaption').textContent = lap.photo === 'current' ? 'Finish · Driver view' : 'Finish · External view';
  picture.src = el('#finish a').href = base + '/photo';
}

function showResult(lap, remaining = refreshCount) {
  const limits = {exit:'Track exit', clear:'No exit detected', unknown:'Limits unknown'};
  const result = el('#eligibility');
  result.textContent = lap.reason || (lap.eligible ? 'Ranked · ' + limits[lap.validity] : 'Analysis pending');
  result.className = lap.reason ? 'invalid' : '';
  if (!remaining || (lap.eligible !== null && lap.photo !== 'pending')) return;
  // The recorder can open a share link before either background job is done.
  setTimeout(async () => {
    let update = lap;
    try {
      const response = await fetch(base);
      if (response.ok) update = await response.json();
    } catch { /* Keep the loaded page and retry within the same budget. */ }
    if (update.photo !== lap.photo) showPhoto(update);
    showResult(update, remaining - 1);
  }, refreshDelay);
}

function list(selector, values) {
  if (!values || !Object.keys(values).length) return;
  const section = el(selector);
  section.hidden = false;
  const entries = Object.entries(values).sort(([a],[b]) => a.localeCompare(b));
  section.querySelector('summary').textContent += ' (' + entries.length + ')';
  const table = document.createElement('dl');
  for (const [key, value] of entries) {
    const term = document.createElement('dt');
    term.textContent = key;
    const desc = document.createElement('dd');
    desc.textContent = value === '' ? 'Empty slot' : value;
    table.append(term, desc);
  }
  section.append(table);
}

function link(parent, text, url) {
  const a = document.createElement('a');
  a.href = url;
  a.textContent = text;
  parent.append(' · ', a);
}

function dependencies(data) {
  if (!data) {
    el('#mods').textContent = 'This recording has no mod inventory. Check the parts list with the driver.';
    return;
  }
  const mods = Object.entries(data.mods);
  el('#mods').textContent = mods.length ? 'Install the matching versions before loading this setup.' :
    'No third-party vehicle archives detected for the selected parts.';
  for (const [name, mod] of mods) {
    const line = document.createElement('p');
    line.textContent = [mod.title, mod.version || 'Version unknown', name].filter(Boolean).join(' · ');
    if (mod.resource_id) link(line, 'BeamNG repository', 'https://www.beamng.com/resources/' + mod.resource_id + '/');
    if (mod.download) {
      link(line, 'Download mod', mod.download);
      link(line, 'License', mod.download.replace(/\.zip$/, '.txt'));
    } else {
      line.append(' · Not hosted here');
    }
    const parts = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = 'Parts from this mod';
    parts.append(summary, mod.parts.join(', '));
    el('#dependencies').append(line, parts);
  }
  if (data.unresolved.length) {
    const warning = document.createElement('p');
    warning.textContent = 'Unknown source for these parts — ' + data.unresolved.join(', ');
    el('#dependencies').append(warning);
  }
}

async function loadLap() {
  const response = await fetch(base);
  if (!response.ok) throw Error();
  const lap = await response.json();
  const setup = lap.setup;
  document.title = lap.author + ' · Rubinho lap #' + lap.id;
  const course = el('#course').value;
  el('#identity').textContent = [lap.track_name, lap.layout_name || lap.layout?.toUpperCase(), 'Lap #' + lap.id].filter(Boolean).join(' / ');
  showResult(lap);
  el('#telemetry').textContent = [lap.map_version, lap.clock === 'simulation' ? 'Simulation' : 'Wall time',
    lap.start, lap.points + ' samples'].filter(Boolean).join(' · ');
  const ms = Math.round(lap.time_s * 1000);
  el('#time').textContent = Math.floor(ms / 60000) + ':' + ((ms % 60000) / 1000).toFixed(3).padStart(6, '0');
  el('#driver').textContent = lap.author;
  el('#stats').textContent = lap.distance_m.toLocaleString('en-US') + ' m · ' + lap.top_speed_kmh.toFixed(1) + ' km/h';
  el('#date').textContent = 'Uploaded ' + new Date(lap.uploaded_at).toLocaleDateString('en-GB');
  showPhoto(lap);
  const model = setup.dependencies?.model_label || lap.vehicle || 'Unknown vehicle';
  el('#model').textContent = [model, setup.game && 'BeamNG ' + setup.game].filter(Boolean).join(' · ');
  const original = typeof setup.configuration === 'string' && setup.configuration.length <= 200 ?
    setup.configuration : '';
  const preset = setup.dependencies?.config_label || original;
  el('#config').textContent = [...new Set([preset, setup.name || setup.path].filter(Boolean))].join(' · ') || 'Configuration unavailable';
  el('#open').href = '/analyze?ids=' + lap.id;
  el('#compare').href = '/?compare=' + lap.id + '&' + course;
  el('#json').href = base + '/download';
  if (lap.has_setup) {
    if (navigator.language.startsWith('pt')) {
      el('#configuration').lang = 'pt';
      el('#configuration').lastChild.textContent = 'Baixar configuração';
    }
    el('#configuration').hidden = false;
    el('#configuration').href = base + '/configuration';
    el('#pc').hidden = el('#zip').hidden = false;
    el('#pc').href = base + '/setup';
    el('#zip').href = base + '/package';
    el('#instructions').textContent = 'The configuration ZIP contains only the vehicle save. Install any required mods listed below first. Open Manage User Folder → Open in Explorer in the BeamNG launcher. Extract the vehicles folder there, keeping existing files. Restart BeamNG, open Vehicles → ' + model + ' and select ' + (setup.name || setup.path) + '. Enable custom configurations if needed.';
  } else {
    el('#instructions').textContent = 'The exact configuration is unavailable.' +
      (original && lap.vehicle ? ' In Vehicles, choose ' + lap.vehicle + ' and look for the recorded base configuration ' + original + '. Tuning may differ.' : '');
  }
  list('#parts', setup.parts);
  list('#tuning', setup.tuning);
  list('#overrides', setup.overrides);
  if (setup.sha256) {
    el('#hash').hidden = false;
    el('#hash code').textContent = setup.sha256;
  }
  dependencies(setup.dependencies);
  el('#status').hidden = true;
  el('article').hidden = false;
}
loadLap().catch(() => {
  const back=document.createElement('a');
  back.className='btn accent';
  back.href='/?' + el('#course').value;
  back.textContent='Back to library';
  el('#status').replaceChildren('Recording unavailable.',back);
});
