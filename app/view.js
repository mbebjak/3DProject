// The viewer: touch rotate / zoom / pan, tap a part, hide, groups, presets, cut, materials or design colours. Draws only on a change.
import * as THREE from 'three';
import {OrbitControls} from './vendor/three/controls/OrbitControls.js';
import {GLTFLoader} from './vendor/three/loaders/GLTFLoader.js';
import {RoomEnvironment} from './vendor/three/environments/RoomEnvironment.js';
const $ = i => document.getElementById(i), V3 = THREE.Vector3;
const KIND = {printed: 'Printed part', bought: 'Bought part', screws: 'Screws', shown: 'Not a separate part'};
const VIEWS = {Front: [0, -1, .0001], Rear: [0, 1, .0001], Left: [1, 0, .0001], Right: [-1, 0, .0001], Top: [0, -.001, 1], Underneath: [.35, -.6, -.7], 'Fit to screen': null};
const matches = (name, pats = []) => pats.some(p => p.endsWith('*') ? name.startsWith(p.slice(0, -1)) : name === p);
const nice = n => { n = n.replace(/^hw_/, 'screws: ').replace(/^bought_/, '').replace(/_ax(\d)/, ', axle $1').replace(/_/g, ' '); return n[0].toUpperCase() + n.slice(1) };
const button = (box, text, click) => { const b = document.createElement('button'); b.textContent = text; b.onclick = click; box.append(b); return b };

export const view = async (info, glb) => {
  const g = await new GLTFLoader().parseAsync(glb, ''), parts = [], full = new THREE.Box3();
  g.scene.updateMatrixWorld(true);
  g.scene.traverse(o => { if (o.isMesh) parts.push(o) });
  for (const p of parts) { p.castShadow = p.receiveShadow = p.userData.real[3] === 1; full.expandByObject(p) }
  const mid = full.getCenter(new V3()), k = full.getSize(new V3()).length() / 600;        // 1 for a model of about 0.5 m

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
  let dir = info.view, real = true, picked = null;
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
      const i = 'xyz'.indexOf(cutAx), a = full.min.getComponent(i), b = full.max.getComponent(i), n = [0, 0, 0], at = a + (b - a) * $('pos').value / 100;
      n[i] = cutAx === 'y' ? 1 : -1; plane.normal.set(...n); plane.constant = -n[i] * at;
    }
    for (const m of mats.values()) { const on = !!m.clippingPlanes; m.clippingPlanes = cutAx ? [plane] : null; if (on !== !!cutAx) m.needsUpdate = true }
    for (const b of $('cut').querySelectorAll('[data-ax]')) b.setAttribute('aria-pressed', b.dataset.ax === cutAx);
    paint();
  };

  // parts
  const pick = p => {
    picked = p; $('info').hidden = !p;
    if (p) { const u = p.userData; $('iname').textContent = nice(u.part); $('isub').textContent = (KIND[u.kind] || u.kind) + (u.kind === 'screws' ? '' : ', ' + u.size.join(' x ') + ' mm') }
    paint();
  };
  const changed = () => {
    if (picked && !picked.visible) pick(null);
    for (const b of $('groups').querySelectorAll('[data-g]')) b.setAttribute('aria-pressed', parts.some(p => p.userData.group === b.dataset.g && p.visible));
    r.shadowMap.needsUpdate = true; draw();
  };
  const show = test => { for (const p of parts) p.visible = test(p); changed() };
  const ray = new THREE.Raycaster(); let down = null, moved = false; const touching = new Set();
  r.domElement.addEventListener('pointerdown', e => { touching.add(e.pointerId); if (touching.size === 1) { down = [e.clientX, e.clientY, Date.now()]; moved = false } else moved = true });
  r.domElement.addEventListener('pointercancel', e => { touching.delete(e.pointerId); moved = true });
  r.domElement.addEventListener('pointerup', e => {
    touching.delete(e.pointerId);
    if (!down || moved || touching.size || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 8 || Date.now() - down[2] > 500) return;
    const b = r.domElement.getBoundingClientRect(); ray.setFromCamera(new THREE.Vector2((e.clientX - b.left) / b.width * 2 - 1, 1 - (e.clientY - b.top) / b.height * 2), cam);
    const h = ray.intersectObjects(parts.filter(p => p.visible), false).find(h => h.object.material.opacity > .5 && (!cutAx || plane.distanceToPoint(h.point) >= 0));
    pick(h ? h.object : null);
  });
  $('x').onclick = () => pick(null);
  $('hide').onclick = () => { picked.visible = false; changed() };
  $('solo').onclick = () => { const p = picked; pick(null); show(q => q === p); fit() };

  // panels
  for (const n of [...new Set(parts.map(p => p.userData.group))].sort())
    button($('groups'), n === 'hardware' ? 'Screws' : nice(n), () => { const on = parts.some(p => p.userData.group === n && p.visible); show(p => p.userData.group === n ? !on : p.visible) }).dataset.g = n;
  button($('groups'), 'Show everything', () => show(() => true));
  for (const s of info.presets || []) button($('groups'), s.name, () => show(({userData: u}) => !(s.hide_groups || []).includes(u.group) && !matches(u.part, s.hide_parts)));
  for (const [n, v] of Object.entries({'Start view': info.view, ...VIEWS})) button($('views'), n, () => { dir = v || cam.position.clone().sub(ctl.target).toArray(); fit() });
  for (const b of $('cut').querySelectorAll('[data-ax]')) b.onclick = () => { cutAx = b.dataset.ax; setCut() };
  $('pos').oninput = setCut;
  const tabs = document.querySelectorAll('nav [data-p]');
  for (const b of tabs) b.onclick = () => {
    const open = b.getAttribute('aria-expanded') !== 'true';
    for (const o of tabs) { const on = o === b && open; o.setAttribute('aria-expanded', on); $(o.dataset.p).hidden = !on }
    $('panel').hidden = !open;
  };
  $('col').onclick = () => { real = !real; $('col').textContent = real ? 'Colours' : 'Materials'; paint() };
  new ResizeObserver(resize).observe($('stage')); resize(); setCut(); changed(); fit();
};
