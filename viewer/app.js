import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const $ = (id) => document.getElementById(id);
const API = "../";
const SETTING_IDS = ["loop", "blend", "root", "face", "yaw", "height", "speed", "scale", "fps", "up"];
const state = { slots: [], bvhs: [], bvh: null, bvhInfo: null, override: {}, clips: [], playing: true, loadToken: 0, tokenTracks: 0 };

function status(text, error = false) {
  $("status").textContent = text;
  $("status").classList.toggle("err", error);
}
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem("dragonGLB:" + k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("dragonGLB:" + k, JSON.stringify(v)); } catch { /* convenience only */ } },
};

async function call(path, body) {
  const res = await fetch(API + path, body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : undefined);
  const data = await res.json().catch(() => ({ error: res.statusText }));
  if (!res.ok || data.error) throw new Error(data.error || res.statusText);
  return data;
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { status(e.message, true); } };

// ---------- scene ----------
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
$("view").appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x15171b);
const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 2000);
camera.position.set(0, 1.4, 4);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 0.9, 0);
scene.add(new THREE.HemisphereLight(0xffffff, 0x444455, 2.0));
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(2, 4, 3);
scene.add(sun);
let grid = new THREE.GridHelper(10, 20, 0x555b66, 0x2c313a);
scene.add(grid);

let model = null, helper = null, mixer = null, action = null, nodes = new Map(), rest = new Map(), hips = null;
const clock = new THREE.Clock();

new ResizeObserver(() => {
  const { clientWidth: w, clientHeight: h } = $("view");
  if (!w || !h) return;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}).observe($("view"));

const lastHips = new THREE.Vector3();
let haveLast = false;
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 0.1);
  if (mixer && action) {
    mixer.update(state.playing ? dt : 0);
    const d = action.getClip().duration;
    if (state.playing) $("scrub").value = (action.time % d) / d;
    $("time").textContent = `${action.time.toFixed(2)} / ${d.toFixed(2)} s`;
    if ($("follow").checked && hips) {
      const p = hips.getWorldPosition(new THREE.Vector3());
      if (haveLast) {
        const move = p.clone().sub(lastHips).setY(0);
        camera.position.add(move);
        controls.target.add(move);
      }
      lastHips.copy(p);
      haveLast = true;
    }
  }
  controls.update();
  renderer.render(scene, camera);
});

function bounds() {
  const box = new THREE.Box3(), p = new THREE.Vector3();
  model.updateMatrixWorld(true);
  model.traverse((o) => { if (o.isBone) box.expandByPoint(o.getWorldPosition(p)); });
  return box;
}

function frameModel() {
  if (!model) return;
  const box = bounds(), size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3());
  const h = Math.max(size.y, size.x, 0.01);
  controls.target.copy(mid);
  camera.position.set(mid.x + h * 0.6, mid.y + h * 0.25, mid.z + h * 2.1);
  camera.near = h / 200;
  camera.far = h * 200;
  camera.updateProjectionMatrix();
  scene.remove(grid);
  grid = new THREE.GridHelper(h * 8, 32, 0x555b66, 0x2c313a);
  grid.position.y = box.min.y;
  scene.add(grid);
  haveLast = false;
}

function disposeModel() {
  if (!model) return;
  mixer?.stopAllAction();
  model.traverse((o) => {
    o.geometry?.dispose();
    for (const m of [o.material].flat().filter(Boolean)) {
      for (const v of Object.values(m)) if (v?.isTexture) v.dispose();
      m.dispose();
    }
  });
  scene.remove(model, helper);
  model = mixer = action = hips = null;
}

const loadGLB = guard(async () => {
  const name = $("glb").value;
  if (!name) return;
  const token = ++state.loadToken;
  state.tokenTracks++;
  disposeModel();
  status("Building lightweight preview...");
  const info = await call("glb_info?glb=" + encodeURIComponent(name));
  const res = await fetch(`${API}preview?glb=${encodeURIComponent(name)}&tris=${$("tris").value}`);
  if (!res.ok) throw new Error((await res.json()).error);
  const gltf = await new GLTFLoader().parseAsync(await res.arrayBuffer(), "");
  if (token !== state.loadToken) return;
  model = gltf.scene;
  scene.add(model);
  nodes = new Map();
  rest = new Map();
  for (const [obj, ref] of gltf.parser.associations) {
    if (obj.isObject3D && ref.nodes !== undefined) {
      nodes.set(ref.nodes, obj);
      rest.set(obj, [obj.position.clone(), obj.quaternion.clone()]);
    }
  }
  model.traverse((o) => { if (o.isSkinnedMesh) o.frustumCulled = false; });
  helper = new THREE.SkeletonHelper(model);
  helper.visible = $("bones").checked;
  scene.add(helper);
  frameModel();
  state.clips = store.get("clips:" + name, []);
  renderClips();
  $("outName").value = name.replace(/^.*\//, "").replace(/\.glb$/i, "") + "_anim";
  status(`${name}: ${info.size_mb} MB, ${Object.keys(info.map).length} body bones recognised.`);
  if (state.bvh) await refreshTracks();
});

// ---------- clip settings ----------
function settings() {
  return {
    start: +$("start").value, end: +$("end").value, loop: $("loop").checked, blend: +$("blend").value,
    root: $("root").value, face_forward: $("face").checked, yaw: +$("yaw").value, height: +$("height").value,
    speed: +$("speed").value || 1, scale: +$("scale").value || 1, fps: +$("fps").value, up: $("up").value,
    map: state.override,
  };
}

function showRange() {
  $("startOut").textContent = $("start").value;
  $("endOut").textContent = $("end").value;
}

const refreshTracks = guard(async () => {
  if (!model || !state.bvh) return;
  const token = ++state.tokenTracks;
  status("Retargeting...");
  const data = await call("retarget", { glb: $("glb").value, bvh: state.bvh, settings: settings() });
  if (token !== state.tokenTracks) return;
  const phase = action ? (action.time / action.getClip().duration) % 1 : 0;
  mixer?.stopAllAction();
  for (const [o, [p, q]] of rest) { o.position.copy(p); o.quaternion.copy(q); }
  const tracks = Object.entries(data.rotations).map(([i, v]) =>
    new THREE.QuaternionKeyframeTrack(nodes.get(+i).uuid + ".quaternion", data.times, v));
  hips = nodes.get(data.hips_node);
  tracks.push(new THREE.VectorKeyframeTrack(hips.uuid + ".position", data.times, data.hips));
  const clip = new THREE.AnimationClip("preview", -1, tracks);
  mixer = new THREE.AnimationMixer(model);
  action = mixer.clipAction(clip);
  action.play();
  action.time = phase * clip.duration;
  haveLast = false;
  status(`${state.bvh}: ${state.bvhInfo.frames} frames at ${state.bvhInfo.fps} fps, ${data.mapped} bones mapped.` +
    (data.preview_fps < +$("fps").value ? ` Previewing at ${data.preview_fps} fps; bake is full rate.` : ""));
});

let timer = null;
const later = () => { clearTimeout(timer); timer = setTimeout(refreshTracks, 250); };

async function selectBVH(path, saved) {
  state.bvh = path;
  state.tokenTracks++;
  const info = await call("bvh_info?bvh=" + encodeURIComponent(path));
  if (state.bvh !== path) return;
  state.bvhInfo = info;
  const max = info.frames - 1;
  for (const id of ["start", "end"]) $(id).max = max;
  if (saved) {
    const s = saved.settings;
    state.override = { ...s.map };
    $("start").value = s.start;
    $("end").value = s.end;
    $("name").value = saved.name;
    for (const id of SETTING_IDS) {
      const key = id === "face" ? "face_forward" : id, el = $(id);
      if (el.type === "checkbox") el.checked = s[key]; else el.value = s[key];
    }
  } else {
    state.override = store.get("map:" + info.signature, {});
    $("start").value = info.suggest_start;
    $("end").value = max;
    const stem = path.replace(/^.*\//, "").replace(/\.bvh$/i, "");
    $("name").value = stem;
    $("loop").checked = /walk|run|idle|jog|sprint|loop|cycle|march|sneak|crawl|swim/i.test(path);
    for (const id of ["yaw", "height"]) $(id).value = 0;
    for (const id of ["speed", "scale"]) $(id).value = 1;
  }
  showRange();
  renderMap();
  await refreshTracks();
}

function renderMap() {
  const info = state.bvhInfo;
  if (!info) return;
  $("maprows").replaceChildren(...state.slots.filter((s) => !/_(thumb|index|middle|ring|pinky)\d$/.test(s)).map((slot) => {
    const label = document.createElement("label"), sel = document.createElement("select");
    label.textContent = slot.replace("l_", "L ").replace("r_", "R ");
    sel.add(new Option("(none)", ""));
    for (const j of info.joints) sel.add(new Option(j, j));
    sel.value = slot in state.override ? state.override[slot] : info.map[slot] ?? "";
    sel.onchange = () => {
      state.override[slot] = sel.value;
      store.set("map:" + info.signature, state.override);
      later();
    };
    label.append(sel);
    return label;
  }));
}

// ---------- bake list ----------
function renderClips() {
  $("clips").replaceChildren(...state.clips.map((c, i) => {
    const li = document.createElement("li"), span = document.createElement("span"), x = document.createElement("button");
    span.textContent = `${c.name}${c.settings.loop ? "  (loop)" : ""}`;
    span.title = `${c.bvh}  frames ${c.settings.start}-${c.settings.end}. Click to reload.`;
    span.onclick = guard(async () => { $("bvh").value = c.bvh; await selectBVH(c.bvh, c); });
    x.textContent = "✕";
    x.onclick = () => { state.clips.splice(i, 1); saveClips(); };
    li.append(span, x);
    return li;
  }));
}
function saveClips() {
  store.set("clips:" + $("glb").value, state.clips);
  renderClips();
}

// ---------- files ----------
function renderBVHList() {
  const f = $("filter").value.toLowerCase();
  const hits = state.bvhs.filter((b) => b.toLowerCase().includes(f));
  $("bvh").replaceChildren(...hits.slice(0, 6000).map((b) => new Option(b, b)));
  if (state.bvh) $("bvh").value = state.bvh;
}

const loadFiles = guard(async () => {
  const data = await call("files");
  state.slots = data.slots;
  state.bvhs = data.bvhs;
  const current = $("glb").value;
  $("glb").replaceChildren(...data.glbs.map((g) => new Option(g, g)));
  if (data.glbs.includes(current)) $("glb").value = current;
  renderBVHList();
  if (!data.glbs.length) status(`Add files with the button, or copy them into ${data.glb_dir} and ${data.bvh_dir}`);
  else if ($("glb").value !== current || !model) await loadGLB();
});

$("upload").onchange = guard(async (e) => {
  const form = new FormData();
  for (const f of e.target.files) form.append("files", f, f.name);
  status("Uploading...");
  const res = await fetch(API + "upload", { method: "POST", headers: { "X-Dragon": "1" }, body: form });
  if (!res.ok) throw new Error("Upload failed: " + res.statusText + " (large files can be copied into the input folders instead)");
  const { saved } = await res.json();
  e.target.value = "";
  status(`Added ${saved.length} file(s).`);
  await loadFiles();
});

$("glb").onchange = loadGLB;
$("tris").onchange = loadGLB;
$("refresh").onclick = loadFiles;
$("filter").oninput = renderBVHList;
$("bvh").onchange = guard(() => selectBVH($("bvh").value));
for (const id of SETTING_IDS) $(id).onchange = later;
$("start").oninput = () => { if (+$("start").value > +$("end").value) $("end").value = $("start").value; showRange(); later(); };
$("end").oninput = () => { if (+$("end").value < +$("start").value) $("start").value = $("end").value; showRange(); later(); };

$("findLoop").onclick = guard(async () => {
  if (!state.bvh) return;
  status("Searching for a loop...");
  const r = await call("find_loop", { bvh: state.bvh, settings: settings(), from: +$("start").value, to: +$("end").value });
  $("start").value = r.start;
  $("end").value = r.end;
  $("loop").checked = true;
  showRange();
  await refreshTracks();
});
$("mapreset").onclick = () => {
  if (!state.bvhInfo) return;
  state.override = {};
  store.set("map:" + state.bvhInfo.signature, {});
  renderMap();
  later();
};
$("add").onclick = () => {
  if (!state.bvh || !model) return status("Load a character and a BVH first.", true);
  const name = $("name").value.trim() || "clip";
  const clip = { bvh: state.bvh, name, settings: settings() };
  clip.settings.map = { ...state.override };
  const i = state.clips.findIndex((c) => c.name === name);
  if (i >= 0) state.clips[i] = clip; else state.clips.push(clip);
  saveClips();
  status(`${i >= 0 ? "Updated" : "Added"} "${name}" (${state.clips.length} in the list).`);
};
$("bake").onclick = guard(async () => {
  if (!state.clips.length) return status("Add at least one clip to the bake list.", true);
  $("bake").disabled = true;
  try {
    status("Baking...");
    const r = await call("bake", { glb: $("glb").value, clips: state.clips, out_name: $("outName").value, keep_existing: $("keep").checked });
    $("result").textContent = `${r.path} (${r.size_mb} MB): ${r.names.join(", ")}`;
    status("Baked. Your original GLB is unchanged.");
    const msg = { type: "dragon_baked", path: r.path };
    for (const w of [window.parent, window.opener]) if (w && w !== window) w.postMessage(msg, location.origin);
  } finally {
    $("bake").disabled = false;
  }
});

$("play").onclick = () => { state.playing = !state.playing; $("play").textContent = state.playing ? "Pause" : "Play"; };
$("scrub").oninput = () => {
  if (!action) return;
  state.playing = false;
  $("play").textContent = "Play";
  action.time = +$("scrub").value * action.getClip().duration * 0.9999;
};
$("bones").onchange = () => { if (helper) helper.visible = $("bones").checked; };
$("follow").onchange = () => { haveLast = false; };
$("frameBtn").onclick = frameModel;

loadFiles();
