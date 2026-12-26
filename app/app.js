import {model, photo, projects} from './data.js';
import {build} from './build.js';
const $ = i => document.getElementById(i), slug = decodeURIComponent(location.hash.slice(1));
const day = t => new Date(t).toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
addEventListener('hashchange', () => location.reload());            // another project: a clean start frees the old model's memory
navigator.serviceWorker?.register('sw.js').catch(() => {});

const showList = async () => {
  $('list').hidden = false;
  try {
    const {data, offline} = await projects();
    $('lmsg').textContent = offline ? 'No connection. Models you have opened before still work.' : '';
    for (const p of data.projects) {
      const a = document.createElement('a'), t = document.createElement('strong'), s = document.createElement('span');
      a.href = '#' + encodeURIComponent(p.slug); t.textContent = p.title; s.className = 'meta'; s.textContent = `${day(p.built)}, ${p.commit}, ${(p.glb_bytes / 1e6).toFixed(1)} MB`; a.append(t);
      for (const [k, label] of [['about', ''], ['progress', 'Status: ']]) if (p[k]) {
        const d = document.createElement('span'), b = document.createElement('b'); d.className = 'text'; b.textContent = label; d.append(b, p[k]); a.append(d);
      }
      a.append(s);
      if (p.status === 'failed') { const f = document.createElement('span'); f.className = 'bad'; f.textContent = 'Latest build failed'; a.append(f) }
      if (p.photo) { const i = document.createElement('img'); i.alt = ''; a.prepend(i); photo(p).then(u => { i.src = u }).catch(() => i.remove()) }
      $('projects').append(a);
    }
  } catch (e) { $('lmsg').textContent = 'The project list could not be loaded: ' + e.message }
};

const showModel = async () => {
  $('stage').hidden = false; $('title').textContent = slug;
  try {
    const [{info, glb, offline}, {view}] = await Promise.all([model(slug, f => { $('bar').style.width = f * 100 + '%' }), import('./view.js')]);
    document.title = $('title').textContent = info.title;
    $('version').textContent = `Version of ${day(info.built)}, ${info.commit}`;
    const s = [info.status === 'failed' && 'Latest build failed, this is the last good model', offline && 'No connection, stored copy'].filter(Boolean);
    $('state').textContent = s.join('. '); $('state').hidden = !s.length; $('state').classList.toggle('bad', info.status === 'failed');
    document.querySelector('nav').hidden = false; build(slug);
    await view(info, glb); $('load').remove();
  } catch (e) { $('msg').textContent = 'The model could not be loaded: ' + e.message; console.error(e) }
};
slug ? showModel() : showList();
