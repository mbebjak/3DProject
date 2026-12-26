// Reads the published models: the `models` branch on GitHub, or app/models/ (viewer/publish.py --local) anywhere else.
const [owner, host] = [location.hostname.split('.')[0], location.hostname.endsWith('.github.io')];
export const DATA = host ? `https://raw.githubusercontent.com/${owner}/${location.pathname.split('/')[1]}/models/` : new URL('models/', location.href.split('#')[0]).href;

// The last opened model of each project stays on the phone: model.json is stored only together with its GLB, so the pair always fits.
const store = async () => { try { return await caches.open('models') } catch { return null } };      // no Cache API on plain http
const kept = async url => (await (await store())?.match(url)) || null;
const get = async (url, init) => { const r = await fetch(url, init); if (!r.ok) throw Error('HTTP ' + r.status); return r };

// {data, offline}: fresh, else the stored copy
const json = async (path, keep) => {
  const url = DATA + path;
  try {
    const r = await get(url, {cache: 'no-cache'}), copy = r.clone(), data = await r.json();
    if (keep) await (await store())?.put(url, copy).catch(() => {});
    return {data, offline: false};
  } catch (e) { const r = await kept(url); if (r) return {data: await r.json(), offline: true}; throw e }
};
// Picture of a project as an object URL, kept for offline use
export const photo = async p => {
  const at = DATA + p.slug + '/', url = at + p.photo; let r = await kept(url);
  if (!r) {
    r = await get(url); const s = await store();
    if (s) { for (const k of await s.keys()) if (k.url.startsWith(at) && !k.url.startsWith(at + 'build/') && k.url.endsWith('.webp')) await s.delete(k); await s.put(url, r.clone()).catch(() => {}) }
  }
  return URL.createObjectURL(await r.blob());
};
// Build photos: the list ([] = none) and its files. Pictures stay on the phone once seen, videos do not; removed ones are deleted here too.
export const shots = async slug => {
  const at = `${DATA}${slug}/build/`;
  try {
    const {data, offline} = await json(slug + '/build.json', true), names = new Set(data.flatMap(i => [at + i.file, at + i.small])), s = await store();
    if (s && !offline) for (const k of await s.keys()) if (k.url.startsWith(at) && !names.has(k.url)) await s.delete(k);
    return data;
  } catch { return [] }
};
export const shot = async (slug, file, bytes, progress) => {
  const url = `${DATA}${slug}/build/${file}`;
  if (file.endsWith('.mp4')) return URL.createObjectURL(new Blob([await download(url, bytes, progress)], {type: 'video/mp4'}));
  let r = await kept(url);
  if (!r) { r = await get(url); await (await store())?.put(url, r.clone()).catch(() => {}) }
  return URL.createObjectURL(await r.blob());
};
export const projects = () => json('index.json', true);

const download = async (url, bytes, progress) => {
  const rd = (await get(url)).body.getReader(), chunks = []; let got = 0;
  for (;;) { const {done, value} = await rd.read(); if (done) break; chunks.push(value); got += value.length; progress(Math.min(1, got / bytes)) }
  if (got !== bytes) throw Error('incomplete download');
  return new Blob(chunks);
};

// {info, glb: ArrayBuffer, offline}
export const model = async (slug, progress) => {
  const at = DATA + slug + '/', {data: info, offline} = await json(slug + '/model.json', false), url = at + info.glb;
  const have = await kept(url);
  let blob;
  if (have) blob = await have.blob();
  else try { blob = await download(url, info.glb_bytes, progress) }
  catch (e) {                                               // connection lost on the way: the stored pair
    const old = await kept(at + 'model.json'), i = old && await old.json(), g = i && await kept(at + i.glb);
    if (!g) throw e;
    return {info: i, glb: await (await g.blob()).arrayBuffer(), offline: true};
  }
  const s = await store();
  if (s && !offline) try {
    if (!have) await s.put(url, new Response(blob));
    await s.put(at + 'model.json', new Response(JSON.stringify(info)));
    for (const k of await s.keys()) if (k.url.startsWith(at) && k.url.endsWith('.glb') && k.url !== url) await s.delete(k);
    navigator.storage?.persist?.();
  } catch { /* storage full: works, just not offline */ }
  return {info, glb: await blob.arrayBuffer(), offline};
};
