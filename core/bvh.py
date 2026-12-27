"""BVH parser and forward kinematics."""
import numpy as np

from . import quat


class BVH:
    def __init__(self, path):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        head, sep, motion = text.partition("MOTION")
        if not sep:
            raise ValueError("No MOTION block in BVH file")
        tok = head.split()
        self.names, self.parents, self.offsets, self.channels = [], [], [], []
        stack, i, end_parent, pending = [], 0, False, None
        while i < len(tok):
            t = tok[i]
            if t in ("ROOT", "JOINT"):
                j = i + 1
                parts = []
                while tok[j] != "{":
                    parts.append(tok[j])
                    j += 1
                self.names.append(" ".join(parts))
                self.parents.append(stack[-1] if stack else -1)
                self.offsets.append([0.0, 0.0, 0.0])
                self.channels.append([])
                pending = len(self.names) - 1
                i = j
                continue
            if t == "End":
                self.names.append(self.names[stack[-1]] + "_End")
                self.parents.append(stack[-1])
                self.offsets.append([0.0, 0.0, 0.0])
                self.channels.append([])
                pending = len(self.names) - 1
                i += 2
                continue
            if t == "{":
                stack.append(pending)
            elif t == "}":
                stack.pop()
            elif t == "OFFSET":
                self.offsets[stack[-1]] = [float(v) for v in tok[i + 1:i + 4]]
                i += 3
            elif t == "CHANNELS":
                n = int(tok[i + 1])
                self.channels[stack[-1]] = tok[i + 2:i + 2 + n]
                i += 1 + n
            i += 1
        self.offsets = np.array(self.offsets, float)

        lines = motion.strip().split("\n")
        start, self.frame_time = 0, 1 / 30
        for k, line in enumerate(lines[:5]):
            s = line.strip()
            if s.lower().startswith("frame time"):
                self.frame_time = float(s.split(":")[1])
                start = k + 1
        nch = sum(len(c) for c in self.channels)
        vals = np.array(" ".join(lines[start:]).split(), float)
        n = len(vals) // nch if nch else 0
        if n < 1:
            raise ValueError("BVH file contains no frames")
        self.data = vals[:n * nch].reshape(n, nch)
        self.frames = n

    def fk(self, idx=None):
        """World rotations (F,J,4) and positions (F,J,3) for the given frame indices."""
        data = self.data if idx is None else self.data[idx]
        F, J = len(data), len(self.names)
        rots = np.zeros((F, J, 4))
        rots[..., 3] = 1
        pos = np.zeros((F, J, 3))
        col = 0
        for j in range(J):
            local_q = np.tile([0.0, 0, 0, 1], (F, 1))
            local_p = np.tile(self.offsets[j], (F, 1))
            posed = {}
            for ch in self.channels[j]:
                v = data[:, col]
                col += 1
                axis = "xyz".index(ch[0].lower())
                if ch.lower().endswith("rotation"):
                    unit = np.zeros(3)
                    unit[axis] = 1
                    local_q = quat.mul(local_q, quat.axis_angle(unit, np.radians(v)))
                else:
                    posed[axis] = v
            # Position channels replace the offset (the usual convention).
            for axis, v in posed.items():
                local_p[:, axis] = v
            p = self.parents[j]
            if p < 0:
                rots[:, j], pos[:, j] = local_q, local_p
            else:
                rots[:, j] = quat.mul(rots[:, p], local_q)
                pos[:, j] = pos[:, p] + quat.rot(rots[:, p], local_p)
        return rots, pos

    def rest_positions(self):
        out = np.zeros((len(self.names), 3))
        for j, p in enumerate(self.parents):
            out[j] = self.offsets[j] + (out[p] if p >= 0 else 0)
        return out
