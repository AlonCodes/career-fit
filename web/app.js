/* Career Fit UI. Talks to the FastAPI backend in app/main.py; all data comes from /api. */
'use strict';

const TRACKS = { data: 'Data', product: 'Product & Project', ai: 'Technical AI', ie: 'Industrial Eng.', other: 'Other' };
const SITES = { manual: ['+', 'Added by you', ''], linkedin: ['in', 'LinkedIn', 'Entry-level and internship searches'], alljobs: ['AJ', 'AllJobs', 'Guest job search'], jobmaster: ['JM', 'JobMaster', 'Guest job search'] };
const TRACK_CV = { data: 'C', ai: 'B', product: 'A', ie: 'A' };
const KIND = { skill: 'Skill', strength: 'Strength', project: 'Project', experience: 'Experience', education: 'Education', language: 'Language' };

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const band = s => s >= 80 ? 'green' : s >= 60 ? 'yellow' : 'red';
const ago = h => h < 1 ? 'now' : h < 24 ? Math.round(h) + 'h' : Math.round(h / 24) + 'd';
// SQLite's datetime('now') is UTC without a zone
const utc = s => s ? new Date(/T|Z/.test(s) ? s : s.replace(' ', 'T') + 'Z') : null;
const hoursSince = d => d ? (Date.now() - d.getTime()) / 3.6e6 : 1e6;
const spin = text => `<span class="spin"></span>${esc(text)}`;

async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.body !== undefined ? 'POST' : 'GET'), headers: {} };
  if (opts.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
  const r = await fetch(path, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Request failed (${r.status})`);
  return data;
}

/* ===================== State ===================== */
const st = {
  screen: 'jobs', track: 'all', sort: 'fit', q: '', sel: null, minScore: 40, scanTime: '08:00',
  jobs: [], counts: { scanned: 0, unscored: 0 }, settings: null, keywords: {}, reasons: [], cvs: {}, scan: null,
  profile: { facts: { experience: [], education: [], skill: [], language: [], strength: [], project: [] }, pending: [] },
};

/* ===================== Toast ===================== */
let toastTimer;
function toast(text, undo) {
  $('#toast-text').textContent = text;
  const u = $('#toast-undo');
  u.hidden = !undo; u.onclick = () => { undo(); $('#toast').classList.remove('show'); };
  $('#toast').classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').classList.remove('show'), undo ? 5000 : 3500);
}
const fail = e => toast(e.message || String(e));

/* ===================== Jobs ===================== */
function prepJob(j) {
  const seen = utc(j.first_seen), posted = j.posted_at ? new Date(j.posted_at) : seen;
  const a = j.analysis || {};
  return { ...j, a, hours: hoursSince(posted), isNew: j.status === 'new' && hoursSince(seen) < 24 };
}
async function loadJobs() {
  const d = await api('/api/jobs?min_score=0');
  st.jobs = d.jobs.map(prepJob); st.counts = d.counts;
  renderJobs();
}
// A job you added yourself always shows, whatever its score
const visibleJobs = () => st.jobs.filter(j => j.source === 'manual' || j.score >= st.minScore);

function renderJobs() {
  const base = visibleJobs();
  const counts = { all: base.length };
  for (const t in TRACKS) counts[t] = base.filter(j => j.track === t).length;
  $('#track-pills').innerHTML = [['all', 'All'], ...Object.entries(TRACKS)].filter(([k]) => k === 'all' || k !== 'other' || counts.other)
    .map(([k, v]) => `<button class="pill click ${st.track === k ? 'active' : ''}" data-track="${k}">${v}<span class="n">${counts[k]}</span></button>`).join('');

  const q = st.q.toLowerCase();
  const list = base.filter(j => (st.track === 'all' || j.track === st.track) &&
    (!q || [j.title, j.company, j.location, j.description, ...(j.a.keywords || [])].join(' ').toLowerCase().includes(q)));
  list.sort(st.sort === 'fit' ? (a, b) => b.score - a.score : (a, b) => a.hours - b.hours);

  const below = st.jobs.length - base.length;
  $('#list-note').textContent = `Showing ${list.length} of ${counts.all}` + (below ? ` · ${below} below min score` : '');
  const newCount = base.filter(j => j.isNew).length;
  $('#nav-jobs').textContent = newCount ? newCount + ' new' : '';
  if (st.screen === 'jobs' && !st.scan?.running)
    $('#meta').textContent = `${counts.all} matches · ${newCount} new today · ${st.counts.scanned} scanned` +
      (st.counts.unscored ? ` · ${st.counts.unscored} waiting to be scored` : '');

  if (!list.some(j => j.id === st.sel)) st.sel = list[0]?.id ?? null;
  const row = j => `<button class="row click ${j.id === st.sel ? 'active' : ''} ${j.status === 'applied' ? 'dim' : ''}" data-id="${j.id}">
      <div class="score ${band(j.score)}">${j.score}</div>
      <div style="min-width:0"><div class="row-title" dir="auto">${j.isNew ? '<span class="new-dot"></span>' : ''}${esc(j.title)}</div>
      <div class="row-sub" dir="auto">${esc(j.company || '?')}${j.location ? ' · ' + esc(j.location) : ''}</div></div>
      <div class="row-right">${j.status === 'applied' ? '<span class="badge green">Applied</span>' : `<span class="badge">${SITES[j.source]?.[1] || j.source}</span>`}<span class="row-time">${ago(j.hours)}</span></div>
    </button>`;
  let html = '';
  if (!st.jobs.length) html = startHtml();
  else if (!list.length) html = '<div class="empty">No jobs match. Try another filter or lower the minimum score in Settings.</div>';
  else if (st.sort === 'fit') {
    for (const [name, test] of [['STRONG FIT', s => s >= 80], ['PARTIAL FIT', s => s >= 60 && s < 80], ['WEAK FIT', s => s < 60]]) {
      const g = list.filter(j => test(j.score));
      if (g.length) html += `<div class="group-label">${name} · ${g.length}</div>` + g.map(row).join('');
    }
  } else {
    const today = list.filter(j => j.hours < 24), older = list.filter(j => j.hours >= 24);
    if (today.length) html += `<div class="group-label">TODAY · ${today.length}</div>` + today.map(row).join('');
    if (older.length) html += `<div class="group-label">EARLIER · ${older.length}</div>` + older.map(row).join('');
  }
  $('#rows').innerHTML = html;
  renderDetail();
}

function renderDetail() {
  const j = st.jobs.find(x => x.id === st.sel);
  if (!j) { $('#detail').innerHTML = '<div class="empty">Select a job to see why it fits.</div>'; return; }
  const a = j.a, cv = j.cv_version || 'A', b = a.breakdown || {};
  const applied = j.status === 'applied';
  const metric = (k, v) => `<div class="metric"><div class="k">${k}</div><div class="v">${v ?? '–'}</div><div class="bar"><i style="width:${v || 0}%;background:var(--${band(v || 0)})"></i></div></div>`;
  const point = (cls, mark) => p => `<li><span class="i ${cls}">${mark}</span><div>${esc(p.point)}<small>${esc(p.detail)}</small></div></li>`;
  const gates = (a.gates || []).map(g => `<li class="gate"><span class="i ${g.candidate_meets ? 'ok' : 'gap'}">${g.candidate_meets ? '✓' : '✗'}</span>
      <div>${esc(g.requirement)}${g.mandatory ? '' : '<span class="opt">advantage</span>'}<span class="q" dir="auto">“${esc(g.quote)}”</span></div></li>`).join('');
  const adj = a.adjustments || [];
  $('#detail').innerHTML = `
    <div class="detail-head">
      <div class="score ${band(j.score)}">${j.score}</div>
      <div><h2 dir="auto">${esc(j.title)}</h2><div class="company" dir="auto">${esc(j.company || '?')}${j.location ? ' · ' + esc(j.location) : ''}</div>
      <div class="tags">${j.is_student ? '<span class="badge green">Student role</span>' : '<span class="badge red">Not a student role</span>'}<span class="badge">${TRACKS[j.track] || j.track}</span><span class="badge">${SITES[j.source]?.[1] || j.source}</span>${j.isNew ? '<span class="badge blue">New</span>' : ''}</div>
      ${adj.map(x => `<div class="adjust ${x.startsWith('+') ? 'up' : ''}">${esc(x)}</div>`).join('')}</div>
    </div>
    <div class="detail-actions">
      <button class="btn btn-primary click" data-act="open" ${j.url ? '' : 'disabled title="No link was saved with this job"'}>Open posting ↗</button>
      <button class="btn btn-tertiary click ${applied ? 'done' : ''}" data-act="apply">${applied ? '✓ Applied' : 'Mark as applied'}</button>
      <div class="hidepick"><button class="btn btn-ghost click" data-act="hide">Not relevant ▾</button>
        <div class="reason-pop" id="reason-pop"><div class="pop-head">Why not relevant?</div>
          ${st.reasons.map(r => `<button class="click" data-act="reason" data-reason="${r.key}">${esc(r.label)}</button>`).join('')}
          <div class="pop-foot">Your reasons tune the ranking</div></div></div>
    </div>
    <div class="card"><h3>Send this CV</h3><div class="cv-pick"><div class="cv-file">${cv}</div>
      <div><div class="name">Version ${cv} – ${esc(st.cvs[cv]?.name || '')}</div><div class="why">${esc(a.cv_reason || '')}</div></div>
      <button class="btn btn-tertiary click" data-act="pdf">Open CV ${esc(j.cv_version || '')}</button><button class="btn btn-primary click" data-act="tailor">Tailor for this job</button></div></div>
    <div class="card"><h3>Fit breakdown</h3><div class="breakdown">${metric('Skills', b.skills)}${metric('Experience', b.experience)}${metric('Degree', b.degree)}${metric('Logistics', b.logistics)}</div></div>
    ${gates ? `<div class="card"><h3>Requirements</h3><ul>${gates}</ul></div>` : ''}
    ${(a.fits || []).length ? `<div class="card"><h3>Why it fits</h3><ul>${a.fits.map(point('ok', '✓')).join('')}</ul></div>` : ''}
    ${(a.gaps || []).length ? `<div class="card"><h3>Gaps to address</h3><ul>${a.gaps.map(point('gap', '!')).join('')}</ul></div>` : ''}
    <div class="card"><h3>Posting</h3>${a.summary ? `<p class="summary-line">${esc(a.summary)}</p>` : ''}<div class="posting" dir="auto"><p>${esc(j.description || 'Only the title is available. Open the posting for details.')}</p></div></div>`;
}

async function setStatus(j, status) {
  const d = await api(`/api/jobs/${j.id}/status`, { body: { status } });
  j.status = status; j.isNew = false;
  return d;
}

$('#track-pills').addEventListener('click', e => { const p = e.target.closest('.pill'); if (p) { st.track = p.dataset.track; renderJobs(); } });
$('#sort-seg').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  st.sort = b.dataset.sort; $('#sort-seg').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
  renderJobs(); $('#rows').scrollTop = 0;
});
$('#q').addEventListener('input', e => { st.q = e.target.value; renderJobs(); });
$('#rows').addEventListener('click', e => {
  const r = e.target.closest('.row'); if (!r) return;
  st.sel = +r.dataset.id; renderJobs();
  const j = st.jobs.find(x => x.id === st.sel);
  if (j?.status === 'new') setStatus(j, 'seen').then(renderJobs).catch(() => {});
});
$('#detail').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]'); if (!b) return;
  const j = st.jobs.find(x => x.id === st.sel); if (!j) return;
  const act = b.dataset.act;
  try {
    if (act === 'open' && j.url) window.open(j.url, '_blank', 'noopener');
    if (act === 'pdf') printCv(j.cv_version || Object.keys(st.cvs)[0]);
    if (act === 'tailor') { go('tailor'); tStart(j.id); }
    if (act === 'apply') {
      const before = (await api('/api/preferences')).applied;
      const d = await setStatus(j, j.status === 'applied' ? 'seen' : 'applied');
      if (d.rescored) await loadJobs(); else renderJobs();
      const p = d.preferences;
      // Mirrors app/preferences.py: boosts start from the 3rd applied job
      if (j.status === 'applied') toast(p && p.applied >= 3 && before < p.applied
        ? `Marked as applied · jobs like this now rank a little higher` : 'Marked as applied');
    }
    if (act === 'hide') { $('#reason-pop').classList.toggle('open'); e.stopPropagation(); }
    if (act === 'reason') {
      const r = b.dataset.reason, label = st.reasons.find(x => x.key === r).label;
      const before = (await api('/api/preferences')).penalties[r] || 0;
      const d = await api(`/api/jobs/${j.id}/dismiss`, { body: { reason: r } });
      const after = d.preferences.penalties[r] || 0;
      await loadJobs();
      toast(after > before ? `Hidden · “${label.toLowerCase()}” now weighs more in your ranking` : `Hidden “${j.title}”`,
        async () => { await api(`/api/jobs/${j.id}/dismiss`, { method: 'DELETE' }); st.sel = j.id; await loadJobs(); });
    }
  } catch (err) { fail(err); }
});
document.addEventListener('click', e => { if (!e.target.closest('.hidepick')) $('#reason-pop')?.classList.remove('open'); });
document.addEventListener('keydown', e => {
  if (e.target.matches('input, textarea, [contenteditable="true"]')) return;
  if (e.key === '/' && st.screen === 'jobs') { e.preventDefault(); $('#q').focus(); }
  if ((e.key === 'r' || e.key === 'R') && st.screen === 'jobs' && !e.ctrlKey && !e.metaKey) scanNow();
  if ((e.key === 'a' || e.key === 'A') && st.screen === 'jobs' && !e.ctrlKey && !e.metaKey) { e.preventDefault(); openAdd(); }
});

/* ===================== Add a job by pasting it ===================== */
function openAdd() {
  $('#add-modal').hidden = false; $('#add-text').focus();
}
function closeAdd() { if (!$('#add-go').disabled) $('#add-modal').hidden = true; }
$('#add-cancel').addEventListener('click', closeAdd);
$('#add-modal').addEventListener('click', e => { if (e.target.id === 'add-modal') closeAdd(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#add-modal').hidden) closeAdd(); });
$('#add-go').addEventListener('click', async () => {
  const text = $('#add-text').value.trim(), url = $('#add-url').value.trim();
  if (text.length < 80) { toast('Paste the whole posting: title, description and requirements'); return $('#add-text').focus(); }
  const b = $('#add-go'); b.disabled = true; b.innerHTML = spin('Reading and scoring…'); $('#add-cancel').disabled = true;
  try {
    const job = await api('/api/jobs/paste', { body: { text, url } });
    $('#add-text').value = ''; $('#add-url').value = '';
    b.disabled = false; $('#add-cancel').disabled = false; closeAdd();
    st.track = 'all'; st.q = ''; $('#q').value = '';
    await loadJobs(); st.sel = job.id; renderJobs();
    document.querySelector(`.row[data-id="${job.id}"]`)?.scrollIntoView({ block: 'center' });
    toast(`Added “${job.title}” · fit ${job.score}`);
  } catch (err) { fail(err); }
  finally { b.disabled = false; b.textContent = 'Add and score'; $('#add-cancel').disabled = false; }
});

/* ===================== Scanning ===================== */
let scanPoll;
async function scanNow() {
  if (st.scan?.running) return;
  try { await api('/api/scan', { method: 'POST' }); } catch (e) { return fail(e); }
  pollScan();
}
async function pollScan() {
  clearTimeout(scanPoll);
  const wasRunning = st.scan?.running;
  try { st.scan = await api('/api/scan'); } catch { return; }
  renderScan();
  if (st.scan.running) { scanPoll = setTimeout(pollScan, 2000); return; }
  if (wasRunning) {
    await loadJobs();
    const r = st.scan.result || {}, blocked = Object.entries(r.sources || {}).filter(([, v]) => v.error).map(([k]) => SITES[k]?.[1] || k);
    toast(`Scan finished · ${r.new || 0} new job${r.new === 1 ? '' : 's'}` + (r.scoring ? ` · ${r.scoring.scored} scored` : '') + (blocked.length ? ` · ${blocked.join(', ')} failed` : ''));
    if (st.screen === 'settings') renderSettings();
  }
}
function renderScan() {
  const s = st.scan || {};
  const b = $('#scan');
  if (b) {
    b.disabled = !!s.running;
    b.innerHTML = s.running ? spin('Scanning…') : 'Scan now <span class="kbd">R</span>';
  }
  if (s.running && st.screen === 'jobs') $('#meta').innerHTML = `<span class="scan-msg">${esc(s.message || 'Starting…')}</span>`;
  const finished = (s.last_by_source || []).map(x => utc(x.finished)).filter(Boolean).sort((a, b) => b - a)[0];
  if (s.running) $('#foot-scan').textContent = 'Scanning now…';
  else if (finished) {
    const sameDay = finished.toDateString() === new Date().toDateString();
    const hm = finished.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
    $('#foot-scan').textContent = `Last scan ${sameDay ? 'today' : finished.toLocaleDateString([], { day: 'numeric', month: 'short' })}, ${hm}`;
  }
}

/* ===================== Profile ===================== */
async function loadProfile() { st.profile = await api('/api/profile'); renderProfile(); }
function renderProfile(flashId) {
  const { facts, pending } = st.profile;
  const fact = f => `<div class="fact ${flashId === f.id ? 'flash' : ''}"><div><div class="t">${esc(f.text)}</div>${f.detail ? `<div class="d">${esc(f.detail)}</div>` : ''}</div><span class="src">${esc(f.sources.join(', '))}</span></div>`;
  const none = '<div class="review-empty" style="padding:6px 0">Nothing yet</div>';
  $('#f-experience').innerHTML = facts.experience.map(fact).join('') || none;
  $('#f-strengths').innerHTML = facts.strength.map(fact).join('') || none;
  $('#f-education').innerHTML = facts.education.map(fact).join('') || none;
  $('#f-languages').innerHTML = facts.language.map(fact).join('') || none;
  $('#f-projects').innerHTML = facts.project.map(fact).join('') || none;
  $('#f-skills').innerHTML = facts.skill.map(f => `<span class="chip ${flashId === f.id ? 'flash' : ''}" title="${esc(f.sources.join(', '))}">${esc(f.text)}<b>${f.sources.length}</b></span>`).join('') || none;
  const total = Object.values(facts).reduce((n, l) => n + l.length, 0);
  // Empty profile: start here. Otherwise: re-read the CVs to fill gaps (only new items are added)
  $('#import-t').textContent = total ? 'Missing something from your CVs?' : 'Your profile is empty';
  $('#import-d').textContent = total ? 'Re-read all three versions: anything not yet in your profile is added, nothing is removed.'
    : 'Start from your CVs: the agent reads all three versions and adds what they show. You can edit or remove anything later.';
  $('#import-cvs').textContent = total ? 'Re-read my CVs' : 'Import from my CVs';

  const n = pending.length;
  $('#review-title').classList.toggle('clear', !n);
  $('#review-text').textContent = n ? `${n} finding${n > 1 ? 's' : ''} waiting for your review` : 'All caught up';
  $('#nav-profile').textContent = n ? n + ' to review' : '';
  $('#review-list').innerHTML = n ? pending.map(p => `
    <div class="review-card" data-id="${p.id}">
      <div class="what">${esc(p.text)}</div>
      <div class="kind">${KIND[p.kind]} · from ${esc(p.sources.join(', '))}${p.merge ? ' · matches an existing item' : ''}</div>
      ${p.evidence ? `<p class="evidence" dir="auto">“${esc(p.evidence)}”</p>` : ''}
      <div class="review-actions">
        <button class="btn btn-primary click" data-act="ok">${p.merge ? 'Merge' : 'Approve'}</button>
        <button class="btn btn-tertiary click" data-act="edit">Edit</button>
        <button class="btn btn-ghost click" data-act="drop">Discard</button>
      </div>
    </div>`).join('') : '<div class="review-empty">New findings from your text and files show up here for you to confirm.</div>';
  if (st.screen === 'profile') $('#meta').textContent = `${total} facts in your profile`;
}
$('#review-list').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]'); if (!b) return;
  const card = b.closest('.review-card'), id = +card.dataset.id;
  const what = card.querySelector('.what');
  if (b.dataset.act === 'edit') {
    const editing = what.contentEditable === 'true';
    if (editing) { what.contentEditable = 'false'; b.textContent = 'Edit'; }
    else { what.contentEditable = 'true'; what.focus(); document.getSelection().selectAllChildren(what); b.textContent = 'Save'; }
    return;
  }
  card.classList.add('leaving');
  try {
    if (b.dataset.act === 'ok') {
      const d = await api(`/api/profile/facts/${id}/approve`, { body: { text: what.textContent.trim() } });
      st.profile = d; renderProfile(d.merged_into || d.id);
      toast(d.merged_into ? 'Merged with an existing item' : `Added to ${{ skill: 'Skills', strength: 'Strengths', project: 'Projects', experience: 'Experience', education: 'Education', language: 'Languages' }[d.kind]}`);
    } else {
      const d = await api(`/api/profile/facts/${id}`, { method: 'DELETE' });
      st.profile = d; renderProfile();
      const del = d.deleted;
      toast('Finding discarded', del && (async () => { st.profile = await api('/api/profile/facts/restore', { body: del }); renderProfile(); }));
    }
  } catch (err) { card.classList.remove('leaving'); fail(err); }
});
async function busy(btn, label, fn) {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = spin(label);
  try { return await fn(); } catch (e) { fail(e); } finally { btn.disabled = false; btn.innerHTML = old; }
}
$('#analyze').addEventListener('click', () => {
  const ta = $('#story'), text = ta.value.trim();
  if (text.length < 15) { ta.classList.remove('shake'); void ta.offsetWidth; ta.classList.add('shake'); ta.focus(); toast('Write a sentence or two first'); return; }
  busy($('#analyze'), 'Analyzing…', async () => {
    const d = await api('/api/profile/extract', { body: { text } });
    st.profile = d; ta.value = ''; renderProfile();
    toast(d.added ? `${d.added} finding${d.added > 1 ? 's' : ''} sent to review` : 'Nothing new found in that text');
  });
});
$('#import-cvs').addEventListener('click', () => busy($('#import-cvs'), 'Reading your CVs…', async () => {
  const d = await api('/api/profile/import-cvs', { method: 'POST' });
  st.profile = d; renderProfile(); toast(d.added ? `${d.added} new item${d.added > 1 ? "s" : ""} added from your CVs` : "Your profile already has everything your CVs show");
}));
const drop = $('#drop'), fileIn = $('#file');
drop.addEventListener('click', () => fileIn.click());
['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => handleFiles(e.dataTransfer.files));
fileIn.addEventListener('change', () => { handleFiles(fileIn.files); fileIn.value = ''; });
const readFile = f => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok({ name: f.name, data: r.result }); r.onerror = no; r.readAsDataURL(f); });
async function handleFiles(files) {
  if (!files.length) return;
  const label = drop.querySelector('b');
  label.textContent = 'Reading ' + [...files].map(f => f.name).join(', ') + '…';
  try {
    const d = await api('/api/profile/files', { body: await Promise.all([...files].map(readFile)) });
    st.profile = d; renderProfile();
    toast(`${d.added} finding${d.added === 1 ? '' : 's'} sent to review · files were not stored` + (d.unreadable.length ? ` · couldn't read ${d.unreadable.join(', ')}` : ''));
  } catch (e) { fail(e); } finally { label.textContent = 'Drop project files'; }
}

/* ===================== Settings ===================== */
let dirty = false;
const ABOUT = [['s-name', 'full_name'], ['s-email', 'email'], ['s-phone', 'phone'], ['s-linkedin', 'linkedin'], ['s-home', 'home'], ['s-campus', 'campus'], ['s-field', 'field'], ['s-far', 'far_places']];
function markDirty() { dirty = true; const s = $('#save'); if (s) s.disabled = false; }
async function loadSettings() {
  const d = await api('/api/settings');
  st.settings = d.settings; st.keywords = d.keywords;
  st.minScore = d.settings.min_score; st.scanTime = d.settings.scan_time;
  $('#min-score').value = st.minScore; $('#min-val').textContent = st.minScore; $('#time-val').textContent = st.scanTime;
  $('#t-student').classList.toggle('on', !!d.settings.student_only);
  $('#t-scan').classList.toggle('on', !!d.settings.scan_enabled);
  for (const [id, k] of ABOUT) $('#' + id).value = d.settings[k] || '';
  renderSettings();
}
function renderSettings() {
  const last = Object.fromEntries((st.scan?.last_by_source || []).map(x => [x.source, x]));
  $('#sources').innerHTML = Object.entries(SITES).map(([k, [icon, name, desc]]) => {
    const on = st.settings.sources[k] !== false, l = last[k];
    const badge = !on ? '<span class="badge">Off</span>' : !l ? '<span class="badge">Not run yet</span>'
      : l.error ? `<span class="badge yellow" title="${esc(l.error)}">${/429|block/i.test(l.error) ? 'Blocked by the site' : 'Failed'}</span>`
      : `<span class="badge green">OK · ${l.found} found</span>`;
    return `<div class="setting"><div class="site-icon">${icon}</div><div><div class="t">${name}</div><div class="d">${desc}</div></div>
      <div class="end">${badge}<button class="toggle click ${on ? 'on' : ''}" data-src="${k}"></button></div></div>`;
  }).join('');
  $('#tracks').innerHTML = ['data', 'ai', 'product', 'ie'].map(k => `<div class="setting" style="align-items:flex-start"><div style="width:150px;flex:none"><div class="t">${TRACKS[k]}</div><div class="d">CV version ${TRACK_CV[k]}</div></div>
    <div class="kw" data-track="${k}">${(st.keywords[k] || []).map(w => `<span class="chip ${w.fresh ? 'flash' : ''}" dir="auto" title="${w.auto ? 'Suggested from your profile' : 'Added by you'}">${w.auto ? '<span class="auto-dot"></span>' : ''}${esc(w.word)}<button class="x" data-id="${w.id}" title="Remove">×</button></span>`).join('')}<button class="chip add click">+ Add</button></div></div>`).join('');
  const on = Object.keys(SITES).filter(k => st.settings.sources[k] !== false).length;
  $('#foot-sources').textContent = on + ' source' + (on === 1 ? '' : 's');
}
$('#sources').addEventListener('click', e => {
  const t = e.target.closest('[data-src]'); if (!t) return;
  st.settings.sources[t.dataset.src] = st.settings.sources[t.dataset.src] === false; renderSettings(); markDirty();
});
$('#tracks').addEventListener('click', async e => {
  const kw = e.target.closest('.kw'); if (!kw) return;
  try {
    if (e.target.matches('.x')) { st.keywords = await api(`/api/keywords/${e.target.dataset.id}`, { method: 'DELETE' }); renderSettings(); toast('Keyword removed'); }
    if (e.target.matches('.add')) {
      const input = document.createElement('input'); input.placeholder = 'New keyword';
      e.target.replaceWith(input); input.focus();
      let done = false;
      const commit = async () => {
        if (done) return; done = true;
        const v = input.value.trim();
        if (v) { try { st.keywords = await api('/api/keywords', { body: { track: kw.dataset.track, word: v } }); } catch (err) { fail(err); } }
        renderSettings();
      };
      input.addEventListener('keydown', ev => { if (ev.key === 'Enter') commit(); if (ev.key === 'Escape') { done = true; renderSettings(); } });
      input.addEventListener('blur', commit);
    }
  } catch (err) { fail(err); }
});
$('#kw-refresh').addEventListener('click', () => busy($('#kw-refresh'), 'Reading profile…', async () => {
  const d = await api('/api/keywords/suggest', { method: 'POST' });
  st.keywords = d.keywords;
  for (const a of d.added) { const w = (st.keywords[a.track] || []).find(x => x.word === a.word); if (w) w.fresh = true; }
  renderSettings();
  toast(d.added.length ? `${d.added.length} new keyword${d.added.length > 1 ? 's' : ''} suggested from your profile` : 'Keywords are already up to date');
}));
document.querySelectorAll('.about input, .about textarea').forEach(t => t.addEventListener('input', markDirty));
document.querySelectorAll('[data-dirty]').forEach(t => t.addEventListener('click', () => { t.classList.toggle('on'); markDirty(); }));
async function saveSettings() {
  await api('/api/settings', { method: 'PUT', body: {
    student_only: $('#t-student').classList.contains('on'), scan_enabled: $('#t-scan').classList.contains('on'),
    scan_time: st.scanTime, min_score: st.minScore, sources: st.settings.sources,
    ...Object.fromEntries(ABOUT.map(([id, k]) => [k, $('#' + id).value.trim()])),
  } });
  dirty = false; $('#save').disabled = true; toast('Settings saved'); loadSetup();
  await loadJobs();      // "student positions only" changes which jobs the API returns
}

/* Time picker: 48 slots, 30-minute steps */
const times = Array.from({ length: 48 }, (_, i) => String(Math.floor(i / 2)).padStart(2, '0') + ':' + (i % 2 ? '30' : '00'));
function renderTimes() {
  const period = h => h < 6 ? 'Night' : h < 12 ? 'Morning' : h < 18 ? 'Afternoon' : 'Evening';
  let html = '', last = '';
  for (const t of times) {
    const p = period(+t.slice(0, 2));
    if (p !== last) { html += `<div class="period">${p}</div>`; last = p; }
    html += `<button class="click ${t === st.scanTime ? 'sel' : ''}" data-t="${t}">${t}</button>`;
  }
  $('#time-list').innerHTML = html;
}
$('#time-btn').addEventListener('click', e => {
  e.stopPropagation();
  const pop = $('#time-pop'); pop.classList.toggle('open');
  pop.classList.toggle('up', window.innerHeight - $('#time-btn').getBoundingClientRect().bottom < 290);
  if (pop.classList.contains('open')) { renderTimes(); const sel = $('#time-list .sel'); if (sel) $('#time-list').scrollTop = sel.offsetTop - 80; }
});
$('#time-list').addEventListener('click', e => {
  const b = e.target.closest('[data-t]'); if (!b) return;
  st.scanTime = b.dataset.t; $('#time-val').textContent = st.scanTime; $('#time-pop').classList.remove('open'); markDirty();
});
$('#time-btn').addEventListener('keydown', e => {
  if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
  e.preventDefault(); const i = times.indexOf(st.scanTime) + (e.key === 'ArrowDown' ? 1 : -1);
  st.scanTime = times[(i + 48) % 48]; $('#time-val').textContent = st.scanTime; markDirty();
  if ($('#time-pop').classList.contains('open')) renderTimes();
});
document.addEventListener('click', e => { if (!e.target.closest('.timepick')) $('#time-pop').classList.remove('open'); });
$('#min-score').addEventListener('input', e => { st.minScore = +e.target.value; $('#min-val').textContent = st.minScore; renderJobs(); markDirty(); });

/* ===================== Tailor CV ===================== */
// blocks: the CV as the server split it; pend: edits waiting for accept/reject; log: the chat
// base: working on the base CV itself (no job); fresh: new profile facts it doesn't show; after: where accepted inserts go
const T = { job: null, base: false, cv: 'A', blocks: [], pend: [], log: [], keywords: [], basePct: null, waiting: false, fresh: 0, updating: false, after: {} };
let tEid = 1;
const pct = list => list.length ? Math.round(100 * list.filter(x => x.status === 'match').length / list.length) : 0;

function tStart(jobId, cv) {
  const j = st.jobs.find(x => x.id === jobId) || visibleJobs().sort((a, b) => b.score - a.score)[0];
  if (!j) return tBase(cv);
  const letter = st.cvs[cv] ? cv : st.cvs[j.cv_version] ? j.cv_version : Object.keys(st.cvs)[0];
  if (!letter) { T.job = null; T.base = false; renderTailor(); return; }
  Object.assign(T, { job: j.id, base: false, cv: letter, blocks: [], pend: [], log: [], keywords: [], basePct: null, fresh: 0, updating: false, after: {} });
  setActions(); ask('');
}
// Improve a base CV itself: no job, changes are saved to the base
function tBase(cv, update) {
  const letter = st.cvs[cv] ? cv : Object.keys(st.cvs)[0];
  if (!letter) { T.job = null; T.base = false; renderTailor(); return; }
  Object.assign(T, { job: null, base: true, cv: letter, blocks: [], pend: [], log: [], keywords: [], basePct: null, fresh: 0, updating: false, after: {} });
  setActions();
  ask('').then(() => { if (update) updateBase(); });
}
async function updateBase() {
  const d = await api(`/api/cvs/${T.cv}/update-request`);
  T.updating = true;
  ask(d.message, `Update this CV with the ${T.fresh || 'new'} item${T.fresh === 1 ? '' : 's'} added to my profile since it was last updated.`);
}
// shown: what the chat displays for the user's message, when the message itself is long and generated
async function ask(message, shown) {
  if (T.waiting) return;
  if (message) T.log.push({ who: 'me', text: shown || message, sent: message });
  T.waiting = true; renderTailor();
  const job = T.job, cv = T.cv;
  try {
    const d = await api('/api/tailor/chat', { body: {
      job_id: T.base ? null : job, cv, blocks: T.blocks.length ? T.blocks : null, message,
      history: T.log.filter(m => m.who !== 'error').slice(0, message ? -1 : undefined).map(m => ({ who: m.who === 'me' ? 'user' : 'assistant', text: m.sent || m.text })),
    } });
    if (T.job !== job || T.cv !== cv) return;       // the user switched job or version meanwhile
    if (!T.blocks.length) T.blocks = d.blocks.map(b => ({ ...b }));
    if (d.keywords.length || !T.base) T.keywords = d.keywords;
    if (T.basePct === null && T.keywords.length) T.basePct = pct(T.keywords);
    if (d.new_facts !== undefined) T.fresh = d.new_facts;
    for (const e of d.edits) {
      const blk = T.blocks.find(b => b.id === e.block_id);
      if (!blk) continue;
      if (e.action !== 'insert_after') T.pend = T.pend.filter(p => !(p.id === e.block_id && p.action !== 'insert_after'));
      T.pend.push({ eid: tEid++, id: e.block_id, action: e.action || 'replace', type: e.line_type, old: blk.text, neu: e.new_text, kws: e.keywords || [], ev: e.evidence });
    }
    let text = d.reply;
    if (d.facts_sent) { text += `\n\nI sent ${d.facts_sent} new item${d.facts_sent > 1 ? 's' : ''} to your Profile review. Approve ${d.facts_sent > 1 ? 'them' : 'it'} there before I use ${d.facts_sent > 1 ? 'them' : 'it'} on a CV.`; loadProfile(); }
    T.log.push({ who: 'bot', text });
  } catch (e) {
    T.log.push({ who: 'error', text: e.message });
  } finally { T.waiting = false; renderTailor(); }
}
function refreshMatches() {
  // After an accept, a keyword the CV now contains counts as covered without asking the model again
  const words = T.blocks.map(b => b.text).join(' ').toLowerCase();
  for (const k of T.keywords) if (k.status === 'can' && words.includes(k.term.toLowerCase())) k.status = 'match';
}
function renderTailor(flashId) {
  const j = st.jobs.find(x => x.id === T.job);
  if (!j && !T.base) {
    $('#t-job-btn').innerHTML = '<span class="t">Nothing to tailor yet</span>';
    $('#t-cv').innerHTML = ''; $('#t-kw').innerHTML = ''; $('#t-pct').textContent = '–'; $('#t-from').textContent = '';
    $('#t-paper').innerHTML = ''; $('#t-log').innerHTML = '<div class="msg bot">Create a CV on the CVs screen first. Then you can tailor it to any job here.</div>';
    return;
  }
  const arrow = '<svg viewBox="0 0 24 24"><path d="m7 10 5 5 5-5"/></svg>';
  $('#t-job-btn').innerHTML = T.base
    ? `<span class="mini">CV</span><span class="t">No job: improving base CV ${T.cv} itself</span>${arrow}`
    : `<span class="mini ${band(j.score)}">${j.score}</span><span class="t" dir="auto">${esc(j.title)} · <span style="color:var(--mute)">${esc(j.company || '')}</span></span>${arrow}`;
  $('#t-cv').innerHTML = Object.keys(st.cvs).map(v => `<button class="click ${v === T.cv ? 'on' : ''}" data-cv="${v}" title="CV ${v} – ${esc(st.cvs[v]?.name || '')}">CV ${v}${j && v === j.cv_version && !T.base ? '<span class="rec"></span>' : ''}</button>`).join('');
  $('#t-quick').innerHTML = (T.base
    ? [T.fresh ? ['Update with new facts', `Update with ${T.fresh} new fact${T.fresh > 1 ? 's' : ''}`] : null,
       ['Sharpen my summary for this CV\'s focus', 'Sharpen the summary'], ['Make it fit one page', 'Fit one page']]
    : [['Suggest all edits', 'Suggest all edits'], ['Match the job title in my summary', 'Match the job title'], ['Why this CV version?', 'Why this version?']])
    .filter(Boolean).map(([q, label]) => `<button class="click" data-q="${esc(q)}">${esc(label)}</button>`).join('');
  const p = pct(T.keywords);
  $('#t-pct').textContent = T.keywords.length ? p + '%' : '–';
  $('#t-from').innerHTML = T.basePct !== null && p > T.basePct ? `<span class="up">▲ ${p - T.basePct}</span> <span>from ${T.basePct}% in the original</span>` : T.keywords.length ? `of the posting’s ${T.keywords.length} keywords` : '';
  $('#t-kw').innerHTML = T.keywords.map(x => x.status === 'match'
    ? `<span class="kwc match">✓ ${esc(x.term)}</span>`
    : `<button class="kwc ${x.status} click" data-kw="${esc(x.term)}" data-status="${x.status}" title="${x.status === 'can' ? esc('Backed by: ' + x.evidence) : 'Not in your profile'}">${x.status === 'can' ? (T.pend.some(q => q.kws.includes(x.term)) ? '… ' : '+ ') : ''}${esc(x.term)}</button>`).join('');
  $('#t-paper-note').textContent = `${T.base ? 'Base CV' : 'Preview'} · ${T.cv} – ${st.cvs[T.cv]?.name || ''}`;
  $('#t-pending-note').textContent = T.pend.length ? `${T.pend.length} suggested edit${T.pend.length > 1 ? 's' : ''} to review` : '';
  $('#t-paper').innerHTML = T.blocks.length ? paperHtml(true, flashId) : '<div style="color:#777">Loading the CV…</div>';
  $('#t-log').innerHTML = T.log.map(m => `<div class="msg ${m.who === 'me' ? 'me' : m.who === 'error' ? 'bot error' : 'bot'}" dir="auto">${esc(m.text).replace(/\n/g, '<br>')}</div>`).join('')
    + (T.waiting ? '<div class="msg bot"><span class="typing"><i></i><i></i><i></i></span></div>' : '');
  $('#t-log').scrollTop = 1e6;
  $('#t-send').disabled = T.waiting;
}
// The CV as HTML. With edits: pending changes are shown inline with Accept / Reject
function paperHtml(withEdits, flashId, blocks = T.blocks) {
  const tools = p => `<span class="edit-tools" title="${esc('Evidence: ' + (p.ev || 'removal'))}"><button data-acc="${p.eid}">Accept</button><button data-rej="${p.eid}">Reject</button></span>`;
  const line = b => {
    const p = withEdits && T.pend.find(x => x.id === b.id && x.action !== 'insert_after');
    let html;
    if (!p) html = esc(b.text);
    else if (p.action === 'remove') html = `<span class="rm">${esc(b.text)}</span>`;
    else if (p.neu.startsWith(p.old)) html = esc(p.old) + '<ins>' + esc(p.neu.slice(p.old.length)) + '</ins>';
    else html = '<del>' + esc(p.old) + '</del> <ins>' + esc(p.neu) + '</ins>';
    if (p) html += tools(p);
    return `<span class="${flashId === b.id ? 'accepted' : ''}">${html}</span>`;
  };
  const rows = [];
  for (const b of blocks) {
    rows.push({ type: b.type, html: line(b) });
    if (withEdits) for (const p of T.pend.filter(x => x.id === b.id && x.action === 'insert_after'))
      rows.push({ type: p.type || 'bullet', html: `<span class="newline"><ins>${esc(p.neu)}</ins></span>${tools(p)}` });
  }
  let out = '', inList = false;
  for (const r of rows) {
    if (r.type === 'bullet' && !inList) { out += '<ul>'; inList = true; }
    if (r.type !== 'bullet' && inList) { out += '</ul>'; inList = false; }
    out += r.type === 'name' ? `<h4>${r.html}</h4>` : r.type === 'contact' ? `<div class="contact">${r.html}</div>`
      : r.type === 'heading' ? `<h5>${r.html}</h5>` : r.type === 'role' ? `<div class="role">${r.html}</div>`
      : r.type === 'bullet' ? `<li>${r.html}</li>` : `<div class="para">${r.html}</div>`;
  }
  return out + (inList ? '</ul>' : '');
}
$('#t-job-btn').addEventListener('click', e => {
  e.stopPropagation();
  const pop = $('#t-job-pop');
  pop.innerHTML = `<button class="click ${T.base ? 'sel' : ''}" data-job="base"><span class="mini">CV</span><span>No job: improve the base CV itself</span></button>` + visibleJobs().sort((a, b) => b.score - a.score).map(j => `<button class="click ${j.id === T.job ? 'sel' : ''}" data-job="${j.id}"><span class="mini ${band(j.score)}">${j.score}</span><span dir="auto">${esc(j.title)}</span><span class="co" dir="auto">${esc(j.company || '')}</span></button>`).join('');
  pop.classList.toggle('open');
});
$('#t-job-pop').addEventListener('click', e => { const b = e.target.closest('[data-job]'); if (!b) return; $('#t-job-pop').classList.remove('open'); b.dataset.job === 'base' ? tBase(T.cv) : tStart(+b.dataset.job, T.cv); });
document.addEventListener('click', e => { if (!e.target.closest('.jobpick')) $('#t-job-pop').classList.remove('open'); });
$('#t-cv').addEventListener('click', e => { const b = e.target.closest('[data-cv]'); if (b && b.dataset.cv !== T.cv) T.base ? tBase(b.dataset.cv) : tStart(T.job, b.dataset.cv); });
$('#t-kw').addEventListener('click', e => {
  const b = e.target.closest('[data-kw]'); if (!b) return;
  const k = b.dataset.kw;
  if (b.dataset.status === 'miss') {
    T.log.push({ who: 'bot', text: `“${k}” isn’t in your profile, so I won’t put it on your CV. If you have real experience with it, tell me where you used it.` });
    return renderTailor();
  }
  ask(`Add "${k}" where my experience supports it.`);
});
$('#t-paper').addEventListener('click', e => {
  const a = e.target.closest('[data-acc]'), r = e.target.closest('[data-rej]');
  if (!a && !r) return;
  const eid = +(a || r).dataset[a ? 'acc' : 'rej'], p = T.pend.find(x => x.eid === eid);
  T.pend = T.pend.filter(x => x !== p);
  if (!a) return renderTailor();
  T.dirty = true;
  if (p.action === 'remove') { T.blocks = T.blocks.filter(b => b.id !== p.id); return renderTailor(); }
  if (p.action === 'insert_after') {
    // Several new lines after the same block keep their order: each goes after the previous one accepted there
    const anchor = T.after[p.id] && T.blocks.some(b => b.id === T.after[p.id]) ? T.after[p.id] : p.id;
    const nb = { id: 'n' + eid, type: p.type || 'bullet', text: p.neu };
    T.blocks.splice(T.blocks.findIndex(b => b.id === anchor) + 1, 0, nb);
    T.after[p.id] = nb.id;
    refreshMatches(); return renderTailor(nb.id);
  }
  T.blocks.find(b => b.id === p.id).text = p.neu; refreshMatches(); renderTailor(p.id);
});
$('#t-send').addEventListener('click', () => { const v = $('#t-input').value.trim(); if (v) { $('#t-input').value = ''; ask(v); } });
$('#t-input').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('#t-send').click(); } });
$('#t-quick').addEventListener('click', e => { const b = e.target.closest('[data-q]'); if (b) ask(b.dataset.q); });

// Opens the CV in a print window: "Save as PDF" in the print dialog makes the file
function printBlocks(blocks, title) {
  const w = window.open('', '_blank');
  if (!w) return toast('Allow pop-ups for this page to export');
  const css = [...document.styleSheets[0].cssRules].filter(r => r.selectorText?.startsWith('.paper')).map(r => r.cssText).join('\n');
  w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>${esc(title)}</title><style>
    @page { size: A4; margin: 14mm; } body { margin: 0; font-family: Inter, Arial, sans-serif; }
    ${css} .paper { box-shadow: none; border-radius: 0; padding: 0; background: #fff; }</style></head>
    <body><div class="paper">${paperHtml(false, null, blocks)}</div></body></html>`);
  w.document.close(); w.focus(); setTimeout(() => w.print(), 300);
}
function exportPdf() {
  if (T.pend.length) return toast('Accept or reject the suggested edits first');
  printBlocks(T.blocks, `${st.settings?.full_name || 'CV'} - ${st.cvs[T.cv]?.name || T.cv}`);
}
async function printCv(letter) {
  if (!letter) return toast('Create a CV first, on the CVs screen');
  try { const d = await api('/api/cvs/' + letter); printBlocks(d.blocks, `${st.settings?.full_name || 'CV'} - ${d.name}`); } catch (e) { fail(e); }
}
async function saveBase() {
  if (T.pend.length) return toast('Accept or reject the suggested edits first');
  st.cvs = await api(`/api/cvs/${T.cv}`, { method: 'PUT', body: { blocks: T.blocks, mark_seen: T.updating } });
  T.dirty = false; T.blocks = (await api('/api/cvs/' + T.cv)).blocks;
  if (T.updating) T.fresh = 0;
  T.updating = false; renderTailor(); renderCvs(); toast(`Saved to base CV ${T.cv}. Every tailored CV starts from this now.`);
}

/* ===================== CVs ===================== */
async function loadCvs() { st.cvs = await api('/api/cvs'); renderCvs(); }
function renderCvs() {
  const list = Object.entries(st.cvs);
  const news = list.reduce((n, [, v]) => n + (v.new_facts?.length ? 1 : 0), 0);
  $('#nav-cvs').textContent = news || '';
  $('#cv-list').innerHTML = list.length ? list.map(([k, v]) => `<div class="card cvcard" data-cv="${k}">
      <div class="head"><span class="letter">${k}</span><input class="nm" value="${esc(v.name)}" title="Rename"><span class="meta2">Updated ${utc(v.updated_at)?.toLocaleDateString([], { day: 'numeric', month: 'short' }) || ''}</span></div>
      <input class="fc" value="${esc(v.focus)}" placeholder="Roles it targets, e.g. student data analyst, BI student" title="Its focus: used when scoring and when improving it">
      ${v.new_facts?.length ? `<div class="news">${v.new_facts.length} new in your profile that this CV doesn't show: ${esc(v.new_facts.slice(0, 4).join(', '))}${v.new_facts.length > 4 ? '…' : ''}</div>` : ''}
      <div class="row-btns">
        ${v.new_facts?.length ? `<button class="btn btn-primary click" data-do="update">Update with new facts</button><button class="btn btn-ghost click" data-do="seen" title="Keep this CV as it is">Not needed</button>` : ''}
        <button class="btn btn-tertiary click" data-do="edit">Open and improve</button>
        <button class="btn btn-tertiary click" data-do="pdf">Export PDF</button>
        <button class="btn btn-ghost click" data-do="delete">Delete</button>
      </div></div>`).join('')
    : '<div class="card"><h3>No CVs yet</h3><p class="note" style="margin:0">Add a few things about yourself in Profile, then let the app suggest which CVs to make, or upload one you already have.</p></div>';
}
$('#cv-list').addEventListener('click', async e => {
  const b = e.target.closest('[data-do]'), card = e.target.closest('[data-cv]');
  if (!b || !card) return;
  const k = card.dataset.cv;
  try {
    // Set base mode before switching screens, so opening Tailor doesn't start on a job first
    if (b.dataset.do === 'edit' || b.dataset.do === 'update') { T.base = true; go('tailor'); tBase(k, b.dataset.do === 'update'); }
    if (b.dataset.do === 'pdf') printCv(k);
    if (b.dataset.do === 'seen') { st.cvs = await api('/api/cvs/' + k, { method: 'PUT', body: { mark_seen: true } }); renderCvs(); toast(`CV ${k} kept as it is`); }
    if (b.dataset.do === 'delete' && confirm(`Delete CV ${k} – ${st.cvs[k].name}? Jobs that recommend it will fall back to another CV.`)) {
      st.cvs = await api('/api/cvs/' + k, { method: 'DELETE' }); renderCvs(); loadSetup(); toast(`CV ${k} deleted`);
    }
  } catch (err) { fail(err); }
});
$('#cv-list').addEventListener('change', async e => {
  const card = e.target.closest('[data-cv]'); if (!card || e.target.tagName !== 'INPUT') return;
  const body = e.target.classList.contains('nm') ? { name: e.target.value } : { focus: e.target.value };
  try { st.cvs = await api('/api/cvs/' + card.dataset.cv, { method: 'PUT', body }); toast('Saved'); } catch (err) { fail(err); }
});
let cvTypes = [];
function renderTypes() {
  $('#cv-types').innerHTML = cvTypes.map((t, i) => `<div class="suggest"><div><div class="t">${esc(t.name)}</div><div class="d">${esc(t.focus)}</div>
    <div class="w">${esc(t.why)}</div></div><button class="btn btn-primary click" data-make="${i}">Create</button></div>`).join('');
}
$('#cv-suggest').addEventListener('click', () => busy($('#cv-suggest'), 'Reading your profile…', async () => {
  cvTypes = (await api('/api/cvs/suggest', { method: 'POST' })).types; renderTypes();
  if (!cvTypes.length) toast(Object.keys(st.cvs).length ? 'Your CVs already cover what your profile supports' : 'Add more about yourself in Profile first');
}));
async function makeCv(btn, name, focus) {
  return busy(btn, 'Writing your CV…', async () => {
    const d = await api('/api/cvs/create', { body: { name, focus } });
    st.cvs = d.cvs; renderCvs(); loadSetup();
    toast(`Created CV ${d.letter} – ${name}` + (d.dropped ? ` · ${d.dropped} line${d.dropped > 1 ? 's' : ''} left out: not backed by your profile` : ''));
    return d.letter;
  });
}
$('#cv-types').addEventListener('click', async e => {
  const b = e.target.closest('[data-make]'); if (!b) return;
  const t = cvTypes[+b.dataset.make];
  if (await makeCv(b, t.name, t.focus)) { cvTypes = cvTypes.filter(x => x !== t); renderTypes(); }
});
$('#cv-own').addEventListener('click', () => { $('#cv-own-form').hidden = !$('#cv-own-form').hidden; $('#cv-own-name').focus(); });
$('#cv-own-go').addEventListener('click', async () => {
  const name = $('#cv-own-name').value.trim(), focus = $('#cv-own-focus').value.trim();
  if (!name) return $('#cv-own-name').focus();
  if (await makeCv($('#cv-own-go'), name, focus)) { $('#cv-own-name').value = ''; $('#cv-own-focus').value = ''; $('#cv-own-form').hidden = true; }
});
$('#cv-upload').addEventListener('click', () => $('#cv-file').click());
$('#cv-file').addEventListener('change', () => {
  const f = $('#cv-file').files[0]; $('#cv-file').value = '';
  if (!f) return;
  busy($('#cv-upload'), 'Reading ' + f.name + '…', async () => {
    const { data } = await readFile(f);
    const d = await api('/api/cvs/import', { body: { filename: f.name, data } });
    st.cvs = d.cvs; renderCvs(); loadProfile(); loadSetup();
    toast(d.note || `Added as CV ${d.letter}` + (d.facts_added ? ` · ${d.facts_added} items added to your profile` : ''));
  });
});

/* ===================== First run ===================== */
async function loadSetup() {
  st.setup = await api('/api/setup');
  $('#onboard').hidden = st.setup.has_key;
  if (st.screen === 'jobs') renderJobs();
}
function startHtml() {
  const s = st.setup || {};
  const steps = [
    [s.about, 'Tell it who you are', 'Settings › About you: name, major, where you live and study', 'settings'],
    [s.facts >= 5, 'Build your profile', 'Write about your experience and projects, or upload files', 'profile'],
    [s.cvs > 0, 'Create your CVs', 'The app suggests which CVs to make, or upload one you have', 'cvs'],
    [false, 'Find jobs', 'Search the job sites for student positions', 'scan'],
  ];
  const next = steps.findIndex(x => !x[0]);
  return `<div class="start"><h3>Let's get you set up</h3><p class="sub">Four steps, all in the app. You can come back to any of them later.</p>
    ${steps.map(([done, t, d, to], i) => `<div class="step ${done ? 'done' : ''}"><span class="n">${done ? '✓' : i + 1}</span><div><div class="t">${t}</div><div class="d">${d}</div></div>
      ${done ? '' : `<button class="btn ${i === next ? 'btn-primary' : 'btn-tertiary'} click" data-start="${to}">${to === 'scan' ? 'Scan now' : 'Open'}</button>`}</div>`).join('')}</div>`;
}
$('#rows').addEventListener('click', e => {
  const b = e.target.closest('[data-start]'); if (!b) return;
  b.dataset.start === 'scan' ? scanNow() : go(b.dataset.start);
});
$('#ob-go').addEventListener('click', () => busy($('#ob-go'), 'Checking the key…', async () => {
  $('#ob-msg').textContent = '';
  try { await api('/api/setup/key', { body: { key: $('#ob-key').value } }); }
  catch (e) { $('#ob-msg').textContent = e.message; return; }
  $('#ob-key').value = ''; await loadSetup(); toast('Key saved. Start with the steps on the Jobs screen.');
}));
$('#ob-key').addEventListener('keydown', e => { if (e.key === 'Enter') $('#ob-go').click(); });

/* ===================== Navigation ===================== */
const ACTIONS = {
  jobs: '<button class="btn btn-tertiary click" id="add-job">+ Add job <span class="kbd">A</span></button><button class="btn btn-tertiary click" id="scan">Scan now <span class="kbd">R</span></button>',
  profile: '<button class="btn btn-tertiary click" id="export">Export as text</button>',
  settings: '<button class="btn btn-primary click" id="save" disabled>Save changes</button>',
  tailor: '<button class="btn btn-tertiary click" id="t-draft">Save as draft</button><button class="btn btn-primary click" id="t-pdf">Export PDF</button>',
  tailorBase: '<button class="btn btn-tertiary click" id="t-pdf">Export PDF</button><button class="btn btn-primary click" id="t-save">Save to base CV</button>',
  cvs: '',
};
const TITLES = { jobs: 'Jobs', profile: 'Profile', cvs: 'CVs', tailor: 'Tailor CV', settings: 'Settings' };
function setActions() { if (st.screen === 'tailor') $('#actions').innerHTML = T.base ? ACTIONS.tailorBase : ACTIONS.tailor; }
function go(key) {
  st.screen = key;
  document.querySelectorAll('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.screen === key));
  document.querySelectorAll('.screen').forEach(s => s.classList.toggle('active', s.id === 'screen-' + key));
  $('#title').textContent = TITLES[key];
  $('#meta').textContent = key === 'settings' ? 'Changes apply from the next scan' : key === 'tailor' ? 'Rewords your CV with facts from your profile, never new ones' : key === 'cvs' ? 'General versions of your CV, built from your profile' : '';
  $('#actions').innerHTML = ACTIONS[key]; setActions();
  if (key === 'settings') { if (dirty) $('#save').disabled = false; renderSettings(); }
  if (key === 'tailor' && T.job === null && !T.base) tStart(st.sel);
  if (key === 'cvs') loadCvs().catch(fail);
  renderJobs(); renderProfile(); renderScan();
}
document.querySelectorAll('.nav-item').forEach(b => b.addEventListener('click', () => go(b.dataset.screen)));
$('#actions').addEventListener('click', async e => {
  try {
    if (e.target.closest('#scan')) scanNow();
    if (e.target.closest('#add-job')) openAdd();
    if (e.target.closest('#export')) window.open('/api/profile/export', '_blank', 'noopener');
    if (e.target.closest('#save')) await saveSettings();
    if (e.target.closest('#t-draft')) {
      if (!T.blocks.length) return;
      await api('/api/tailor/drafts', { body: { job_id: T.job, cv: T.cv, blocks: T.blocks } });
      toast(`Saved as a draft · version ${T.cv} for ${st.jobs.find(x => x.id === T.job)?.company || 'this job'}`);
    }
    if (e.target.closest('#t-pdf')) exportPdf();
    if (e.target.closest('#t-save')) await saveBase();
  } catch (err) { fail(err); }
});
window.addEventListener('beforeunload', e => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });

/* ===================== Start ===================== */
(async () => {
  try {
    const [cvs, reasons] = await Promise.all([api('/api/cvs'), api('/api/dismiss-reasons'), loadSetup()]);
    st.cvs = cvs; st.reasons = reasons; renderCvs();
    await loadSettings();
    await Promise.all([loadJobs(), loadProfile(), pollScan()]);
    go('jobs');
    if (st.scan?.running) pollScan();
  } catch (e) {
    $('#rows').innerHTML = `<div class="empty">Can't reach the app's server. Start it with <b>start.bat</b>, then reload.<br><small>${esc(e.message)}</small></div>`;
  }
})();
