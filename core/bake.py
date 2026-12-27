"""Append animation clips to the original GLB without touching its mesh or textures."""
import copy
import os
import re

import numpy as np

from .bvh import BVH
from .glb import GLB, write_glb
from .retarget import retarget
from .skeleton import Skeleton


def clip_name(name, loop, taken):
    """Godot sets the loop flag for names that start or end with 'loop' or 'cycle'."""
    name = re.sub(r"[^\w\-]+", "_", (name or "").strip()).strip("_-") or "clip"
    if loop:
        name = re.sub(r"(?i)^(loop|cycle)[_\-]*|[_\-]*(loop|cycle)$", "", name) or "clip"
    else:
        # A one-shot must not be picked up as looping by accident.
        while re.search(r"(?i)^(loop|cycle)|(loop|cycle)$", name):
            name = re.sub(r"(?i)^(loop|cycle)[_\-]*|[_\-]*(loop|cycle)$", "", name) or "clip"
    suffix = "-loop" if loop else ""
    out, n = name + suffix, 2
    while out.lower() in taken:
        out, n = f"{name}_{n}{suffix}", n + 1
    taken.add(out.lower())
    return out


def bake(glb_path, clips, out_path, keep_existing=True):
    """clips: [{"bvh": path, "name": str, "settings": {...}}]."""
    if not clips:
        raise ValueError("No clips to bake.")
    if os.path.abspath(out_path) == os.path.abspath(glb_path):
        raise ValueError("Refusing to overwrite the source GLB.")
    glb = GLB(glb_path)
    skel = Skeleton(glb.json)
    g = copy.deepcopy(glb.json)
    buffers = g.get("buffers") or [{"byteLength": 0}]
    if len(buffers) != 1 or "uri" in buffers[0]:
        raise ValueError("Only self-contained single-buffer GLB files are supported.")
    blob = bytearray(glb.bin[:buffers[0]["byteLength"]])
    g["buffers"] = buffers
    g.setdefault("bufferViews", [])
    g.setdefault("accessors", [])

    def add(arr, kind, minmax=False):
        arr = np.ascontiguousarray(arr, np.float32)
        blob.extend(b"\0" * (-len(blob) % 4))
        g["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": arr.nbytes})
        blob.extend(arr.tobytes())
        acc = {"bufferView": len(g["bufferViews"]) - 1, "componentType": 5126,
               "count": len(arr), "type": kind}
        if minmax:
            acc["min"], acc["max"] = [float(arr.min())], [float(arr.max())]
        g["accessors"].append(acc)
        return len(g["accessors"]) - 1

    # Old accessors stay in the file if dropped; that is harmless and keeps indices stable.
    anims = list(g.get("animations", [])) if keep_existing else []
    taken = {a.get("name", "").lower() for a in anims}
    names = []
    for clip in clips:
        settings = dict(clip.get("settings") or {})
        res = retarget(BVH(clip["bvh"]), skel, settings)
        name = clip_name(clip.get("name"), settings.get("loop"), taken)
        t = add(res["times"].reshape(-1, 1), "SCALAR", True)
        samplers, channels = [], []

        def channel(node, path, output):
            samplers.append({"input": t, "output": output, "interpolation": "LINEAR"})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": path}})

        for node, q in res["rotations"].items():
            channel(node, "rotation", add(q, "VEC4"))
        channel(res["hips_node"], "translation", add(res["hips"], "VEC3"))
        anims.append({"name": name, "samplers": samplers, "channels": channels})
        names.append(name)

    g["animations"] = anims
    # Animated nodes must use TRS, not a matrix.
    for i in {c["target"]["node"] for a in anims for c in a["channels"] if "node" in c["target"]}:
        node = g["nodes"][i]
        if "matrix" in node:
            tr, r, s = skel.local[i]
            del node["matrix"]
            node.update(translation=tr.tolist(), rotation=r.tolist(), scale=s.tolist())
    g["buffers"][0]["byteLength"] = len(blob)
    write_glb(out_path, g, bytes(blob))
    return names
