// The "Build" tab: photos and videos of the real thing by date, newest first; a tap opens one full screen.
import {shot, shots} from './data.js';
const $ = i => document.getElementById(i), el = (tag, text = '') => Object.assign(document.createElement(tag), {textContent: text});
const day = d => new Date(d + 'T12:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'long', year: 'numeric'});

export const build = async slug => {
  const items = await shots(slug), nav = document.querySelector('nav'), tab = $('btab');
  if (!items.length) return;
  const turn = on => { document.body.classList.toggle('building', on); $('build').hidden = !on; tab.setAttribute('aria-expanded', on) };
  nav.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b !== tab) return turn(false);
    nav.querySelector('[data-p][aria-expanded=true]')?.click(); turn($('build').hidden);
  }, true);

  // full screen
  let at = 0, url = null, down = null;
  const clear = () => { $('bshow').replaceChildren(); if (url) URL.revokeObjectURL(url); url = null };
  const open = async n => {
    at = n; const i = items[n], video = i.file.endsWith('.mp4'), text = `${day(i.date)}. ${i.text}`;
    clear(); $('bprev').disabled = !n; $('bnext').disabled = n === items.length - 1; $('btext').textContent = text;
    if (!$('big').open) $('big').showModal();
    try {
      const u = await shot(slug, i.file, i.bytes, f => { if (at === n) $('btext').textContent = `Loading the video, ${Math.round(f * 100)} %` });
      if (at !== n || !$('big').open) return URL.revokeObjectURL(u);
      clear(); url = u; const m = el(video ? 'video' : 'img'); m.src = u;
      if (video) { m.controls = m.playsInline = m.loop = true; m.play().catch(() => {}) } else m.alt = i.text;
      $('bshow').append(m); $('btext').textContent = text;
    } catch (e) { if (at === n) $('btext').textContent = `Could not be loaded: ${e.message}` }
  };
  const step = d => { if (items[at + d]) open(at + d) };
  $('bprev').onclick = () => step(-1); $('bnext').onclick = () => step(1); $('bend').onclick = () => $('big').close(); $('big').onclose = clear;
  $('big').onkeydown = e => { if (e.key === 'ArrowLeft') step(-1); if (e.key === 'ArrowRight') step(1) };
  $('bshow').onpointerdown = e => { down = e.target.tagName === 'VIDEO' ? null : e.clientX };
  $('bshow').onpointerup = e => { if (down !== null && Math.abs(e.clientX - down) > 50) step(e.clientX < down ? 1 : -1); down = null };

  // list, its pictures are loaded when they come near the screen
  const near = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) { near.unobserve(e.target); shot(slug, e.target.dataset.file).then(u => { e.target.src = u }).catch(() => {}) } }, {root: $('build'), rootMargin: '400px'});
  let date = null, grid;
  items.forEach((i, n) => {
    if (i.date !== date) { date = i.date; grid = el('div'); $('shots').append(el('h2', day(date)), grid) }
    const b = el('button'), p = el('i'), m = el('img'); m.alt = ''; m.dataset.file = i.small; p.append(m);
    if (i.file.endsWith('.mp4')) p.className = 'video';
    b.append(p, el('span', i.text)); b.onclick = () => open(n); grid.append(b); near.observe(m);
  });
  tab.hidden = false;
};
