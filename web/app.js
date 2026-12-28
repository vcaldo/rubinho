const el = selector => document.querySelector(selector);
const laps = [];
const ranking = location.pathname === '/leaderboard';
const course = el('#course').value;
const filterKey = 'rubinho:leaderboard:' + course;
const selected = new Set();
const initial = Number(new URLSearchParams(location.search).get('compare'));
let comparing = !!initial;
const validity = {exit:'Track exit', clear:'No exit detected', unknown:'Unknown', null:'Pending'};
const fields = {author:'Driver',vehicle:'Vehicle',setup:'Configuration',validity:'Track limits',clock:'Clock',start:'Start'};

if (ranking) {
  document.title = 'Leaderboard · Rubinho';
  el('h1').textContent = 'Leaderboard';
  el('.hero p').textContent = 'Compare lap times, driver bests and gaps to the fastest lap for each clock and start type.';
  el('#metric').textContent = 'To leader';
  el('#stamp').textContent = 'Track limits';
  el('#facets').hidden = el('#note').hidden = false;
  el('#sort').hidden = true;
}
function selection() {
  el('#cancel').hidden = !comparing;
  el('#compare span').textContent = comparing ? 'Compare (' + selected.size + '/4)' : 'Compare Laps';
  el('#guide').hidden = !comparing;
  el('#guide').textContent = selected.size
    ? [...selected].map((id,i)=>'ABCD'[i]+' · #'+id).join('     ') + '     /     A is the reference.'
    : 'Select 2–4 laps. The first is the reference.';
  el('#compare').disabled = laps.length < 2 || (comparing && selected.size < 2);
  for (const box of document.querySelectorAll('.pick')) {
    box.disabled = !box.checked && selected.size >= 4;
  }
}
el('#compare').onclick = () => {
  if (comparing) location.assign('/analyze?ids=' + [...selected].join(','));
  else { comparing = true; render(); }
};
el('#cancel').onclick = () => {
  comparing = false;
  selected.clear();
  history.replaceState(null,'',location.pathname+'?'+course);
  render();
};
function filters() {
  // Keep the search in this tab. Public lap links carry no driver's filters.
  let saved;
  try { saved = JSON.parse(sessionStorage.getItem(filterKey)); } catch {}
  el('#query').value = typeof saved?.query === 'string' ? saved.query : '';
  for (const [field,label] of Object.entries(fields)) {
    const select = document.createElement('select');
    select.name = field;
    select.setAttribute('aria-label',label);
    select.add(new Option(field==='validity' ? 'Exclude exits' : label,''));
    if (field==='validity') select.add(new Option('Include exits','all'));
    for (const value of [...new Set(laps.map(l=>l[field]))].sort()) {
      select.add(new Option(field==='validity' ? validity[value] : value || 'Unknown',String(value)));
    }
    if (saved?.[field] && [...select.options].some(o => o.value === saved[field])) {
      select.value = saved[field];
    }
    select.onchange = () => { limit=50; render(); };
    el('#facets').append(select);
  }
}
function rememberFilters(active, query) {
  try {
    if (!active.length && !query.trim()) return sessionStorage.removeItem(filterKey);
    const saved = Object.fromEntries(active.map(s => [s.name, s.value]));
    sessionStorage.setItem(filterKey, JSON.stringify({...saved, query}));
  } catch {
    // Filtering still works when storage is disabled.
  }
}
let limit = 50;
function formatTime(seconds) {
  const ms = Math.round(seconds * 1000);
  return Math.floor(ms / 60000) + ':' + ((ms % 60000) / 1000).toFixed(3).padStart(6, '0');
}

function render() {
  const query = el('#query').value.trim().toLowerCase();
  const active = [...el('#facets').children].filter(s=>s.value);
  if (ranking) rememberFilters(active, el('#query').value);
  const limits = active.find(s=>s.name==='validity')?.value;
  const other = active.filter(s=>s.name!=='validity');
  const matches = laps.filter(lap =>
    (!ranking || limits==='all' || (limits ? lap.validity===limits : lap.validity!=='exit')) &&
    other.every(s=>String(lap[s.name])===s.value) &&
    [lap.author,lap.vehicle].join(' ').toLowerCase().includes(query));
  el('#reset').hidden = !query && !active.length;
  const order = el('#sort').value;
  if (order === 'time') matches.sort((a,b) => a.time_s - b.time_s);
  if (order === 'speed') matches.sort((a,b) => b.top_speed_kmh - a.top_speed_kmh);
  if (ranking) matches.sort((a,b)=>a.clock.localeCompare(b.clock) || a.start.localeCompare(b.start) || a.time_s-b.time_s);
  const leaders = new Map(), personal = new Map();
  let place=0, previous, rank;
  el('#count').textContent = matches.length;
  el('#rows').replaceChildren();
  for (const lap of matches.slice(0, limit)) {
    const row = document.createElement('div');
    row.className = 'row lap';
    row.innerHTML = '<div class="author"><i></i><strong></strong></div><div data-label="Lap time"></div><div data-label="Distance"></div><div data-label="Top speed"></div><div data-label="Uploaded"></div><div class="open"><a class="btn accent view"><svg class="icon"><use href="#i-chart"/></svg>Analyze Lap</a><a class="details">Details<svg class="icon"><use href="#i-right"/></svg></a></div>';
    row.querySelector('i').textContent = Array.from(lap.author)[0].toUpperCase();
    row.querySelector('strong').textContent = lap.author;
    const vehicle = document.createElement('span');
    vehicle.className = 'clock';
    vehicle.textContent = lap.vehicle || 'Unknown vehicle';
    row.querySelector('strong').append(vehicle);
    vehicle.append(' · #' + lap.id);
    row.children[1].textContent = formatTime(lap.time_s);
    const clock = document.createElement('span');
    clock.className = 'clock';
    clock.textContent = lap.clock === 'simulation' ? 'Simulation · ' + lap.start : 'Wall time';
    row.children[1].append(clock);
    row.children[2].textContent = lap.distance_m.toLocaleString('en-US') + ' m';
    row.children[3].textContent = lap.top_speed_kmh.toFixed(1) + ' km/h';
    row.children[4].textContent = new Date(lap.uploaded_at).toLocaleDateString('en-GB', {day:'numeric', month:'short', year:'numeric'});
    const [open,details]=row.querySelectorAll('a');
    open.href='/analyze?ids='+lap.id;
    details.href='/laps/'+lap.id;
    open.setAttribute('aria-label','Analyze Lap #' + lap.id);
    details.setAttribute('aria-label','Details for lap #' + lap.id);
    row.onclick = event => {
      if (event.target.closest('a,input')) return;
      if (comparing) row.querySelector('.pick').click();
      else location.assign(open.href);
    };
    if (ranking) {
      const group = lap.clock+'/'+lap.start;
      if (!leaders.has(group)) {
        leaders.set(group,lap.time_s);
        place=0; previous=null;
      }
      const key=group+'/'+lap.author;
      place++;
      if (lap.time_s!==previous) rank=place;
      previous=lap.time_s;
      row.querySelector('i').textContent=rank;
      if (!personal.has(key) || personal.get(key)===lap.time_s) {
        personal.set(key,lap.time_s);
        const best=document.createElement('span');
        best.className='best clock';
        best.textContent='Driver best';
        row.querySelector('strong').append(best);
      }
      row.children[2].dataset.label='To leader';
      row.children[2].textContent='+'+(lap.time_s-leaders.get(group)).toFixed(3)+' s';
      row.children[4].dataset.label='Track limits';
      const status=document.createElement('span');
      status.textContent=validity[lap.validity];
      status.className='validity '+lap.validity;
      row.children[4].replaceChildren(status);
    } else if (lap.reason) {
      const reason = document.createElement('span');
      reason.className='clock excluded';
      reason.textContent=lap.reason;
      row.children[4].append(reason);
    }
    if (comparing) {
      const pick=document.createElement('input');
      pick.type='checkbox';
      pick.className='pick';
      pick.checked=selected.has(lap.id);
      pick.setAttribute('aria-label','Compare '+lap.author+' lap '+lap.id);
      pick.onchange=()=>{
        if (pick.checked) selected.add(lap.id);
        else selected.delete(lap.id);
        selection();
      };
      row.querySelector('.author').prepend(pick);
    }
    el('#rows').append(row);
  }
  selection();
  el('#more').hidden = limit >= matches.length;
  el('#empty').hidden = matches.length > 0;
  el('#empty').textContent = laps.length ? 'No matching recordings. Try a different search or clear the filters.' :
    ranking ? 'No eligible times on this layout yet.' : 'No recordings yet. Share the first lap with the Rubinho recorder.';
}
el('#reset').onclick = () => {
  el('#query').value = '';
  for (const select of el('#facets').children) select.value = '';
  limit = 50;
  render();
  el('#query').focus();
};
el('#more').onclick = () => { limit += 50; render(); };
el('#query').oninput = el('#sort').onchange = () => { limit = 50; render(); };
async function load() {
  const endpoint = ranking ? '/api/leaderboard?' + course + '&include_exits=1' : '/api/laps?' + course;
  let url = endpoint;
  while (url) {
    const response = await fetch(url);
    if (!response.ok) throw Error();
    const page = await response.json();
    laps.push(...page.laps);
    url = page.next_before ? endpoint+'&before=' + page.next_before : null;
  }
  if (laps.some(l=>l.id===initial)) selected.add(initial);
  else if (initial) comparing = false;
  if (ranking) {
    for (const lap of laps) {
      lap.setup = lap.setup_hash ? [lap.configuration?.split('/').pop() || lap.vehicle,
        lap.setup_hash.slice(0,12)].join(' · ') : lap.configuration;
    }
    filters();
  }
  for (const control of document.querySelectorAll('.filters input,.filters select')) control.disabled=false;
  render();
}
load().catch(() => {
  const retry=document.createElement('button');
  retry.textContent='Try again';
  retry.className='btn accent';
  retry.onclick=()=>location.reload();
  el('#empty').replaceChildren('Could not load recordings.',retry);
});
