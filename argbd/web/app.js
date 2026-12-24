/* 锋火台 BeaconDeck - 前端逻辑（无依赖，原生 JS） */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const HEX_RE = /^#?[0-9a-fA-F]{6}$/;
  const NUM_KEYS = ['brightness', 'speed', 'density', 'wave_length', 'tail_length'];
  const DEFAULT_STATE = {
    effect: 'off', last_effect: 'static', power: false,
    color: '#ff8f3d', bg_color: '#05070d', brightness: 80, speed: 50,
    direction: 'forward', density: 50, wave_length: 24, tail_length: 14,
  };
  const PRESETS = ['#ff3b30', '#ff9500', '#ffd60a', '#34c759', '#00c7be',
                   '#30b0ff', '#5e5ce6', '#bf5af2', '#ff375f', '#ffffff'];

  const ICONS = {
    off: '<path d="M12 3v9" fill="none"/><path d="M6.7 6.7a7.5 7.5 0 1 0 10.6 0" fill="none"/>',
    static: '<circle cx="12" cy="12" r="6.5" fill="currentColor" fill-opacity=".9" stroke="currentColor"/>',
    breath: '<path d="M3 12h3.2l2-6 4 12 2.2-6H21" fill="none"/>',
    colorcycle: '<path d="M20 12a8 8 0 1 1-2.35-5.66" fill="none"/><path d="M20 4.5V9h-4.5" fill="none"/>',
    rainbow: '<path d="M3 18a9 9 0 0 1 18 0" fill="none"/><path d="M7.5 18a4.5 4.5 0 0 1 9 0" fill="none"/><circle cx="12" cy="18" r="1.1" fill="currentColor" stroke="none"/>',
    wave: '<path d="M3 9c2-2 4-2 6 0s4 2 6 0 4-2 6 0" fill="none"/><path d="M3 15c2-2 4-2 6 0s4 2 6 0 4-2 6 0" fill="none"/>',
    comet: '<path d="M5 19l10-10" fill="none"/><path d="M11 9h4v4" fill="none"/><circle cx="17.4" cy="6.6" r="2.2" fill="currentColor" stroke="none"/>',
    starrysky: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" fill="none"/><circle cx="18.6" cy="17.6" r="1.1" fill="currentColor" stroke="none"/>',
    smart: '<rect x="6.5" y="6.5" width="11" height="11" rx="2" fill="none"/><path d="M9.5 2.8v3.7M14.5 2.8v3.7M9.5 17.5v3.7M14.5 17.5v3.7M2.8 9.5h3.7M2.8 14.5h3.7M17.5 9.5h3.7M17.5 14.5h3.7" fill="none"/>',
    audio: '<path d="M9 18V6l10-2v12" fill="none"/><circle cx="6.5" cy="18" r="2.5" fill="none"/><circle cx="16.5" cy="16" r="2.5" fill="none"/>',
    input: '<rect x="3" y="7" width="18" height="11" rx="2" fill="none"/><path d="M7 11h.01M11 11h.01M15 11h.01M8 15h8" fill="none"/>',
  };

  let groups = [];
  let effectsData = [];
  let controlMeta = {};
  let effectMap = {};
  let S = Object.assign({}, DEFAULT_STATE);
  let device = null;
  let metrics = null;
  let interacting = false;
  let sendTimer = null;
  let pendingPatch = null;
  let toastTimer = null;
  let stateBusy = false;
  let stripCells = [];

  /* ---------- helpers ---------- */
  function icon(id) {
    const body = ICONS[id] || '<circle cx="12" cy="12" r="6" fill="none"/>';
    return '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" ' +
      'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';
  }

  function hexToRgb(hex) {
    const s = String(hex || '').replace('#', '');
    if (s.length !== 6 || !/^[0-9a-fA-F]{6}$/.test(s)) return null;
    return { r: parseInt(s.slice(0, 2), 16), g: parseInt(s.slice(2, 4), 16), b: parseInt(s.slice(4, 6), 16) };
  }

  function normalizeHex(v) {
    let s = String(v || '').trim();
    if (s.startsWith('#')) s = s.slice(1);
    if (!/^[0-9a-fA-F]{6}$/.test(s)) return null;
    return '#' + s.toLowerCase();
  }

  function setAccent(hex) {
    const rgb = hexToRgb(hex);
    if (!rgb) return;
    const root = document.documentElement.style;
    root.setProperty('--accent', hex);
    root.setProperty('--accent-soft', `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0.16)`);
  }

  function showToast(msg, isErr) {
    const t = $('toast');
    t.textContent = msg;
    t.classList.toggle('err', !!isErr);
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('show'), 2000);
  }

  function setConnected(ok) {
    const c = $('conn');
    c.className = 'conn ' + (ok ? 'is-ok' : 'is-err');
    $('connLabel').textContent = ok ? '在线' : '离线';
  }

  function pctOf(rangeEl) {
    const min = Number(rangeEl.min || 0), max = Number(rangeEl.max || 100);
    const v = Number(rangeEl.value || 0);
    return max > min ? Math.max(0, Math.min(100, ((v - min) / (max - min)) * 100)) : 0;
  }

  function fmtVal(key, v) {
    const eff = effectMap[S.effect];
    if (eff && eff.id === 'comet' && key === 'density') {
      const count = Math.max(1, Math.min(8, Math.floor(1 + Number(v) / 100 * 7 + 0.5)));
      return count + ' 颗';
    }
    const unit = controlMeta[key] && controlMeta[key].unit !== undefined ? controlMeta[key].unit : '%';
    return v + unit;
  }

  /* ---------- device / metrics ---------- */
  function updateDevice() {
    const d = device || {};
    $('devPill').textContent = d.connected
      ? `主板 · ${d.leds || 128} LED · FW ${d.fw || '—'}`
      : '设备未连接';
    if (metrics) {
      $('fpsMeta').textContent = `${metrics.fps ?? '—'} fps · ${metrics.frame_ms ?? '—'} ms`;
      if (metrics.version) $('ver').textContent = 'v' + metrics.version;
    }
  }

  /* ---------- UI rendering ---------- */
  function updateSwatches() {
    document.querySelectorAll('.swatch').forEach((b) => {
      b.setAttribute('aria-pressed', b.dataset.color.toLowerCase() === String(S.color).toLowerCase() ? 'true' : 'false');
    });
  }

  function refreshUI(force) {
    const eff = effectMap[S.effect] || { name: S.effect, desc: '', group: 'basic', controls: [] };
    const grp = groups.find((g) => g.id === eff.group);
    $('effGroup').textContent = grp ? grp.name : '';
    $('effTitle').textContent = eff.name || '';
    $('effDesc').textContent = eff.desc || '';
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.setAttribute('aria-current', btn.dataset.effect === S.effect ? 'true' : 'false');
    });

    const on = S.effect !== 'off';
    $('powerSwitch').setAttribute('aria-checked', on ? 'true' : 'false');
    $('powerLabel').textContent = on ? '已开启' : '已关闭';
    setAccent(S.color);

    const ctl = new Set(eff.controls || []);
    document.querySelectorAll('[data-ctl]').forEach((el) => {
      el.hidden = !ctl.has(el.dataset.ctl);
    });

    const labels = eff.labels || {};
    for (const key of NUM_KEYS) {
      const lab = $('lbl-' + key);
      if (lab) lab.textContent = labels[key] || (controlMeta[key] && controlMeta[key].label) || key;
    }

    const ae = document.activeElement;
    if (force || ae !== $('colorHex')) $('colorHex').value = S.color;
    if (force || ae !== $('colorInput')) $('colorInput').value = S.color;
    if (force || ae !== $('bgHex')) $('bgHex').value = S.bg_color;
    if (force || ae !== $('bgInput')) $('bgInput').value = S.bg_color;

    for (const key of NUM_KEYS) {
      const el = $('rng-' + key);
      if (!el) continue;
      const min = Number(el.min), max = Number(el.max);
      if (force || ae !== el) el.value = Math.max(min, Math.min(max, Number(S[key])));
      el.style.setProperty('--pct', pctOf(el) + '%');
      const valEl = $('val-' + key);
      if (valEl) valEl.textContent = fmtVal(key, S[key]);
    }

    document.querySelectorAll('#directionSeg button').forEach((b) => {
      b.setAttribute('aria-pressed', b.dataset.dir === S.direction ? 'true' : 'false');
    });
    updateSwatches();
    const label = eff.name || '';
    $('footState').textContent = `${label} · 亮度 ${S.brightness}%`;
  }

  function applySnapshot(snap, force) {
    if (!snap || !snap.ok) return;
    if (snap.state) S = Object.assign({}, S, snap.state);
    if (snap.device) device = snap.device;
    if (snap.metrics) metrics = snap.metrics;
    updateDevice();
    refreshUI(!!force);
    setConnected(true);
  }

  /* ---------- networking ---------- */
  async function postState(patch) {
    stateBusy = true;
    try {
      const res = await fetch('/api/state', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      });
      let data = null;
      try { data = await res.json(); } catch (e) { data = { ok: false, error: 'bad response' }; }
      if (!res.ok || !data.ok) throw new Error(data.error || ('HTTP ' + res.status));
      setConnected(true);
      if (!pendingPatch && !sendTimer) {
        applySnapshot(data, false);
      } else {
        if (data.device) device = data.device;
        if (data.metrics) metrics = data.metrics;
        updateDevice();
      }
      return data;
    } catch (err) {
      setConnected(false);
      showToast(err.message || '请求失败', true);
      throw err;
    } finally {
      stateBusy = false;
    }
  }

  function queuePatch(patch) {
    pendingPatch = Object.assign(pendingPatch || {}, patch);
    if (!sendTimer) sendTimer = setTimeout(flushPatch, 110);
  }

  async function flushPatch() {
    sendTimer = null;
    if (!pendingPatch) return;
    const patch = pendingPatch;
    pendingPatch = null;
    try { await postState(patch); } catch (e) { /* toast already shown */ }
  }

  async function selectEffect(id) {
    const eff = effectMap[id];
    if (!eff || eff.disabled) return;
    if (S.effect === id) return;
    S.effect = id;
    S.power = id !== 'off';
    refreshUI(true);
    try { await postState({ effect: id }); } catch (e) { /* poll resyncs */ }
  }

  async function togglePower() {
    const turningOn = S.effect === 'off';
    if (turningOn) {
      let last = S.last_effect;
      if (!last || last === 'off' || !effectMap[last] || effectMap[last].disabled) last = 'static';
      S.effect = last;
      S.power = true;
    } else {
      S.last_effect = S.effect;
      S.effect = 'off';
      S.power = false;
    }
    refreshUI(true);
    try { await postState({ power: turningOn }); } catch (e) { /* poll resyncs */ }
  }

  /* ---------- controls ---------- */
  function setColorField(key, hex) {
    if (!hex || S[key] === hex) return;
    S[key] = hex;
    if (key === 'color') {
      setAccent(hex);
      updateSwatches();
    }
    queuePatch({ [key]: hex });
  }

  function buildNav() {
    const nav = $('nav');
    nav.innerHTML = '';
    for (const g of groups) {
      const list = effectsData.filter((e) => e.group === g.id);
      if (!list.length) continue;
      const wrap = document.createElement('div');
      wrap.className = 'nav-group';
      const h = document.createElement('h3');
      h.textContent = g.name;
      wrap.appendChild(h);
      for (const e of list) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'nav-item';
        btn.dataset.effect = e.id;
        btn.disabled = !!e.disabled;
        btn.title = e.desc || e.name;
        btn.innerHTML = `<span class="nav-ico">${icon(e.id)}</span><span class="nav-name">${e.name}</span>` +
          (e.disabled ? '<span class="nav-tag">未开放</span>' : '');
        btn.addEventListener('click', () => selectEffect(e.id));
        wrap.appendChild(btn);
      }
      nav.appendChild(wrap);
    }
  }

  function buildPresets() {
    const box = $('colorPresets');
    box.innerHTML = '';
    for (const c of PRESETS) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'swatch';
      b.dataset.color = c;
      b.style.backgroundColor = c;
      b.title = c;
      b.setAttribute('aria-label', '预设颜色 ' + c);
      b.addEventListener('click', () => {
        $('colorInput').value = c;
        $('colorHex').value = c;
        setColorField('color', c);
      });
      box.appendChild(b);
    }
  }

  function buildStrip() {
    const strip = $('ledStrip');
    strip.innerHTML = '';
    stripCells = [];
    for (let i = 0; i < 128; i++) {
      const cell = document.createElement('span');
      cell.className = 'led';
      strip.appendChild(cell);
      stripCells.push(cell);
    }
  }

  function bindControls() {
    $('colorInput').addEventListener('input', () => {
      const v = $('colorInput').value;
      $('colorHex').value = v;
      setColorField('color', v);
    });
    $('colorHex').addEventListener('input', () => {
      const v = $('colorHex').value.trim();
      if (HEX_RE.test(v)) {
        const hex = normalizeHex(v);
        if (hex) {
          if ($('colorInput').value !== hex) $('colorInput').value = hex;
          setColorField('color', hex);
        }
      }
    });
    $('colorHex').addEventListener('blur', () => {
      $('colorHex').value = S.color;
      interacting = false;
    });
    $('colorHex').addEventListener('focus', () => { interacting = true; });

    $('bgInput').addEventListener('input', () => {
      const v = $('bgInput').value;
      $('bgHex').value = v;
      setColorField('bg_color', v);
    });
    $('bgHex').addEventListener('input', () => {
      const v = $('bgHex').value.trim();
      if (HEX_RE.test(v)) {
        const hex = normalizeHex(v);
        if (hex) {
          if ($('bgInput').value !== hex) $('bgInput').value = hex;
          setColorField('bg_color', hex);
        }
      }
    });
    $('bgHex').addEventListener('blur', () => {
      $('bgHex').value = S.bg_color;
      interacting = false;
    });
    $('bgHex').addEventListener('focus', () => { interacting = true; });

    for (const key of NUM_KEYS) {
      const el = $('rng-' + key);
      if (!el) continue;
      el.addEventListener('input', () => {
        const v = Number(el.value);
        S[key] = v;
        el.style.setProperty('--pct', pctOf(el) + '%');
        const valEl = $('val-' + key);
        if (valEl) valEl.textContent = fmtVal(key, v);
        queuePatch({ [key]: v });
      });
      el.addEventListener('pointerdown', () => { interacting = true; });
      el.addEventListener('change', () => { interacting = false; });
    }
    window.addEventListener('pointerup', () => { interacting = false; });

    document.querySelectorAll('#directionSeg button').forEach((b) => {
      b.addEventListener('click', () => {
        const dir = b.dataset.dir;
        if (S.direction === dir) return;
        S.direction = dir;
        document.querySelectorAll('#directionSeg button').forEach((x) => {
          x.setAttribute('aria-pressed', x.dataset.dir === dir ? 'true' : 'false');
        });
        queuePatch({ direction: dir });
      });
    });

    $('powerSwitch').addEventListener('click', togglePower);
    $('applyBtn').addEventListener('click', async () => {
      const patch = {
        effect: S.effect, color: S.color, bg_color: S.bg_color,
        brightness: S.brightness, speed: S.speed, direction: S.direction,
        density: S.density, wave_length: S.wave_length, tail_length: S.tail_length,
      };
      try {
        await postState(patch);
        showToast('已应用到灯光');
      } catch (e) { /* toast already shown */ }
    });
  }

  /* ---------- polling ---------- */
  async function pollState() {
    if (stateBusy) return;
    try {
      const res = await fetch('/api/state', { cache: 'no-store' });
      const data = await res.json();
      if (!data.ok) throw new Error('bad');
      setConnected(true);
      if (data.device) device = data.device;
      if (data.metrics) metrics = data.metrics;
      updateDevice();
      if (!interacting && !sendTimer && !pendingPatch) applySnapshot(data, false);
    } catch (e) {
      setConnected(false);
    }
  }

  let frameBusy = false;
  async function pollFrame() {
    if (document.hidden || frameBusy) return;
    frameBusy = true;
    try {
      const res = await fetch('/api/frame', { cache: 'no-store' });
      if (!res.ok) throw new Error('bad');
      const data = await res.json();
      if (data && data.ok && Array.isArray(data.colors)) {
        const colors = data.colors;
        for (let i = 0; i < stripCells.length; i++) {
          const c = colors[i] || '#000000';
          if (stripCells[i]._c !== c) {
            stripCells[i]._c = c;
            stripCells[i].style.backgroundColor = c;
          }
        }
      }
    } catch (e) { /* ignore */ } finally {
      frameBusy = false;
    }
  }

  /* ---------- boot ---------- */
  async function init() {
    buildStrip();
    for (;;) {
      try {
        const [er, sr] = await Promise.all([
          fetch('/api/effects', { cache: 'no-store' }).then((r) => r.json()),
          fetch('/api/state', { cache: 'no-store' }).then((r) => r.json()),
        ]);
        if (!er.ok || !sr.ok) throw new Error('boot failed');
        groups = er.groups || [];
        effectsData = er.effects || [];
        controlMeta = er.controls || {};
        effectMap = Object.fromEntries(effectsData.map((e) => [e.id, e]));
        break;
      } catch (e) {
        setConnected(false);
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    buildNav();
    buildPresets();
    bindControls();
    S = Object.assign({}, DEFAULT_STATE, S);
    applySnapshot(await fetch('/api/state', { cache: 'no-store' }).then((r) => r.json()), true);
    setConnected(true);
    setInterval(pollState, 2500);
    setInterval(pollFrame, 110);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) { pollState(); pollFrame(); } });
    pollFrame();
  }

  init();
})();