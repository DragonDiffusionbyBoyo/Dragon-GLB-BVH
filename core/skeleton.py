"""Rest pose of the skeleton inside a GLB."""
import numpy as np

from . import quat, rig


def mat_to_quat(m):
    t = np.trace(m)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2
        q = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, s / 4]
    else:
        i = int(np.argmax(np.diag(m)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = np.sqrt(1.0 + m[i, i] - m[j, j] - m[k, k]) * 2
        q = [0.0] * 4
        q[i] = s / 4
        q[j] = (m[j, i] + m[i, j]) / s
        q[k] = (m[k, i] + m[i, k]) / s
        q[3] = (m[k, j] - m[j, k]) / s
    return quat.norm(np.array(q))


def local_trs(node):
    if "matrix" in node:
        m = np.array(node["matrix"], float).reshape(4, 4).T
        s = np.linalg.norm(m[:3, :3], axis=0)
        return m[:3, 3], mat_to_quat(m[:3, :3] / s), s
    return (np.array(node.get("translation", [0, 0, 0]), float),
            np.array(node.get("rotation", [0, 0, 0, 1]), float),
            np.array(node.get("scale", [1, 1, 1]), float))


class Skeleton:
    def __init__(self, gltf):
        nodes = gltf.get("nodes", [])
        skins = gltf.get("skins", [])
        if not skins:
            raise ValueError("This GLB has no skin (it is not rigged). Rig it first, e.g. with Mixamo.")
        self.joints = sorted({j for s in skins for j in s["joints"]})
        self.parent = [-1] * len(nodes)
        for i, n in enumerate(nodes):
            for c in n.get("children", []):
                self.parent[c] = i
        self.local = [local_trs(n) for n in nodes]
        self.world_m = [None] * len(nodes)
        self.world_q = [None] * len(nodes)
        order = []
        stack = [i for i in range(len(nodes)) if self.parent[i] < 0]
        while stack:
            i = stack.pop()
            order.append(i)
            stack.extend(nodes[i].get("children", []))
            t, r, s = self.local[i]
            x, y, z, w = r
            R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                          [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
            m = np.eye(4)
            m[:3, :3] = R * s
            m[:3, 3] = t
            p = self.parent[i]
            self.world_m[i] = m if p < 0 else self.world_m[p] @ m
            self.world_q[i] = r if p < 0 else quat.mul(self.world_q[p], r)
        self.order = order
        self.names = [n.get("name", f"node{i}") for i, n in enumerate(nodes)]
        # Map only over skin joints (nearest joint ancestor acts as parent).
        jset = set(self.joints)
        sub = []
        for j in self.joints:
            p = self.parent[j]
            while p >= 0 and p not in jset:
                p = self.parent[p]
            sub.append(self.joints.index(p) if p >= 0 else -1)
        found = rig.auto_map([self.names[j] for j in self.joints], sub)
        self.map = {slot: self.joints[i] for slot, i in found.items()}

    def pos(self, node):
        return self.world_m[node][:3, 3]
