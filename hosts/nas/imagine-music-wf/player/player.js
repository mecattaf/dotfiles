// Imagine Music PoC player. One playlist, one <audio>, no timers, no reloads.
// All URLs are relative: a proxy injects Subsonic credentials; the page sends none.
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const audio = $('audio'), list = $('list'), status = $('status'), seek = $('seek');
  const hasMS = 'mediaSession' in navigator;
  const SAFE_TYPES = /^(audio\/(mpeg|mp3|flac|x-flac|ogg|opus|wav|x-wav|wave)|application\/ogg)/;

  let entries = [], rows = [];
  let selected = 0, playing = -1, lastPosState = 0, dragging = false;

  const art = (id, size) => 'rest/getCoverArt?id=' + encodeURIComponent(id) + '&size=' + size;
  const fmt = (s) => {
    if (!isFinite(s) || s < 0) s = 0;
    s = Math.floor(s);
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  };

  async function api(endpoint, params) {
    const res = await fetch('rest/' + endpoint + (params ? '?' + new URLSearchParams(params) : ''));
    if (!res.ok) throw new Error('HTTP ' + res.status + ' for ' + endpoint);
    const body = (await res.json())['subsonic-response'];
    if (!body || body.status !== 'ok') throw new Error((body && body.error && body.error.message) || 'Subsonic request failed');
    return body;
  }

  function showError(err) {
    status.textContent = 'Could not load the playlist: ' + err.message;
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.textContent = 'Retry';
    retry.addEventListener('click', load);
    status.appendChild(retry);
    list.hidden = true;
  }

  async function load() {
    status.textContent = 'Loading…';
    document.title = 'Imagine Music';
    try {
      let id = new URLSearchParams(location.search).get('playlist');
      if (!id) {
        const pls = (await api('getPlaylists')).playlists.playlist || [];
        if (!pls.length) throw new Error('the library has no playlists');
        id = pls[0].id;
      }
      render((await api('getPlaylist', { id })).playlist);
    } catch (err) { showError(err); }
  }

  function render(pl) {
    entries = pl.entry || [];
    document.title = 'Imagine Music · ' + pl.name;
    $('head-name').textContent = pl.name;
    $('head-count').textContent = entries.length + (entries.length === 1 ? ' track' : ' tracks');
    if (pl.coverArt) $('head-cover').src = art(pl.coverArt, 320);
    list.textContent = '';
    status.textContent = entries.length ? '' : 'This playlist is empty.';
    list.hidden = !entries.length;
    rows = entries.map((e, i) => {
      const li = document.createElement('li');
      li.className = 'row';
      li.setAttribute('role', 'option');
      li.dataset.i = i;
      const cell = (cls, text) => { const s = document.createElement('span'); s.className = cls; s.textContent = text; return s; };
      const img = document.createElement('img');
      img.loading = 'lazy'; img.alt = ''; img.width = 32; img.height = 32;
      if (e.coverArt) img.src = art(e.coverArt, 96);
      li.append(cell('mk', '●'), img, cell('t', e.title || ''), cell('a', e.artist || ''),
        cell('b', e.album || ''), cell('d', fmt(e.duration)));
      list.appendChild(li);
      return li;
    });
    select(0);
    list.focus({ preventScroll: true });
  }

  function select(i) {
    if (!rows.length) return;
    selected = Math.max(0, Math.min(rows.length - 1, i));
    rows.forEach((r, k) => r.setAttribute('aria-selected', k === selected ? 'true' : 'false'));
    rows[selected].scrollIntoView({ block: 'nearest' });
  }

  function markCant(i) {
    rows[i].classList.add('cant');
    rows[i].dataset.cant = '1';
  }

  // Play entry i, or the next playable one after it (each row tried at most once per call).
  function play(i, step = 1) {
    for (let n = 0; n < entries.length; n++, i += step) {
      if (i < 0 || i >= entries.length) break;
      const e = entries[i];
      if (rows[i].dataset.cant) continue;
      if (e.contentType && !audio.canPlayType(e.contentType)) { markCant(i); continue; }
      start(i);
      return;
    }
    stopAll();
  }

  function start(i) {
    playing = i;
    const e = entries[i];
    rows.forEach((r, k) => r.setAttribute('aria-current', k === i ? 'true' : 'false'));
    select(i);
    audio.src = 'rest/stream?id=' + encodeURIComponent(e.id) + '&format=raw';
    audio.play().catch(() => { /* an error event handles unplayable media */ });
    $('np-title').textContent = e.title || '';
    $('np-artist').textContent = e.artist || '';
    if (e.coverArt) $('np-cover').src = art(e.coverArt, 96);
    seek.value = 0; seek.max = e.duration || 0;
    $('elapsed').textContent = fmt(0); $('total').textContent = fmt(e.duration);
    if (hasMS) {
      const artwork = e.coverArt
        ? [{ src: new URL(art(e.coverArt, 512), location.href).href, sizes: '512x512' }] : [];
      navigator.mediaSession.metadata = new MediaMetadata({
        title: e.title || '', artist: e.artist || '', album: e.album || '', artwork });
    }
  }

  function stopAll() {
    audio.pause();
    playing = -1;
    rows.forEach((r) => r.removeAttribute('aria-current'));
  }

  const next = () => { if (playing >= 0) play(playing + 1, 1); };
  const prev = () => {
    if (playing < 0) return;
    if (audio.currentTime > 3) audio.currentTime = 0; else play(playing - 1, -1);
  };
  const toggle = () => {
    if (playing < 0) { play(selected); return; }
    if (audio.paused) audio.play().catch(() => {}); else audio.pause();
  };
  const seekTo = (t) => {
    const d = audio.duration;
    audio.currentTime = Math.max(0, isFinite(d) ? Math.min(d, t) : t);
  };

  function posState() {
    if (!hasMS || !isFinite(audio.duration) || audio.currentTime > audio.duration) return;
    try {
      navigator.mediaSession.setPositionState({
        duration: audio.duration, playbackRate: audio.playbackRate || 1, position: audio.currentTime });
    } catch (e) { /* invalid state: ignore */ }
    lastPosState = Date.now();
  }

  function paint() {
    const d = isFinite(audio.duration) ? audio.duration : (entries[playing] && entries[playing].duration) || 0;
    seek.max = d;
    if (!dragging) seek.value = audio.currentTime;
    $('elapsed').textContent = fmt(dragging ? seek.value : audio.currentTime);
    $('total').textContent = fmt(d);
  }

  function setPlayIcon() {
    const p = !audio.paused;
    $('play').innerHTML = p ? '&#9208;&#xFE0E;' : '&#9654;&#xFE0E;';
    $('play').setAttribute('aria-label', p ? 'Pause' : 'Play');
    if (hasMS) navigator.mediaSession.playbackState = p ? 'playing' : (playing < 0 ? 'none' : 'paused');
  }

  // Audio events drive everything, so a hidden window keeps working.
  audio.addEventListener('timeupdate', () => {
    paint();
    if (Date.now() - lastPosState >= 1000) posState();
  });
  ['loadedmetadata', 'play', 'pause', 'seeked', 'ratechange'].forEach((n) =>
    audio.addEventListener(n, () => { paint(); setPlayIcon(); posState(); }));
  audio.addEventListener('ended', () => { if (playing + 1 < entries.length) play(playing + 1, 1); else stopAll(); setPlayIcon(); });
  audio.addEventListener('error', () => {
    if (playing < 0) return;
    markCant(playing);
    play(playing + 1, 1);
  });

  if (hasMS) {
    const ms = navigator.mediaSession;
    const on = (a, f) => { try { ms.setActionHandler(a, f); } catch (e) { /* unsupported */ } };
    on('play', () => audio.play().catch(() => {}));
    on('pause', () => audio.pause());
    on('previoustrack', prev);
    on('nexttrack', next);
    on('seekto', (d) => {
      if (d.fastSeek && audio.fastSeek) audio.fastSeek(d.seekTime); else seekTo(d.seekTime);
    });
    on('seekbackward', (d) => seekTo(audio.currentTime - ((d && d.seekOffset) || 10)));
    on('seekforward', (d) => seekTo(audio.currentTime + ((d && d.seekOffset) || 10)));
  }

  // Controls
  $('play').addEventListener('click', toggle);
  $('prev').addEventListener('click', prev);
  $('next').addEventListener('click', next);
  seek.addEventListener('input', () => { dragging = true; $('elapsed').textContent = fmt(seek.value); });
  seek.addEventListener('change', () => { dragging = false; seekTo(Number(seek.value)); });

  list.addEventListener('click', (ev) => {
    const r = ev.target.closest('.row'); if (r) select(Number(r.dataset.i));
  });
  list.addEventListener('dblclick', (ev) => {
    const r = ev.target.closest('.row'); if (r) play(Number(r.dataset.i));
  });

  document.addEventListener('keydown', (ev) => {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.target.closest && ev.target.closest('button, input')) {
      if (ev.target === seek && /^(Arrow|Home|End|Page)/.test(ev.key)) return; // native range keys
      if (ev.key === ' ' || ev.key === 'Enter') return;                         // native button activation
    }
    const page = Math.max(1, Math.floor(list.parentElement.clientHeight / 40));
    const moves = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1, PageDown: page, PageUp: -page };
    if (ev.key in moves) select(selected + moves[ev.key]);
    else if (ev.key === 'Home') select(0);
    else if (ev.key === 'End') select(rows.length - 1);
    else if (ev.key === 'Enter') play(selected);
    else if (ev.key === ' ') toggle();
    else if (ev.key === 'ArrowLeft') seekTo(audio.currentTime - 5);
    else if (ev.key === 'ArrowRight') seekTo(audio.currentTime + 5);
    else return;
    ev.preventDefault();
  });

  load();
})();
