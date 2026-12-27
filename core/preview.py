"""Build a lightweight stand-in GLB for the browser. Node indices stay identical."""
import copy
import io

import numpy as np

from .glb import GLB, write_glb


def cluster(pos, uv, tris, budget):
    """Vertex clustering: returns (kept vertex ids, remapped triangles)."""
    lo = pos.min(0)
    size = float((pos.max(0) - lo).max()) or 1.0
    res = max(16.0, np.sqrt(budget) * 1.1)
    for _ in range(8):
        cell = ((pos - lo) / size * res).astype(np.int64)
        if uv is not None:
            cell = np.concatenate([cell, np.floor(uv * 24).astype(np.int64)], 1)
        _, first, inverse = np.unique(cell, axis=0, return_index=True, return_inverse=True)
        t = inverse.reshape(-1)[tris]
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
        if len(t) <= budget * 1.2:
            break
        res *= max(0.5, np.sqrt(budget / len(t)))
    return first, t


def make_preview(src, dst, max_tris=60000, max_tex=1024):
    glb = GLB(src)
    g = glb.json
    unsupported = {"KHR_draco_mesh_compression", "EXT_meshopt_compression"} & set(g.get("extensionsRequired", []))
    if unsupported:
        raise ValueError("Compressed GLB (Draco/meshopt) is not supported; re-export without compression.")
    out = copy.deepcopy(g)
    out.pop("animations", None)
    accessors, views, blob = [], [], bytearray()

    def add_view(data):
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob.extend(data)
        return len(views) - 1

    def add_acc(arr, template, minmax=False):
        acc = {"bufferView": add_view(np.ascontiguousarray(arr).tobytes()),
               "componentType": template["componentType"], "type": template["type"], "count": len(arr)}
        if template.get("normalized"):
            acc["normalized"] = True
        if minmax:
            acc["min"], acc["max"] = arr.min(0).tolist(), arr.max(0).tolist()
        accessors.append(acc)
        return len(accessors) - 1

    def tri_count(p):
        a = p.get("indices", p["attributes"]["POSITION"])
        return g["accessors"][a]["count"] // 3

    total = sum(tri_count(p) for m in g.get("meshes", []) for p in m["primitives"]) or 1
    shown = 0
    for mi, mesh in enumerate(g.get("meshes", [])):
        for pi, prim in enumerate(mesh["primitives"]):
            op = out["meshes"][mi]["primitives"][pi]
            op.pop("targets", None)
            attrs = {k: v for k, v in prim["attributes"].items()
                     if k in ("POSITION", "NORMAL", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0", "COLOR_0")}
            data = {k: glb.accessor(v) for k, v in attrs.items()}
            n = len(data["POSITION"])
            idx = glb.accessor(prim["indices"]).reshape(-1) if "indices" in prim else np.arange(n)
            keep, tris = np.arange(n), None
            if prim.get("mode", 4) == 4:
                tris = idx[:len(idx) // 3 * 3].reshape(-1, 3).astype(np.int64)
                budget = max(500, int(max_tris * len(tris) / total))
                if total > max_tris and len(tris) > budget:
                    uv = data.get("TEXCOORD_0")
                    if uv is not None and uv.dtype != np.float32:
                        uv = uv.astype(np.float32) / np.iinfo(uv.dtype).max
                    keep, tris = cluster(data["POSITION"].astype(np.float64), uv, tris, budget)
                shown += len(tris)
                idx = tris.reshape(-1)
            op["attributes"] = {k: add_acc(data[k][keep], g["accessors"][v], k == "POSITION")
                                for k, v in attrs.items()}
            op["indices"] = add_acc(idx.astype(np.uint32).reshape(-1, 1),
                                    {"componentType": 5125, "type": "SCALAR"})
    if "meshes" in out:
        for m in out["meshes"]:
            m.pop("weights", None)

    for skin in out.get("skins", []):
        if "inverseBindMatrices" in skin:
            src_i = skin["inverseBindMatrices"]
            skin["inverseBindMatrices"] = add_acc(glb.accessor(src_i), g["accessors"][src_i])

    for i, img in enumerate(g.get("images", [])):
        if "bufferView" not in img:
            continue
        bv = g["bufferViews"][img["bufferView"]]
        start = bv.get("byteOffset", 0)
        data = glb.bin[start:start + bv["byteLength"]]
        mime = img.get("mimeType", "image/png")
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data))
            if max(im.size) > max_tex:
                im.thumbnail((max_tex, max_tex))
                buf = io.BytesIO()
                im.save(buf, "PNG")
                data, mime = buf.getvalue(), "image/png"
        except Exception:
            pass  # leave formats PIL cannot read (e.g. KTX2) as they are
        out["images"][i]["bufferView"] = add_view(data)
        out["images"][i]["mimeType"] = mime

    out["accessors"], out["bufferViews"] = accessors, views
    out["buffers"] = [{"byteLength": len(blob)}]
    write_glb(dst, out, bytes(blob))
    return {"triangles": int(total), "preview_triangles": int(shown)}
