"""HTTP routes. Works inside ComfyUI or from run_standalone.py."""
import asyncio
import hashlib
import os
import re

import numpy as np
from aiohttp import web

from .core import retarget as R
from .core.bake import bake
from .core.bvh import BVH
from .core.glb import GLB
from .core.preview import make_preview
from .core.rig import SLOTS
from .core.skeleton import Skeleton

HERE = os.path.dirname(os.path.abspath(__file__))
PREVIEW_MAX_SAMPLES = 2400
_bvh_cache = {}


class Dirs:
    def __init__(self, input_dir, output_dir, temp_dir):
        self.glb = os.path.join(input_dir, "dragon_glb")
        self.bvh = os.path.join(input_dir, "dragon_bvh")
        self.out = os.path.join(output_dir, "dragon_glb")
        self.tmp = os.path.join(temp_dir, "dragon_glb_preview")
        for d in (self.glb, self.bvh, self.out, self.tmp):
            os.makedirs(d, exist_ok=True)


def safe(base, rel):
    base = os.path.realpath(base)
    path = os.path.realpath(os.path.join(base, rel or ""))
    if path == base or os.path.commonpath([base, path]) != base or not os.path.isfile(path):
        raise ValueError(f"File not found: {rel}")
    return path


def listing(base, ext):
    out = []
    for root, _, files in os.walk(base):
        out += [os.path.relpath(os.path.join(root, f), base).replace("\\", "/")
                for f in files if f.lower().endswith(ext)]
    return sorted(out, key=str.lower)


def load_bvh(path):
    key = (path, os.path.getmtime(path))
    if key not in _bvh_cache:
        if len(_bvh_cache) >= 4:
            _bvh_cache.pop(next(iter(_bvh_cache)))
        _bvh_cache[key] = BVH(path)
    return _bvh_cache[key]


def register(routes, dirs):
    def endpoint(method, path):
        def wrap(fn):
            async def handler(request):
                try:
                    args = dict(request.query)
                    if method == "post":
                        # JSON only, so another website cannot post here with a plain form.
                        if request.content_type != "application/json":
                            return web.json_response({"error": "JSON body required"}, status=415)
                        args.update(await request.json())
                    result = await asyncio.get_running_loop().run_in_executor(None, fn, args)
                    if isinstance(result, web.StreamResponse):
                        return result
                    return web.json_response(result)
                except (ValueError, KeyError, IndexError, OSError) as e:
                    return web.json_response({"error": str(e)}, status=400)
            getattr(routes, method)("/dragon_glbbvh/" + path)(handler)
            return fn
        return wrap

    @endpoint("get", "files")
    def files(_):
        return {"glbs": listing(dirs.glb, ".glb"), "bvhs": listing(dirs.bvh, ".bvh"),
                "glb_dir": dirs.glb, "bvh_dir": dirs.bvh, "out_dir": dirs.out, "slots": SLOTS}

    async def upload(request):
        if request.headers.get("X-Dragon") != "1":
            return web.json_response({"error": "Missing upload header"}, status=403)
        saved = []
        reader = await request.multipart()
        async for part in reader:
            name = re.sub(r"[^\w.\- ()]", "_", os.path.basename(part.filename or ""))
            ext = os.path.splitext(name)[1].lower()
            if ext not in (".glb", ".bvh") or name.startswith("."):
                continue
            base = dirs.glb if ext == ".glb" else dirs.bvh
            os.makedirs(base, exist_ok=True)
            stem, n, target = os.path.splitext(name)[0], 2, os.path.join(base, name)
            while os.path.exists(target):
                target = os.path.join(base, f"{stem}_{n}{ext}")
                n += 1
            with open(target, "wb") as f:
                while chunk := await part.read_chunk(1 << 20):
                    f.write(chunk)
            saved.append(os.path.basename(target))
        return web.json_response({"saved": saved})

    routes.post("/dragon_glbbvh/upload")(upload)

    @endpoint("get", "glb_info")
    def glb_info(a):
        path = safe(dirs.glb, a["glb"])
        glb = GLB(path)
        skel = Skeleton(glb.json)
        return {"map": {s: skel.names[i] for s, i in skel.map.items()},
                "animations": [x.get("name", "") for x in glb.json.get("animations", [])],
                "size_mb": round(os.path.getsize(path) / 1e6, 1)}

    @endpoint("get", "preview")
    def preview(a):
        path = safe(dirs.glb, a["glb"])
        tris = int(max(5000, min(int(a.get("tris", 60000)), 500000)))
        key = hashlib.sha1(f"{path}|{os.path.getmtime(path)}|{tris}".encode()).hexdigest()[:20]
        dst = os.path.join(dirs.tmp, key + ".glb")
        if not os.path.exists(dst):
            # ComfyUI wipes its temp folder, so recreate ours at the point of use.
            os.makedirs(dirs.tmp, exist_ok=True)
            make_preview(path, dst + ".part", max_tris=tris)
            os.replace(dst + ".part", dst)
        return web.FileResponse(dst, headers={"Content-Type": "model/gltf-binary"})

    @endpoint("get", "bvh_info")
    def bvh_info(a):
        b = load_bvh(safe(dirs.bvh, a["bvh"]))
        smap = R.source_map(b)
        return {"joints": [n for n in b.names if not n.endswith("_End")], "frames": b.frames,
                "fps": round(1 / b.frame_time, 3), "suggest_start": R.suggest_start(b),
                "map": {s: b.names[i] for s, i in smap.items()},
                "signature": hashlib.sha1("|".join(b.names).encode()).hexdigest()[:12]}

    @endpoint("post", "retarget")
    def retarget(a):
        b = load_bvh(safe(dirs.bvh, a["bvh"]))
        skel = Skeleton(GLB(safe(dirs.glb, a["glb"])).json)
        s = dict(a.get("settings") or {})
        # Long clips are previewed at a lower rate. The bake always uses the full rate.
        start = int(s.get("start") or 0)
        end = s.get("end")
        end = b.frames - 1 if end is None else int(end)
        secs = max(0.0, (end - start) * b.frame_time / max(float(s.get("speed", 1)), 0.01))
        fps = float(s.get("fps", 30))
        if secs * fps > PREVIEW_MAX_SAMPLES:
            s["fps"] = PREVIEW_MAX_SAMPLES / secs
        res = R.retarget(b, skel, s)
        flat = lambda x: np.round(x, 6).reshape(-1).tolist()
        return {"times": flat(res["times"]), "hips_node": res["hips_node"], "hips": flat(res["hips"]),
                "rotations": {str(k): flat(v) for k, v in res["rotations"].items()},
                "preview_fps": round(float(s.get("fps", fps)), 2), "mapped": len(res["mapping"])}

    @endpoint("post", "find_loop")
    def find_loop(a):
        s = a.get("settings") or {}
        start, end = R.find_loop(load_bvh(safe(dirs.bvh, a["bvh"])), s.get("map"),
                                 a.get("from", 0), a.get("to"), float(a.get("min_s", 0.4)),
                                 float(a.get("max_s", 4.0)))
        return {"start": start, "end": end}

    @endpoint("post", "bake")
    def do_bake(a):
        src = safe(dirs.glb, a["glb"])
        clips = [{"bvh": safe(dirs.bvh, c["bvh"]), "name": c.get("name"), "settings": c.get("settings")}
                 for c in a["clips"]]
        stem = re.sub(r"[^\w\-]+", "_", a.get("out_name") or os.path.splitext(os.path.basename(src))[0] + "_anim")
        out, n = os.path.join(dirs.out, stem + ".glb"), 2
        while os.path.exists(out):
            out, n = os.path.join(dirs.out, f"{stem}_{n}.glb"), n + 1
        os.makedirs(dirs.out, exist_ok=True)
        names = bake(src, clips, out, bool(a.get("keep_existing", False)))
        return {"path": out, "names": names, "size_mb": round(os.path.getsize(out) / 1e6, 1)}

    routes.static("/dragon_glbbvh/app", os.path.join(HERE, "viewer"))
