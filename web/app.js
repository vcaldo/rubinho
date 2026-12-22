const el = selector => document.querySelector(selector);
const dialog = el('#downloads');
el('#recorder').onclick = () => {
  dialog.showModal();
  dialog.scrollTop = 0;
};
el('#close').onclick = () => dialog.close();
dialog.addEventListener('click', event => {
  if (event.target !== dialog) return;
  const box = dialog.getBoundingClientRect();
  if (event.clientX < box.left || event.clientX > box.right ||
      event.clientY < box.top || event.clientY > box.bottom) dialog.close();
});

const laps = [];
let limit = 50;
function formatTime(seconds) {
  const ms = Math.round(seconds * 1000);
  return Math.floor(ms / 60000) + ':' + ((ms % 60000) / 1000).toFixed(3).padStart(6, '0');
}

function render() {
  const query = el('input').value.trim().toLowerCase();
  const matches = laps.filter(lap => [lap.author,lap.vehicle].join(' ').toLowerCase().includes(query));
  const order = el('select').value;
  if (order === 'time') matches.sort((a,b) => a.time_s - b.time_s);
  if (order === 'speed') matches.sort((a,b) => b.top_speed_kmh - a.top_speed_kmh);
  el('#count').textContent = matches.length;
  el('#rows').replaceChildren();
  for (const lap of matches.slice(0, limit)) {
    const row = document.createElement('a');
    row.href = '/laps/' + lap.id;
    row.className = 'row lap';
    row.innerHTML = '<div class="author"><i></i><strong></strong></div><div data-label="Lap time"></div><div data-label="Distance"></div><div data-label="Top speed"></div><div data-label="Uploaded"></div><span class="view">Details &rarr;</span>';
    row.querySelector('i').textContent = Array.from(lap.author)[0].toUpperCase();
    row.querySelector('strong').textContent = lap.author;
    const vehicle = document.createElement('span');
    vehicle.className = 'clock';
    vehicle.textContent = lap.vehicle || 'Unknown vehicle';
    row.querySelector('strong').append(vehicle);
    row.children[1].textContent = formatTime(lap.time_s);
    const clock = document.createElement('span');
    clock.className = 'clock';
    clock.textContent = lap.clock === 'simulation' ? 'Simulation' : 'Wall time';
    row.children[1].append(clock);
    row.children[2].textContent = lap.distance_m.toLocaleString('en-US') + ' m';
    row.children[3].textContent = lap.top_speed_kmh.toFixed(1) + ' km/h';
    row.children[4].textContent = new Date(lap.uploaded_at).toLocaleDateString('en-GB', {day:'numeric', month:'short', year:'numeric'});
    el('#rows').append(row);
  }
  el('#more').hidden = limit >= matches.length;
  el('#empty').hidden = matches.length > 0;
  el('#empty').textContent = laps.length ? 'No matching recordings. Try another name.' : 'No recordings yet. Share the first lap with the Rubinho recorder.';
}
el('#more').onclick = () => { limit += 50; render(); };
el('input').oninput = el('select').onchange = () => { limit = 50; render(); };
async function load() {
  let url = '/api/laps';
  while (url) {
    const response = await fetch(url);
    if (!response.ok) throw Error();
    const page = await response.json();
    laps.push(...page.laps);
    url = page.next_before ? '/api/laps?before=' + page.next_before : null;
  }
  render();
}
load().catch(() => { el('#empty').textContent = 'Could not load recordings. Refresh to try again.'; });
