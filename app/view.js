// The viewer: touch rotate / zoom / pan, tap a part, double tap hides it (with undo), groups, presets, cut, materials or design colours, details (assemblies
// alone, exploded or moving). Draws only on a change.
import * as THREE from 'three';
import {OrbitControls} from './vendor/three/controls/OrbitControls.js';
import {GLTFLoader} from './vendor/three/loaders/GLTFLoader.js';
import {RoomEnvironment} from './vendor/three/environments/RoomEnvironment.js';
const $ = i => document.getElementById(i), V3 = THREE.Vector3;
const KIND = {printed: '3D printed', bought: 'Bought', screws: 'Screws', shown: 'Not a separate part'};
const VIEWS = {Front: [0, -1, .0001], Rear: [0, 1, .0001], Left: [1, 0, .0001], Right: [-1, 0, .0001], Top: [0, -.001, 1], Underneath: [.35, -.6, -.7], 'Fit to screen': null};
const matches = (name, pats = []) => pats.some(p => p.endsWith('*') ? name.startsWith(p.slice(0, -1)) : name === p);
const nice = n => { n = n.replace(/^hw_/, 'screws: ').replace(/^bought_/, '').replace(/_ax(\d)/, ', axle $1').replace(/_/g, ' '); return n[0].toUpperCase() + n.slice(1) };
const button = (box, text, click) => { const b = document.createElement('button'); b.textContent = text; b.onclick = click; box.append(b); return b };

export const view = async (info, glb) => {
  const g = await new GLTFLoader().parseAsync(glb, ''), parts = [], full = new THREE.Box3();
  g.scene.updateMatrixWorld(true);
  g.scene.traverse(o => { if (o.isMesh) parts.push(o) });
  for (const p of parts) { p.castShadow = p.receiveShadow = p.userData.real[3] === 1; full.expandByObject(p) }
  const details = g.scene.userData.details || [], mid = full.getCenter(new V3()), k = full.getSize(new V3()).length() / 600;        // 1 for a model of about 0.5 m

  // scene
  const r = new THREE.WebGLRenderer({canvas: $('gl'), antialias: true, alpha: true});
  r.setPixelRatio(Math.min(devicePixelRatio, 2)); r.toneMapping = THREE.ACESFilmicToneMapping; r.toneMappingExposure = 1.15; r.localClippingEnabled = true;
  r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFSoftShadowMap; r.shadowMap.autoUpdate = false;
  const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(32, 1, 5 * k, 6000 * k); cam.up.set(0, 0, 1);
  const env = new RoomEnvironment(); env.rotation.x = Math.PI / 2;                      // the model is z-up
  scene.environment = new THREE.PMREMGenerator(r).fromScene(env, .04).texture; scene.environmentIntensity = .75;
  const sun = new THREE.DirectionalLight(0xffffff, 2.2); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -.0005; sun.shadow.normalBias = k;
  sun.position.set(260, -330, 620).multiplyScalar(k).add(mid); sun.target.position.copy(mid);
  Object.assign(sun.shadow.camera, {left: -420 * k, right: 420 * k, top: 420 * k, bottom: -420 * k, near: 50 * k, far: 1500 * k});
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(4000 * k, 4000 * k), new THREE.ShadowMaterial({opacity: .28})); ground.receiveShadow = true;
  ground.position.set(mid.x, mid.y, full.min.z - .3);
  scene.add(sun, sun.target, ground, g.scene);
  const ctl = new OrbitControls(cam, r.domElement); Object.assign(ctl, {enableDamping: true, dampingFactor: .12, zoomToCursor: true, minDistance: 20 * k, maxDistance: 4000 * k});
  let queued = false; const draw = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; ctl.update(); r.render(scene, cam) }) } };
  ctl.addEventListener('change', draw);

  // camera
  let dir = info.view, real = true, picked = null, detail = null; const range = full.clone();            // range: what the cut runs through
  const fit = () => {
    const box = new THREE.Box3(), c = new V3(), size = new V3(), ax = new V3(), ay = new V3(), az = new V3();
    for (const p of parts) if (p.visible) box.expandByObject(p); if (box.isEmpty()) return;
    box.getCenter(c); box.getSize(size);
    new THREE.Matrix4().lookAt(new V3(...dir).normalize(), new V3(), cam.up).extractBasis(ax, ay, az);
    const t = Math.tan(cam.fov * Math.PI / 360); let dist = 0;                         // smallest distance that keeps all 8 corners in view
    for (let i = 0; i < 8; i++) {
      const q = new V3(i & 1 ? 1 : -1, i & 2 ? 1 : -1, i & 4 ? 1 : -1).multiply(size).multiplyScalar(.5);
      dist = Math.max(dist, q.dot(az) + Math.abs(q.dot(ax)) / (t * cam.aspect), q.dot(az) + Math.abs(q.dot(ay)) / t);
    }
    ctl.target.copy(c); cam.position.copy(c).addScaledVector(az, dist * 1.06); draw();
  };
  const resize = () => {
    const w = $('stage').clientWidth, h = $('stage').clientHeight, was = cam.aspect; if (!w || !h) return;
    r.setSize(w, h, false); cam.aspect = w / h; cam.position.sub(ctl.target).multiplyScalar(was / cam.aspect).add(ctl.target); cam.updateProjectionMatrix(); draw();
  };

  // materials, cut
  const mats = new Map(), plane = new THREE.Plane(new V3(-1, 0, 0), 0); let cutAx = '';
  const mat = (hex, metalness, roughness, opacity) => {
    const key = [hex, metalness, roughness, opacity].join();
    if (!mats.has(key)) {
      const color = new THREE.Color(hex); if (color.r + color.g + color.b < .01) color.set('#131416');
      mats.set(key, new THREE.MeshStandardMaterial({color, metalness, roughness, opacity, transparent: opacity < 1, depthWrite: opacity === 1, side: THREE.DoubleSide, clippingPlanes: cutAx ? [plane] : null}));
    }
    return mats.get(key);
  };
  const paint = () => {
    for (const p of parts) { const u = p.userData; p.material = real ? mat(...u.real) : mat(u.design[0], 0, .55, u.design[1]) }
    if (picked) { picked.material = picked.material.clone(); picked.material.emissive.set('#de4343'); picked.material.emissiveIntensity = .55 }
    draw();
  };
  const setCut = () => {
    if (cutAx) {
      const i = 'xyz'.indexOf(cutAx), a = range.min.getComponent(i), b = range.max.getComponent(i), n = [0, 0, 0], at = a + (b - a) * $('pos').value / 100;
      n[i] = cutAx === 'y' ? 1 : -1; plane.normal.set(...n); plane.constant = -n[i] * at;
    }
    for (const m of mats.values()) { const on = !!m.clippingPlanes; m.clippingPlanes = cutAx ? [plane] : null; if (on !== !!cutAx) m.needsUpdate = true }
    for (const b of $('cut').querySelectorAll('[data-ax]')) b.setAttribute('aria-pressed', b.dataset.ax === cutAx);
    paint();
  };

  const colours = on => { real = on; $('col').textContent = real ? 'Colours' : 'Materials'; paint() };
  let before = null;                                                                    // materials or colours to go back to after an exploded view
  // details
  const home = new Map(parts.map(p => [p, p.position.clone()])), byId = new Map(parts.map(p => [p.userData.id, p])), I = new THREE.Quaternion();
  // bumpy ground for a motion: a grid that stays under the model, its heights slide through as the model drives along the path
  const terrain = ({terms, box: [x0, y0, x1, y1], path}) => {
    const nx = Math.round((x1 - x0) / 7), ny = Math.round((y1 - y0) / 7), w = nx + 3, n = w * (ny + 3), P = new Float32Array(n * 3), C = new Float32Array(n * 3), N = new Float32Array(n * 3), F = [];
    const low = -terms.reduce((s, t) => s + Math.abs(t[0]), 0) - 10, clamp = (v, a, b) => Math.min(Math.max(v, a), b);
    for (let j = 0; j < ny + 2; j++) for (let i = 0; i < w - 1; i++) { const a = j * w + i; F.push(a, a + 1, a + w, a + 1, a + w + 1, a + w) }
    const geo = new THREE.BufferGeometry(); geo.setIndex(F);
    for (const [k, v] of Object.entries({position: P, normal: N, color: C})) geo.setAttribute(k, new THREE.BufferAttribute(v, 3));
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({vertexColors: true, roughness: .95, side: THREE.DoubleSide})); mesh.receiveShadow = true; mesh.frustumCulled = false; mesh.position.z = full.min.z;
    const ky = Math.min(...terms.map(t => Math.abs(t[2])).filter(Boolean));               // its period along the path
    const move = u => {
      const m = path.length / 3 - 1, k = Math.min(Math.floor(u * m), m - 1), f = u * m - k, [tx, ty, yaw] = [0, 1, 2].map(i => path[3 * k + i] + (path[3 * k + 3 + i] - path[3 * k + i]) * f), c = Math.cos(yaw), s = Math.sin(yaw);
      for (let j = 0, o = 0; j < ny + 3; j++) for (let i = 0; i < w; i++, o += 3) {
        const x = x0 + (x1 - x0) * clamp(i - 1, 0, nx) / nx, y = y0 + (y1 - y0) * clamp(j - 1, 0, ny) / ny, skirt = !i || !j || i === w - 1 || j === ny + 2;      // the outer ring goes down: a slab
        const X = c * x - s * y + tx, Y = s * x + c * y + ty; let h = 0, dx = 0, dy = 0;
        for (const [a, p, q, e] of terms) { const v = p * X + q * Y + e; h += a * Math.sin(v); dx += a * p * Math.cos(v); dy += a * q * Math.cos(v) }
        P[o] = x; P[o + 1] = y; P[o + 2] = skirt ? low : h;
        const gx = c * dx + s * dy, gy = c * dy - s * dx, l = Math.hypot(gx, gy, 1); N[o] = -gx / l; N[o + 1] = -gy / l; N[o + 2] = 1 / l;
        const g = clamp(.5 - h / low * .8, 0, 1) + .09 * Math.sin(.21 * X + 2 * Math.sin(31 * ky * Y)) * Math.sin(37 * ky * Y + .13 * X);               // colour: height + spots that show the speed
        C[o] = .09 + .16 * g; C[o + 1] = .07 + .13 * g; C[o + 2] = .035 + .06 * g;
      }
      for (const a of Object.values(geo.attributes)) a.needsUpdate = true;
    };
    return {mesh, move};
  };
  let playing = null, frame = 0, land = null, count = 0;
  const measure = () => { range.makeEmpty(); for (const [id] of detail.parts) if (byId.get(id).visible) range.expandByObject(byId.get(id)); if (range.isEmpty()) range.copy(full) };
  const spread = f => {
    for (const [id, ...d] of detail.parts) { const p = byId.get(id); p.position.copy(home.get(p)).addScaledVector(new V3(...d), f) }
    measure(); r.shadowMap.needsUpdate = true; setCut();
  };
  const put = (m, u) => {                                                               // motion m at u = 0..1, between its frames
    const N = 8, n = m.bodies[0].length / N - 1, k = Math.min(Math.floor(u * n), n - 1), t = u * n - k, q = new THREE.Quaternion(), q2 = new THREE.Quaternion(), d = new V3();
    const at = m.bodies.map(b => { const x = b.slice(k * N, k * N + N), y = b.slice(k * N + N, k * N + 2 * N), l = x.map((v, i) => v + (y[i] - v) * t);
      return {q: q.set(...x.slice(0, 4)).slerp(q2.set(...y.slice(0, 4)), t).clone(), d: d.set(l[4], l[5], l[6]).clone(), bend: l[7]} });
    for (const [id, b] of m.parts) {
      const p = byId.get(id), a = at[b]; p.quaternion.copy(a.q); p.position.copy(home.get(p)).applyQuaternion(a.q).add(a.d);
      if (p.morphTargetInfluences) p.morphTargetInfluences[0] = a.bend;
    }
    land?.move(u); if (count++ % 6 === 0) r.shadowMap.needsUpdate = true; draw();
  };
  const stop = () => {
    if (!playing) return;
    cancelAnimationFrame(frame);
    for (const [id] of playing.parts) { const p = byId.get(id); p.quaternion.copy(I); p.position.copy(home.get(p)); if (p.morphTargetInfluences) p.morphTargetInfluences[0] = 0 }
    if (land) { scene.remove(land.mesh); land.mesh.geometry.dispose(); land.mesh.material.dispose(); land = null }
    playing = null; r.shadowMap.needsUpdate = true; markMotion(); draw();
  };
  const markMotion = () => $('dmove').querySelectorAll('button').forEach((b, i) => b.setAttribute('aria-pressed', !!playing && detail.motions[i] === playing));
  const play = m => {
    const again = playing === m; stop(); if (again) return;
    playing = m; count = 0; markMotion(); if (m.terrain) { land = terrain(m.terrain); scene.add(land.mesh) } let start; const step = t => { start ??= t; put(m, (t - start) / 1000 / m.seconds % 1); frame = requestAnimationFrame(step) }; frame = requestAnimationFrame(step);
  };
  const markDetail = () => $('details').querySelectorAll('button').forEach((b, i) => b.setAttribute('aria-pressed', details[i] === detail));
  const endDetail = () => { if (!detail) return; stop(); spread(0); detail = null; range.copy(full); ground.visible = true; $('detail').hidden = true; markDetail(); setCut(); if (before !== null) { colours(before); before = null } };
  const openDetail = d => {
    endDetail(); pick(null); const ids = new Set(d.parts.map(p => p[0])), on = new Set(), opts = d.options || [];
    const refresh = () => { const off = new Set([...on].flatMap(o => o.hide)); show(({userData: {id}}) => ids.has(id) && !off.has(id)) }; refresh();
    detail = d; ground.visible = false; $('dname').textContent = d.name; $('spread').value = 0; $('dexp').hidden = !d.parts.some(p => p[1] || p[2] || p[3]);
    if (!$('dexp').hidden) { const was = real; colours(false); before = was }             // black parts on black: told apart by their design colours
    $('dmove').replaceChildren(); $('dmove').hidden = !d.motions.length; for (const m of d.motions) button($('dmove'), m.name, () => play(m)); markMotion();
    $('dopt').replaceChildren(); $('dopt').hidden = !opts.length;                         // on / off, the motion goes on
    for (const o of opts) { const b = button($('dopt'), o.name, () => { if (!on.delete(o)) on.add(o); b.setAttribute('aria-pressed', on.has(o)); refresh() }); b.setAttribute('aria-pressed', false) }
    $('detail').hidden = false; markDetail(); closePanel(); resize(); spread(0); dir = d.view; fit(); if (d.autoplay) play(d.motions[0]);
  };
  const heading = () => { dir = cam.position.clone().sub(ctl.target).toArray() };
  $('spread').oninput = () => { spread($('spread').value / 100); heading(); fit() };
  $('dend').onclick = () => { endDetail(); show(() => true); resize(); dir = info.view; fit() };

  // parts
  const pick = p => {
    picked = p; $('info').hidden = !p;
    if (p) { const u = p.userData; $('iname').textContent = nice(u.part); $('isub').textContent = (KIND[u.kind] || u.kind) + (u.kind === 'screws' ? '' : ', ' + u.size.join(' x ') + ' mm'); $('iabout').textContent = u.about || '';
      $('ilinks').replaceChildren(...(u.links || []).filter(l => /^https?:/.test(l[1])).map(([t, h]) => { const a = document.createElement('a'); a.textContent = t; a.href = h; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a })) }
    paint();
  };
  const changed = () => {
    if (picked && !picked.visible) pick(null);
    for (const b of $('groups').querySelectorAll('[data-g]')) b.setAttribute('aria-pressed', parts.some(p => p.userData.group === b.dataset.g && p.visible));
    $('undo').hidden = !gone.length; r.shadowMap.needsUpdate = true; draw();
  };
  let gone = [];                                                                        // steps hidden by hand, newest last: each a list of parts
  const show = (test, keep = []) => { for (const p of parts) p.visible = test(p); gone = keep; changed() };
  const hide = list => { for (const p of list) p.visible = false; if (list.length) gone.push(list); changed() };
  const back = steps => { for (const p of steps.flat()) p.visible = true; changed(); if (steps.some(s => s.length > 1)) { heading(); fit() } };
  const ray = new THREE.Raycaster(); let down = null, moved = false, last = null; const touching = new Set();
  r.domElement.addEventListener('pointerdown', e => { touching.add(e.pointerId); if (touching.size === 1) { down = [e.clientX, e.clientY, e.timeStamp]; moved = false } else moved = true });
  r.domElement.addEventListener('pointercancel', e => { touching.delete(e.pointerId); moved = true });
  r.domElement.addEventListener('pointerup', e => {
    touching.delete(e.pointerId);
    if (!down || moved || touching.size || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 8 || e.timeStamp - down[2] > 500) return;
    const two = last && e.timeStamp - last.t < 400 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 30 ? last.p : null; last = null;
    if (two?.visible) return hide([two]);                                               // double tap: the part of the first tap, a moving one may be gone from here
    const b = r.domElement.getBoundingClientRect(); ray.setFromCamera(new THREE.Vector2((e.clientX - b.left) / b.width * 2 - 1, 1 - (e.clientY - b.top) / b.height * 2), cam);
    const h = ray.intersectObjects(parts.filter(p => p.visible), false).find(h => h.object.material.opacity > .5 && (!cutAx || plane.distanceToPoint(h.point) >= 0));
    pick(h ? h.object : null);
    if (h) { last = {p: h.object, t: e.timeStamp, x: e.clientX, y: e.clientY}; $('foot').inert = true; setTimeout(() => { $('foot').inert = false }, 400) }  // the card may open under the finger: the second tap goes through it
  });
  $('x').onclick = () => pick(null);
  $('hide').onclick = () => hide([picked]);
  $('undo1').onclick = () => back([gone.pop()]);
  $('undoall').onclick = () => back(gone.splice(0));
  $('solo').onclick = () => { const p = picked; pick(null); hide(parts.filter(q => q.visible && q !== p)); fit() };

  // panels
  for (const n of [...new Set(parts.map(p => p.userData.group))].sort())
    button($('groups'), n === 'hardware' ? 'Screws' : nice(n), () => { endDetail(); const on = parts.some(p => p.userData.group === n && p.visible); show(p => p.userData.group === n ? !on : p.visible, gone.map(s => s.filter(p => p.userData.group !== n)).filter(s => s.length)) }).dataset.g = n;
  button($('groups'), 'Show everything', () => { endDetail(); show(() => true) });
  for (const s of info.presets || []) button($('groups'), s.name, () => { endDetail(); show(({userData: u}) => !(s.hide_groups || []).includes(u.group) && !matches(u.part, s.hide_parts)) });
  for (const d of details) button($('details'), d.name, () => openDetail(d));
  document.querySelector('nav [data-p=details]').hidden = !details.length;
  for (const [n, v] of Object.entries({'Start view': info.view, ...VIEWS})) button($('views'), n, () => { if (v) dir = v; else heading(); fit() });
  for (const b of $('cut').querySelectorAll('[data-ax]')) b.onclick = () => { cutAx = b.dataset.ax; setCut() };
  $('pos').oninput = setCut;
  const closePanel = () => { for (const o of tabs) { o.setAttribute('aria-expanded', false); $(o.dataset.p).hidden = true } $('panel').hidden = true };
  const tabs = document.querySelectorAll('nav [data-p]');
  for (const b of tabs) b.onclick = () => {
    const open = b.getAttribute('aria-expanded') !== 'true';
    for (const o of tabs) { const on = o === b && open; o.setAttribute('aria-expanded', on); $(o.dataset.p).hidden = !on }
    $('panel').hidden = !open;
  };
  $('col').onclick = () => { colours(!real); before = null };
  new ResizeObserver(resize).observe($('stage')); resize(); setCut(); changed(); fit();
};
