"""Work out which joint is which, for both Mixamo GLBs and assorted BVH flavours."""
import re

FINGERS = ["thumb", "index", "middle", "ring", "pinky"]
CORE = ["hips", "spine", "spine1", "spine2", "neck", "head"]
LIMBS = ["shoulder", "arm", "forearm", "hand", "upleg", "leg", "foot", "toe"]
SLOTS = CORE + [s + "_" + p for s in "lr" for p in LIMBS] + \
    [f"{s}_{f}{n}" for s in "lr" for f in FINGERS for n in (1, 2, 3)]
REQUIRED = ["hips", "l_upleg", "l_leg", "r_upleg", "r_leg", "l_arm", "l_forearm", "r_arm", "r_forearm"]


def clean(name):
    name = name.split("|")[-1].split(":")[-1]
    name = re.sub(r"(?i)^(mixamorig\d*|bip0*\d+|def)[\s_\-.]*", "", name)
    return name


def split_side(name):
    n = clean(name)
    m = re.match(r"(?i)^(left|right)[\s_\-.]*(.+)$", n) or re.match(r"(?i)^(.+?)[\s_\-.]*(left|right)$", n)
    if m:
        a, b = m.group(1), m.group(2)
        side, rest = (a, b) if a.lower() in ("left", "right") else (b, a)
        return side[0].lower(), re.sub(r"[^a-z0-9]", "", rest.lower())
    for pat, sg, rg in ((r"^([lLrR])[_\-. ](.+)$", 1, 2), (r"^(.+)[_\-. ]([lLrR])$", 2, 1),
                        (r"^([lr])([A-Z].+)$", 1, 2),
                        # CMU originals: lfemur, rhumerus ...
                        (r"^([lr])(femur|tibia|foot|toes|clavicle|humerus|radius|wrist|hand|fingers|thumb|hipjoint)$", 1, 2),
                        (r"^([LR])(Thumb.*)$", 1, 2)):
        m = re.match(pat, n)
        if m:
            return m.group(sg).lower(), re.sub(r"[^a-z0-9]", "", m.group(rg).lower())
    return None, re.sub(r"[^a-z0-9]", "", n.lower())


def auto_map(names, parents):
    """Return {slot: joint index}."""
    info = [split_side(n) for n in names]
    is_end = [n.endswith("_End") for n in names]
    out = {}

    def find(side, *keys):
        for k in keys:
            for i, (s, r) in enumerate(info):
                if s == side and r == k and not is_end[i]:
                    return i
        return None

    def put(slot, i):
        if i is not None and i not in out.values():
            out[slot] = i

    put("hips", find(None, "hips", "hip", "pelvis", "root"))
    for s in "lr":
        collar = find(s, "collar", "clavicle")
        if collar is not None:
            put(s + "_shoulder", collar)
            put(s + "_arm", find(s, "upperarm", "shldr", "shoulder", "arm", "uparm", "humerus"))
        else:
            arm = find(s, "arm", "upperarm", "uparm", "humerus", "shldr")
            shoulder = find(s, "shoulder")
            if arm is None:
                arm, shoulder = shoulder, None
            put(s + "_shoulder", shoulder)
            put(s + "_arm", arm)
        put(s + "_forearm", find(s, "forearm", "lowerarm", "elbow", "radius", "lowarm"))
        put(s + "_hand", find(s, "hand", "wrist"))
        put(s + "_upleg", find(s, "upleg", "upperleg", "thigh", "thight", "femur", "hip"))
        put(s + "_leg", find(s, "leg", "lowerleg", "lowleg", "shin", "calf", "knee", "tibia"))
        put(s + "_foot", find(s, "foot", "ankle"))
        put(s + "_toe", find(s, "toebase", "toe", "toes", "ball"))
        for f in FINGERS:
            alt = {"pinky": ["pinky", "little"], "middle": ["middle", "mid"]}.get(f, [f])
            for n in (1, 2, 3):
                keys = []
                for a in alt:
                    keys += [f"hand{a}{n}", f"{a}{n}", f"{a}0{n}", f"hand{a}0{n}"]
                put(f"{s}_{f}{n}", find(s, *keys))

    # Spine and neck come from the hierarchy, because naming varies wildly.
    hips = out.get("hips")

    def chain(i):
        c = []
        while i is not None and i >= 0:
            c.append(i)
            i = parents[i]
        return c[::-1]

    head = find(None, "head")
    anchor = None
    for k in ("l_shoulder", "l_arm"):
        if k in out:
            anchor = out[k]
            break
    if anchor is None:
        anchor = head
    if hips is not None and anchor is not None:
        a = chain(anchor)
        if head is not None:
            h = chain(head)
            common = [x for x, y in zip(a, h) if x == y]
        else:
            common = a[:-1]
        if hips in common:
            spine = common[common.index(hips) + 1:]
            n = len(spine)
            if n >= 3:
                pick = [spine[0], spine[round((n - 1) / 2)], spine[-1]]
                for slot, i in zip(("spine", "spine1", "spine2"), pick):
                    put(slot, i)
            elif n == 2:
                put("spine", spine[0])
                put("spine2", spine[1])
            elif n == 1:
                put("spine", spine[0])
        if head is not None:
            h = chain(head)
            neck = h[len(common):-1]
            if neck:
                put("neck", neck[0])
            put("head", head)
    return out
