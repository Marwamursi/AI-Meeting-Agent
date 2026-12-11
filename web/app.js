(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;

  function h(tag, props = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === 'class') n.className = v;
      else if (k === 'text') n.textContent = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) n.setAttribute(k, v);
    }
    kids.flat().forEach(c => c != null && n.append(c.nodeType ? c : document.createTextNode(c)));
    return n;
  }

  async function api(path, opts) {
    const res = await fetch(path, opts);
    if (res.status === 401 && path !== '/api/login') { location.href = '/login.html'; throw new Error('Sign in required'); }
    let data = null;
    try { data = await res.json(); } catch (_) {}
    if (!res.ok) throw new Error((data && (data.detail || data.error)) || `Request failed (${res.status})`);
    return data;
  }

  /* ---------- nav, wave, reveal, count-up ---------- */
  const nav = $('#nav');
  addEventListener('scroll', () => nav.classList.toggle('scrolled', scrollY > 8), { passive: true });

  const wave = $('#wave');
  const bars = 46;
  for (let i = 0; i < bars; i++) {
    const x = i / (bars - 1);
    const envelope = Math.sin(x * Math.PI) ** 1.4;
    const bar = h('i');
    bar.style.setProperty('--h', `${14 + envelope * 84}%`);
    bar.style.setProperty('--t', `${1.1 + (i % 7) * 0.18}s`);
    bar.style.setProperty('--dl', `${-(i % 9) * 0.17}s`);
    wave.append(bar);
  }

  function countUp(el, to, ms = 1100) {
    if (reduce) { el.textContent = to; return; }
    const start = performance.now();
    const tick = now => {
      const p = Math.min(1, (now - start) / ms);
      el.textContent = Math.round(to * (1 - Math.pow(1 - p, 3)));
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  $$('[data-count]').forEach(el => setTimeout(() => countUp(el, +el.dataset.count), 700));

  const io = new IntersectionObserver(entries => {
    entries.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } });
  }, { threshold: 0.12 });
  $$('.reveal').forEach(el => io.observe(el));

  /* ---------- server status ---------- */
  async function checkServer() {
    const box = $('#server');
    try {
      await api('/health');
      box.className = 'server up'; $('#server-text').textContent = 'Server connected';
    } catch (_) {
      box.className = 'server down'; $('#server-text').textContent = 'Server offline';
    }
  }
  checkServer(); setInterval(checkServer, 10000);

  api('/api/session').then(s => {
    if (!s.auth) return;
    const b = $('#signout'); b.hidden = false;
    b.addEventListener('click', async () => { await fetch('/api/logout', { method: 'POST' }); location.href = '/login.html'; });
  }).catch(() => {});

  /* ---------- tabs ---------- */
  const tabs = $$('.tab');
  const ink = $('#tab-ink');
  let activeTab = 'upload';
  let pollTimer = null;

  function moveInk() {
    const t = $('.tab.active');
    ink.style.left = t.offsetLeft + 'px';
    ink.style.width = t.offsetWidth + 'px';
  }
  function showTab(name) {
    activeTab = name;
    tabs.forEach(t => {
      const on = t.dataset.tab === name;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on);
    });
    $$('.panel').forEach(p => { p.hidden = p.id !== 'panel-' + name; });
    moveInk();
    clearInterval(pollTimer);
    if (name === 'bot') { loadBots(); pollTimer = setInterval(loadBots, 5000); }
    if (name === 'zoom') { loadZoom(); pollTimer = setInterval(loadZoom, 4000); }
    if (name === 'history') loadHistory();
  }
  tabs.forEach(t => t.addEventListener('click', () => showTab(t.dataset.tab)));
  addEventListener('resize', moveInk);
  document.fonts && document.fonts.ready.then(moveInk);
  moveInk();

  /* ---------- report rendering ---------- */
  function reportText(r) {
    const L = ['MEETING SUMMARY', r.summary || 'None mentioned.', '', 'KEY DECISIONS'];
    L.push(...(r.decisions.length ? r.decisions.map(d => '- ' + d) : ['None mentioned.']), '', 'ACTION ITEMS');
    if (r.action_items.length) r.action_items.forEach(a => L.push(`- Person responsible: ${a.person}`, `  Task: ${a.task}`, `  Deadline: ${a.deadline}`));
    else L.push('None mentioned.');
    L.push('', 'OPEN QUESTIONS', ...(r.open_questions.length ? r.open_questions.map(q => '- ' + q) : ['None mentioned.']));
    return L.join('\n');
  }

  function renderReport(target, r, { title, transcript } = {}) {
    target.replaceChildren();
    const list = (items) => items.length
      ? h('ul', {}, items.map(t => h('li', { dir: 'auto', text: t })))
      : h('p', { class: 'empty', text: 'None mentioned.' });

    const dl = h('button', { class: 'btn ghost small', type: 'button', onclick: () => {
      const a = h('a', { href: URL.createObjectURL(new Blob([reportText(r)], { type: 'text/plain' })), download: 'meeting_report.txt' });
      document.body.append(a); a.click(); a.remove();
    } }, 'Download report');

    const metric = (label, n) => {
      const b = h('b', { text: '0' });
      setTimeout(() => countUp(b, n, 900), 250);
      return h('div', { class: 'metric' }, h('span', { text: label }), b);
    };

    const rows = r.action_items.map(a => h('tr', {},
      h('td', { dir: 'auto', text: a.person }), h('td', { dir: 'auto', text: a.task }),
      h('td', {}, h('span', { class: 'tag', text: a.deadline || 'Not mentioned' }))));

    const root = h('div', { class: 'report' },
      h('div', { class: 'r-head', style: '--i:0' }, h('h3', { text: title || 'Meeting report' }), dl),
      h('div', { class: 'metrics', style: '--i:1' },
        metric('Decisions', r.decisions.length), metric('Action items', r.action_items.length), metric('Open questions', r.open_questions.length)),
      h('div', { class: 'block', style: '--i:2' }, h('h4', { text: 'Summary' }), h('p', { dir: 'auto', text: r.summary || 'None mentioned.' })),
      h('div', { class: 'two', style: '--i:3' },
        h('div', { class: 'block' }, h('h4', { text: 'Key decisions' }), list(r.decisions)),
        h('div', { class: 'block' }, h('h4', { text: 'Open questions' }), list(r.open_questions))),
      h('div', { class: 'block', style: '--i:4' }, h('h4', { text: 'Action items' }),
        rows.length ? h('div', { class: 'tbl' }, h('table', {},
          h('thead', {}, h('tr', {}, h('th', { text: 'Person' }), h('th', { text: 'Task' }), h('th', { text: 'Deadline' }))),
          h('tbody', {}, rows))) : h('p', { class: 'empty', text: 'None mentioned.' })));
    if (transcript && transcript.trim())
      root.append(h('details', { class: 'block', style: '--i:5' }, h('summary', { text: 'Transcript' }), h('pre', { text: transcript })));
    target.append(root);
  }

  /* ---------- upload ---------- */
  const drop = $('#drop'), fileInput = $('#file');
  const progress = $('#progress'), barFill = $('#bar-fill'), barEl = $('.bar');
  const STAGES = ['upload', 'transcribing', 'analyzing', 'done'];
  const STAGE_TEXT = { upload: 'Uploading…', transcribing: 'Transcribing…', analyzing: 'Analyzing…', done: 'Done' };

  function setStage(stage, pct) {
    const idx = STAGES.indexOf(stage);
    $$('#stages li').forEach((li, i) => {
      li.classList.toggle('done', i < idx || stage === 'done');
      li.classList.toggle('active', i === idx && stage !== 'done');
    });
    $('#p-state').textContent = STAGE_TEXT[stage] || stage;
    barFill.style.width = pct + '%';
    barEl.classList.toggle('busy', stage === 'transcribing' || stage === 'analyzing');
  }
  function fail(msg) {
    barEl.classList.remove('busy');
    $('#p-state').textContent = 'Failed';
    const e = $('#p-error'); e.hidden = false; e.textContent = msg;
  }

  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', e => { if (e.dataTransfer.files[0]) startUpload(e.dataTransfer.files[0]); });
  fileInput.addEventListener('change', () => { if (fileInput.files[0]) startUpload(fileInput.files[0]); });

  function startUpload(file) {
    $('#result').replaceChildren();
    $('#p-error').hidden = true;
    progress.hidden = false;
    $('#p-name').textContent = file.name;
    setStage('upload', 2);

    const fd = new FormData(); fd.append('file', file);
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload');
    xhr.upload.onprogress = e => { if (e.lengthComputable) setStage('upload', 2 + (e.loaded / e.total) * 23); };
    xhr.onerror = () => fail('Could not reach the server. Is it running?');
    xhr.onload = () => {
      let data = {}; try { data = JSON.parse(xhr.responseText); } catch (_) {}
      if (xhr.status === 401) { location.href = '/login.html'; return; }
      if (xhr.status !== 200) return fail(data.detail || `Upload failed (${xhr.status})`);
      pollJob(data.job_id, file.name);
    };
    xhr.send(fd);
  }

  async function pollJob(id, name) {
    const pct = { queued: 25, transcribing: 45, analyzing: 75 };
    try {
      for (;;) {
        const job = await api('/api/jobs/' + id);
        if (job.stage === 'error') return fail(job.error || 'Processing failed.');
        if (job.stage === 'done') {
          setStage('done', 100);
          renderReport($('#result'), job.report, { title: name, transcript: job.transcript });
          $('#result').scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
          return;
        }
        setStage(job.stage === 'queued' ? 'transcribing' : job.stage, pct[job.stage] || 30);
        await new Promise(r => setTimeout(r, 1500));
      }
    } catch (err) { fail(err.message); }
  }

  /* ---------- in-browser recorder ---------- */
  const rec = {
    el: $('#rec'), timer: $('#rec-timer'), msg: $('#rec-msg'), meter: $('#meter'),
    start: $('#rec-start'), pause: $('#rec-pause'), stop: $('#rec-stop'),
    review: $('#rec-review'), audio: $('#rec-audio'), opts: $('#rec-opts'),
    recorder: null, chunks: [], ctx: null, streams: [], blob: null, mime: '',
    t0: 0, elapsed: 0, tick: null, raf: null,
  };
  for (let i = 0; i < 40; i++) rec.meter.append(h('i'));
  const meterBars = $$('i', rec.meter);
  const recNote = (text, cls = '') => { rec.msg.className = 'msg ' + cls; rec.msg.textContent = text; };
  const fmt = ms => { const s = Math.floor(ms / 1000); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
    rec.start.disabled = true;
    recNote('Recording isn\'t supported in this browser. Use Chrome or Edge on a computer.', 'bad');
  } else if (!navigator.mediaDevices.getDisplayMedia) {
    $('#rec-tab').checked = false; $('#rec-tab').disabled = true;
  }

  function pickMime() {
    return ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'].find(m => MediaRecorder.isTypeSupported(m)) || '';
  }

  function drawMeter(analyser) {
    const data = new Uint8Array(analyser.fftSize);
    const loop = () => {
      analyser.getByteTimeDomainData(data);
      let sum = 0; for (const v of data) { const d = (v - 128) / 128; sum += d * d; }
      const level = Math.min(1, Math.sqrt(sum / data.length) * 4);
      meterBars.forEach((b, i) => {
        const wobble = 0.55 + 0.45 * Math.sin(performance.now() / 140 + i * 0.7);
        b.style.height = Math.max(6, level * wobble * 100) + '%';
      });
      rec.raf = requestAnimationFrame(loop);
    };
    loop();
  }

  function cleanupStreams() {
    rec.streams.forEach(st => st.getTracks().forEach(t => t.stop()));
    rec.streams = [];
    if (rec.ctx) { rec.ctx.close().catch(() => {}); rec.ctx = null; }
    cancelAnimationFrame(rec.raf); clearInterval(rec.tick);
    meterBars.forEach(b => { b.style.height = ''; });
    rec.el.classList.remove('live');
  }

  async function startRecording() {
    const wantMic = $('#rec-mic').checked, wantTab = $('#rec-tab').checked;
    if (!wantMic && !wantTab) return recNote('Choose at least one audio source.', 'bad');
    recNote(''); rec.review.hidden = true; rec.blob = null; rec.chunks = [];
    try {
      const audioTracks = [];
      if (wantTab) {
        const display = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
        rec.streams.push(display);
        const tracks = display.getAudioTracks();
        if (!tracks.length) {
          cleanupStreams();
          return recNote('No audio was shared. Pick a tab and tick "Share tab audio" (Chrome/Edge).', 'bad');
        }
        audioTracks.push(...tracks);
        display.getVideoTracks()[0].addEventListener('ended', () => { if (rec.recorder && rec.recorder.state !== 'inactive') stopRecording(); });
      }
      if (wantMic) {
        const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
        rec.streams.push(mic); audioTracks.push(...mic.getAudioTracks());
      }
      rec.ctx = new AudioContext();
      const dest = rec.ctx.createMediaStreamDestination();
      const analyser = rec.ctx.createAnalyser(); analyser.fftSize = 512;
      audioTracks.forEach(t => {
        const src = rec.ctx.createMediaStreamSource(new MediaStream([t]));
        src.connect(dest); src.connect(analyser);
      });
      rec.mime = pickMime();
      rec.recorder = new MediaRecorder(dest.stream, rec.mime ? { mimeType: rec.mime } : undefined);
      rec.recorder.ondataavailable = e => { if (e.data.size) rec.chunks.push(e.data); };
      rec.recorder.onstop = finishRecording;
      rec.recorder.start(1000);
      rec.t0 = performance.now(); rec.elapsed = 0;
      rec.tick = setInterval(() => { rec.timer.textContent = fmt(rec.elapsed + (rec.recorder.state === 'recording' ? performance.now() - rec.t0 : 0)); }, 250);
      drawMeter(analyser);
      rec.el.classList.add('live');
      rec.start.hidden = true; rec.pause.hidden = false; rec.stop.hidden = false; rec.opts.style.opacity = .5;
      recNote('Recording…');
    } catch (err) {
      cleanupStreams();
      recNote(err.name === 'NotAllowedError' ? 'Permission was denied. Allow the microphone or screen share and try again.' : err.message, 'bad');
    }
  }

  function togglePause() {
    if (!rec.recorder) return;
    if (rec.recorder.state === 'recording') {
      rec.recorder.pause(); rec.elapsed += performance.now() - rec.t0;
      rec.pause.textContent = 'Resume'; rec.el.classList.remove('live'); recNote('Paused');
    } else if (rec.recorder.state === 'paused') {
      rec.recorder.resume(); rec.t0 = performance.now();
      rec.pause.textContent = 'Pause'; rec.el.classList.add('live'); recNote('Recording…');
    }
  }

  function stopRecording() {
    if (rec.recorder && rec.recorder.state !== 'inactive') rec.recorder.stop();
  }

  function finishRecording() {
    const type = rec.recorder.mimeType || rec.mime || 'audio/webm';
    cleanupStreams();
    rec.start.hidden = false; rec.pause.hidden = true; rec.stop.hidden = true;
    rec.pause.textContent = 'Pause'; rec.opts.style.opacity = 1;
    rec.blob = new Blob(rec.chunks, { type });
    if (rec.blob.size < 2000) { rec.blob = null; return recNote('That recording was empty. Try again.', 'bad'); }
    rec.audio.src = URL.createObjectURL(rec.blob);
    rec.review.hidden = false;
    recNote('Recording ready (' + (rec.blob.size / 1048576).toFixed(1) + ' MB). Listen, then analyze it.', 'ok');
  }

  function sendRecording() {
    if (!rec.blob) return;
    const ext = rec.blob.type.includes('mp4') ? '.m4a' : '.webm';
    const stamp = new Date().toISOString().slice(0, 16).replace(/[T:]/g, '-');
    const file = new File([rec.blob], 'recording-' + stamp + ext, { type: rec.blob.type });
    rec.review.hidden = true; recNote('');
    startUpload(file);
  }
  function discardRecording() {
    rec.blob = null; rec.review.hidden = true; recNote('');
    rec.audio.removeAttribute('src'); rec.timer.textContent = '00:00';
  }

  rec.start.addEventListener('click', startRecording);
  rec.pause.addEventListener('click', togglePause);
  rec.stop.addEventListener('click', stopRecording);
  $('#rec-send').addEventListener('click', sendRecording);
  $('#rec-discard').addEventListener('click', discardRecording);
  addEventListener('beforeunload', e => { if (rec.recorder && rec.recorder.state !== 'inactive') { e.preventDefault(); e.returnValue = ''; } });

  /* ---------- bot ---------- */
  const statusPill = (s, label) => {
    const ok = s === 'done';
    const bad = ['fatal', 'error', 'recording_permission_denied'].includes(s) || s.startsWith('error') || (s.startsWith('done') && !ok);
    return h('span', { class: 'pill' + (ok ? ' ok' : bad ? ' bad' : ''), text: label || s.replace(/_/g, ' ') });
  };

  // Platforms come from the server (platforms.py) so the rules live in one place.
  let platforms = [];
  api('/bot/platforms').then(list => {
    platforms = list.map(p => ({ ...p, re: new RegExp(p.host, 'i') }));
    $('#platforms').replaceChildren(...platforms.map(p =>
      h('li', { 'data-id': p.id }, p.name, p.beta ? h('sup', { text: 'beta' }) : null)));
    detectLink();
  }).catch(() => {});

  const withScheme = v => (v && !/^[a-z][a-z0-9+.-]*:\/\//i.test(v) ? 'https://' + v : v);
  function platformOf(link) {
    let host;
    try { host = new URL(link).hostname; } catch (_) { return undefined; }
    return platforms.find(p => p.re.test(host)) || null;
  }
  function detectLink() {
    const raw = $('#bot-link').value.trim();
    const out = $('#bot-detect');
    const p = raw && platforms.length ? platformOf(withScheme(raw)) : undefined;
    $$('#platforms li').forEach(li => li.classList.toggle('on', !!p && li.dataset.id === p.id));
    if (!raw || p === undefined) { out.className = 'detect'; out.textContent = ''; return; }
    if (p) { out.className = 'detect ok'; out.textContent = p.name + ' link' + (p.beta ? ' (beta support)' : ''); return; }
    out.className = 'detect bad';
    out.textContent = 'The bot can\'t join this platform. Use "Record a meeting here" in the Upload tab instead.';
  }
  $('#bot-link').addEventListener('input', detectLink);

  async function openReport(name) {
    showTab('history');
    await loadHistory();  // so the list is ready and the item can be highlighted
    const stamp = name.replace(/^meeting_/, '').replace(/\.[^.]+$/, '');
    openHistory({ name, stamp }, $('#hist-list'));
    $('#app').scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' });
  }

  async function loadBots() {
    const box = $('#bot-list');
    try {
      const jobs = await api('/bot/status');
      const ids = Object.keys(jobs).reverse();
      box.replaceChildren(...(ids.length ? ids.map(id => {
        const j = jobs[id];
        const note = j.detail || (j.status === 'done' ? '' : j.result) || '';
        return h('div', { class: 'row' },
          h('div', { class: 'r-main' },
            j.platform ? h('span', { class: 'r-plat', text: j.platform }) : null,
            h('b', { text: j.meeting_url }),
            note ? h('small', { text: note }) : null),
          h('div', { class: 'r-side' },
            statusPill(j.status, j.label),
            j.report ? h('button', { class: 'link-btn', type: 'button', text: 'Open report', onclick: () => openReport(j.report) }) : null));
      }) : [h('p', { class: 'empty', text: 'No bot sessions yet.' })]));
    } catch (_) { box.replaceChildren(h('p', { class: 'empty', text: 'Server not reachable.' })); }
  }
  $('#bot-form').addEventListener('submit', async e => {
    e.preventDefault();
    const input = $('#bot-link');
    input.value = withScheme(input.value.trim());
    detectLink();
    const msg = $('#bot-msg'); msg.className = 'msg'; msg.textContent = 'Sending…';
    try {
      const d = await api('/bot/join', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ meeting_url: input.value, bot_name: $('#bot-name').value.trim() || 'AI Meeting Assistant' }) });
      msg.className = 'msg ok'; msg.textContent = `Bot is joining the ${d.platform || ''} meeting. Admit it if there is a waiting room.`.replace('  ', ' ');
      loadBots();
    } catch (err) { msg.className = 'msg bad'; msg.textContent = err.message; }
  });

  /* ---------- zoom live ---------- */
  function zoomId(link) {
    const m = link.match(/\/(?:j|wc\/join|s)\/(\d{9,12})/) || link.match(/^\s*(\d[\d ]{8,14})\s*$/);
    return m ? m[1].replace(/ /g, '') : null;
  }
  async function loadZoom() {
    const box = $('#zoom-list');
    try {
      const s = await api('/rtms/status');
      const ids = Object.keys(s);
      box.replaceChildren(...(ids.length ? ids.map(id => h('div', { class: 'row' },
        h('div', {}, h('b', { text: 'Stream ' + id.slice(0, 8) + '…' }), h('small', { text: s[id].lines + ' transcript lines' })),
        statusPill(s[id].status))) : [h('p', { class: 'empty', text: 'No live sessions yet.' })]));
    } catch (_) { box.replaceChildren(h('p', { class: 'empty', text: 'Server not reachable.' })); }
  }
  $('#zoom-form').addEventListener('submit', async e => {
    e.preventDefault();
    const msg = $('#zoom-msg'); msg.className = 'msg';
    const id = zoomId($('#zoom-link').value);
    if (!id) { msg.className = 'msg bad'; msg.textContent = 'Could not find a meeting ID in that link.'; return; }
    msg.textContent = 'Starting…';
    try {
      const d = await api('/rtms/start/' + id);
      if (d.error) throw new Error(d.error);
      if ([200, 202, 204].includes(d.status_code)) { msg.className = 'msg ok'; msg.textContent = 'Capture started. Keep the meeting running.'; loadZoom(); }
      else throw new Error('Zoom did not accept the request: ' + JSON.stringify(d.response).slice(0, 200));
    } catch (err) { msg.className = 'msg bad'; msg.textContent = err.message; }
  });

  /* ---------- history ---------- */
  function prettyStamp(s) {
    const m = s.match(/^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})/);
    if (!m) return s;
    return new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5]).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  }
  async function loadHistory() {
    const box = $('#hist-list');
    try {
      const items = await api('/api/history');
      if (!items.length) { box.replaceChildren(h('p', { class: 'empty', text: 'No meetings yet.' })); return; }
      box.replaceChildren(...items.map(it => h('button', { class: 'h-item', type: 'button', 'data-name': it.name, onclick: () => openHistory(it, box) },
        h('b', { text: prettyStamp(it.stamp) }), h('small', { dir: 'auto', text: it.summary || 'No summary' }))));
    } catch (_) { box.replaceChildren(h('p', { class: 'empty', text: 'Server not reachable.' })); }
  }
  async function openHistory(it, box) {
    $$('.h-item', box).forEach(b => b.classList.toggle('active', b.dataset.name === it.name));
    try {
      const d = await api('/api/history/' + encodeURIComponent(it.name));
      renderReport($('#hist-view'), d.report, { title: prettyStamp(it.stamp), transcript: d.transcript });
    } catch (err) { $('#hist-view').replaceChildren(h('p', { class: 'empty big', text: err.message })); }
  }
})();
