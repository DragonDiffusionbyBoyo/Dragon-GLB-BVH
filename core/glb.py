"""Minimal GLB reader/writer (numpy only)."""
import json
import struct

import numpy as np

CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


class GLB:
    def __init__(self, path):
        with open(path, "rb") as f:
            data = f.read()
        if data[:4] != b"glTF":
            raise ValueError("Not a binary glTF (.glb) file")
        off, self.json, self.bin = 12, None, b""
        while off + 8 <= len(data):
            length, kind = struct.unpack_from("<II", data, off)
            chunk = data[off + 8: off + 8 + length]
            if kind == 0x4E4F534A:
                self.json = json.loads(chunk.decode("utf-8"))
            elif kind == 0x004E4942:
                self.bin = chunk
            off += 8 + length
        if self.json is None:
            raise ValueError("GLB has no JSON chunk")

    def accessor(self, i):
        a = self.json["accessors"][i]
        if "sparse" in a:
            raise ValueError("Sparse accessors are not supported")
        dtype, n, count = CT[a["componentType"]], NC[a["type"]], a["count"]
        bv = self.json["bufferViews"][a["bufferView"]]
        start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        item = np.dtype(dtype).itemsize * n
        stride = bv.get("byteStride") or item
        raw = np.frombuffer(self.bin, np.uint8, (count - 1) * stride + item if count else 0, start)
        if stride != item and count:
            raw = raw[np.arange(count)[:, None] * stride + np.arange(item)]
        return np.ascontiguousarray(raw).view(dtype).reshape(count, n)


def write_glb(path, gltf, blob):
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js += b" " * (-len(js) % 4)
    pad = b"\0" * (-len(blob) % 4)
    total = 12 + 8 + len(js) + (8 + len(blob) + len(pad) if blob else 0)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        if blob:
            f.write(struct.pack("<II", len(blob) + len(pad), 0x004E4942))
            f.write(blob)
            f.write(pad)
