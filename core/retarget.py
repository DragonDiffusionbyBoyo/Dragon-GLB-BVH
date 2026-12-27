"""Retarget a BVH clip onto a GLB skeleton using world-space rotation deltas."""
import numpy as np

from . import quat, rig

DEFAULTS = {
    "fps": 30, "start": 0, "end": None, "root": "in_place", "face_forward": True,
    "yaw": 0.0, "height": 0.0, "scale": 1.0, "up": "auto", "loop": False,
    "blend": 0.25, "speed": 1.0, "map": {},
}

UP = np.array([0.0, 1.0, 0.0])
# Limb bones whose rest direction must be lined up (A-pose against T-pose etc).
ALIGN_CHILD = {}
for s in "lr":
    ALIGN_CHILD.update({f"{s}_arm": [f"{s}_forearm"], f"{s}_forearm": [f"{s}_hand"],
                        f"{s}_hand": [f"{s}_middle1", f"{s}_index1"],
                        f"{s}_upleg": [f"{s}_leg"], f"{s}_leg": [f"{s}_foot"]})
    for f in rig.FINGERS:
        ALIGN_CHILD[f"{s}_{f}1"] = [f"{s}_{f}2"]
        ALIGN_CHILD[f"{s}_{f}2"] = [f"{s}_{f}3"]


def source_map(bvh, override=None):
    """{slot: bvh joint index}; override is {slot: joint name or ""}."""
    m = rig.auto_map(bvh.names, bvh.parents)
    for slot, name in (override or {}).items():
        if slot not in rig.SLOTS:
            continue
        if name == "":
            m.pop(slot, None)
        elif name in bvh.names:
            m[slot] = bvh.names.index(name)
    return m


def up_fix(bvh, smap, mode):
    """Rotation that makes the source Y-up."""
    if mode == "y":
        return np.array([0.0, 0, 0, 1])
    if mode == "z":
        return quat.axis_angle([1.0, 0, 0], -np.pi / 2)
    _, pos = bvh.fk(np.array([0, bvh.frames // 2]))
    rest = bvh.rest_positions()
    top = smap.get("head", smap.get("spine2", smap.get("spine")))
    if top is None:
        return np.array([0.0, 0, 0, 1])
    v = rest[top] - rest[smap["hips"]]
    if np.linalg.norm(v) < 1e-5:
        v = pos[0, top] - pos[0, smap["hips"]]
    axis = int(np.argmax(np.abs(v)))
    if axis == 1 and v[1] > 0:
        return np.array([0.0, 0, 0, 1])
    target = np.zeros(3)
    target[axis] = np.sign(v[axis])
    return quat.between(target, UP)


def facing(left_hip, right_hip):
    """Yaw angle of the forward direction given the two hip joint positions."""
    right = right_hip - left_hip
    fwd = np.cross(UP, right)
    return np.arctan2(fwd[..., 0], fwd[..., 2])


def check(smap, names, what):
    missing = [s for s in rig.REQUIRED if s not in smap]
    if missing:
        raise ValueError(f"Could not identify these {what} bones: {', '.join(missing)}. "
                         f"Set them by hand in the bone map. Joints found: {', '.join(names[:60])}")


def sample_frames(bvh, start, end, fps, speed):
    n = bvh.frames
    start = int(max(0, min(start or 0, n - 1)))
    end = n - 1 if end is None or end < 0 else int(max(start, min(end, n - 1)))
    duration = (end - start) * bvh.frame_time / max(speed, 0.01)
    count = max(2, int(round(duration * fps)) + 1)
    if count > 36000:
        raise ValueError("Clip is longer than 20 minutes at this frame rate; trim it first.")
    src = np.linspace(start, end, count)
    return src, max(duration, 1 / fps)


def retarget(bvh, skel, settings=None):
    o = dict(DEFAULTS)
    o.update(settings or {})
    fps = float(o["fps"])
    smap = source_map(bvh, o["map"])
    tmap = skel.map
    check(smap, bvh.names, "BVH")
    check(tmap, [skel.names[j] for j in skel.joints], "GLB")

    src, duration = sample_frames(bvh, o["start"], o["end"], fps, float(o["speed"]))
    lo = np.floor(src).astype(int)
    hi = np.minimum(lo + 1, bvh.frames - 1)
    t = src - lo
    qa, pa = bvh.fk(lo)
    qb, pb = bvh.fk(hi)
    gq = quat.slerp(qa, qb, t[:, None])
    gp = pa + (pb - pa) * t[:, None, None]
    F = len(src)

    C = up_fix(bvh, smap, o["up"])
    rest = quat.rot(C, bvh.rest_positions())
    gp = quat.rot(C, gp)
    # World delta from the source's zero pose, expressed in Y-up space.
    delta = quat.mul(quat.mul(C, gq), quat.inv(C))

    tgt_yaw = facing(skel.pos(tmap["l_upleg"]), skel.pos(tmap["r_upleg"]))
    rest_yaw = facing(rest[smap["l_upleg"]], rest[smap["r_upleg"]])
    base = quat.yaw(tgt_yaw - rest_yaw)          # line the two rest poses up
    delta = quat.mul(quat.mul(base, delta), quat.inv(base))
    gp = quat.rot(base, gp)
    rest = quat.rot(base, rest)

    # Spin the whole performance so that it starts facing the model's front.
    heading = np.zeros(1)
    if o["face_forward"]:
        a = facing(gp[:, smap["l_upleg"]], gp[:, smap["r_upleg"]])
        first = a[:max(1, int(fps // 3))]
        heading = tgt_yaw - np.arctan2(np.sin(first).mean(), np.cos(first).mean())
    turn = quat.yaw(float(np.squeeze(heading)) + np.radians(float(o["yaw"])))
    delta = quat.mul(turn, delta)
    gp = quat.rot(turn, gp)

    # Rest-pose alignment per mapped bone.
    align = {}
    for slot in rig.SLOTS:
        if slot not in smap or slot not in tmap:
            continue
        A = None
        for child in ALIGN_CHILD.get(slot, []):
            if child in smap and child in tmap:
                sd = rest[smap[child]] - rest[smap[slot]]
                td = skel.pos(tmap[child]) - skel.pos(tmap[slot])
                if np.linalg.norm(sd) > 1e-6 and np.linalg.norm(td) > 1e-6:
                    A = quat.between(td, sd)
                    break
        if A is None:
            # No direction of its own: follow the parent's correction for
            # finger tips and hands, identity for torso, clavicles and feet.
            A = np.array([0.0, 0, 0, 1])
            s = slot[:2]
            if slot.endswith("3") and slot[:-1] + "2" in align:
                A = align[slot[:-1] + "2"]
            elif slot.endswith("_hand") and s + "forearm" in align:
                A = align[s + "forearm"]
        align[slot] = A

    node_slot = {tmap[s]: s for s in align}
    jset = set(skel.joints)
    world = {}
    local = {}
    for i in skel.order:
        p = skel.parent[i]
        pw = world.get(p, skel.world_q[p] if p >= 0 else np.array([0.0, 0, 0, 1]))
        slot = node_slot.get(i)
        if slot:
            # base * R_src * base^-1 (already applied) * alignment * target rest
            w = quat.mul(delta[:, smap[slot]], quat.mul(align[slot], skel.world_q[i]))
            local[i] = quat.continuous(quat.norm(quat.mul(quat.inv(pw), w)))
            world[i] = w
        else:
            r = skel.local[i][1]
            world[i] = quat.mul(pw, r)
            if i in jset:
                local[i] = np.tile(r, (F, 1))

    # Hips translation.
    def leg_height(pos_of, m):
        h = [pos_of(m["hips"])[1] - pos_of(m[s + "_foot" if s + "_foot" in m else s + "_leg"])[1] for s in "lr"]
        return float(np.mean(h))

    src_h = leg_height(lambda k: rest[k], smap)
    tgt_h = leg_height(skel.pos, tmap)
    if src_h <= 1e-6:
        raise ValueError("The BVH rest pose has no leg height; try changing the Up axis setting.")
    k = tgt_h / src_h * float(o["scale"])
    hips = smap["hips"]
    feet = [smap[s] for s in ("l_foot", "r_foot", "l_toe", "r_toe") if s in smap]
    feet = feet or [smap["l_leg"], smap["r_leg"]]
    lows = gp[:, feet, 1].min(axis=1)
    floor_src = float(np.percentile(lows, 2))
    tfeet = [tmap[s] for s in ("l_foot", "r_foot", "l_toe", "r_toe") if s in tmap]
    tfeet = tfeet or [tmap["l_leg"], tmap["r_leg"]]
    floor_tgt = min(skel.pos(n)[1] for n in tfeet)
    hrest = skel.pos(tmap["hips"])

    P = np.zeros((F, 3))
    P[:, 1] = floor_tgt + (gp[:, hips, 1] - floor_src) * k + float(o["height"])
    xz = (gp[:, hips][:, [0, 2]] - gp[0, hips][[0, 2]]) * k
    if o["root"] == "in_place":
        # Remove the travel but keep the side-to-side sway.
        ramp = np.linspace(0, 1, F)[:, None]
        xz = xz - ramp * xz[-1]
        if F > 2:
            drift = xz.mean(axis=0)
            xz = xz - drift
    elif o["root"] == "locked":
        xz = np.zeros_like(xz)
    P[:, 0] = hrest[0] + xz[:, 0]
    P[:, 2] = hrest[2] + xz[:, 1]

    # Loop seam: ease the tail of the clip into the first frame.
    if o["loop"] and F > 4:
        n = int(round(float(o["blend"]) * fps))
        n = max(1, min(n, F - 2))
        w = np.clip((np.arange(F) - (F - 1 - n)) / n, 0, 1)
        w = w * w * (3 - 2 * w)
        for i, q in local.items():
            corr = quat.mul(q[0], quat.inv(q[-1]))
            step = quat.slerp(np.tile([0.0, 0, 0, 1], (F, 1)), np.tile(corr, (F, 1)), w)
            local[i] = quat.continuous(quat.norm(quat.mul(step, q)))
        err = P[0] - P[-1]
        if o["root"] == "root_motion":
            err[[0, 2]] = 0
        P = P + w[:, None] * err

    hn = tmap["hips"]
    pm = skel.world_m[skel.parent[hn]] if skel.parent[hn] >= 0 else np.eye(4)
    inv = np.linalg.inv(pm)
    T = P @ inv[:3, :3].T + inv[:3, 3]

    times = np.linspace(0, duration, F)
    return {
        "times": times, "rotations": local, "hips_node": hn, "hips": T,
        "mapping": {s: bvh.names[i] for s, i in smap.items()},
        "unmapped_source": [s for s in smap if s not in tmap],
    }


def find_loop(bvh, override=None, start=0, end=None, min_s=0.4, max_s=4.0):
    """Best (start, end) frame pair inside the given range for a seamless cycle."""
    smap = source_map(bvh, override)
    check(smap, bvh.names, "BVH")
    n = bvh.frames
    start = int(max(0, start or 0))
    end = n - 1 if end is None or end < 0 else int(min(end, n - 1))
    step = max(1, int(round(1 / 30 / bvh.frame_time)), (end - start) // 1800 + 1)
    idx = np.arange(start, end + 1, step)
    dt = step * bvh.frame_time
    lag_lo = max(2, int(min_s / dt))
    lag_hi = min(len(idx) - 1, int(max_s / dt))
    if lag_hi <= lag_lo:
        raise ValueError("Range is too short to search for a loop.")
    _, pos = bvh.fk(idx)
    C = up_fix(bvh, smap, "auto")
    pos = quat.rot(C, pos)
    joints = [smap[s] for s in rig.CORE + [a + "_" + b for a in "lr" for b in rig.LIMBS] if s in smap]
    rel = pos[:, joints] - pos[:, [smap["hips"]]]
    a = facing(pos[:, smap["l_upleg"]], pos[:, smap["r_upleg"]])
    rel = quat.rot(quat.yaw(-a)[:, None, :], rel)
    size = np.abs(rel[0]).max() or 1.0
    pose = (rel / size).reshape(len(idx), -1)
    vel = np.gradient(pose, axis=0)
    feat = np.concatenate([pose, vel * 4], axis=1)
    move = np.linalg.norm(vel, axis=1)
    best = None
    for lag in range(lag_lo, lag_hi + 1):
        d = np.linalg.norm(feat[lag:] - feat[:-lag], axis=1)
        # Penalise "loops" where nothing moves, which would match trivially.
        activity = np.convolve(move, np.ones(lag) / lag, mode="valid")[:len(d)]
        score = d / (activity + np.median(move) + 1e-6)
        i = int(np.argmin(score))
        if best is None or score[i] < best[0] * 0.95:
            best = (float(score[i]), i, lag)
    _, i, lag = best
    return int(idx[i]), int(idx[i + lag])


def suggest_start(bvh):
    """1 if frame 0 is a stray T-pose (common in converted CMU files), else 0."""
    if bvh.frames < 10:
        return 0
    _, p = bvh.fk(np.arange(10))
    p = p - p[:, :1]
    d = np.linalg.norm(np.diff(p, axis=0), axis=2).mean(axis=1)
    return 1 if d[0] > 6 * (np.median(d[1:]) + 1e-9) else 0
