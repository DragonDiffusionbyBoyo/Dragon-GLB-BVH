"""Vectorised quaternion maths, xyzw order (same as glTF)."""
import numpy as np


def mul(a, b):
    ax, ay, az, aw = np.moveaxis(a, -1, 0)
    bx, by, bz, bw = np.moveaxis(b, -1, 0)
    return np.stack([aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw,
                     aw * bw - ax * bx - ay * by - az * bz], -1)


def inv(q):
    return q * np.array([-1.0, -1.0, -1.0, 1.0])


def norm(q):
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def rot(q, v):
    qv, w = q[..., :3], q[..., 3:4]
    t = 2.0 * np.cross(qv, v)
    return v + w * t + np.cross(qv, t)


def axis_angle(axis, angle):
    angle = np.asarray(angle, float)[..., None]
    axis = np.asarray(axis, float)
    return np.concatenate([axis * np.sin(angle / 2), np.cos(angle / 2)], -1)


def yaw(angle):
    return axis_angle([0.0, 1.0, 0.0], angle)


def between(a, b):
    """Shortest rotation taking direction a to direction b."""
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    d = float(np.dot(a, b))
    if d < -0.999999:
        axis = np.cross([1.0, 0, 0], a)
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross([0, 1.0, 0], a)
        return axis_angle(axis / np.linalg.norm(axis), np.pi)
    return norm(np.array([*np.cross(a, b), 1.0 + d]))


def slerp(a, b, t):
    """a, b: (...,4); t broadcastable to (...)."""
    d = np.sum(a * b, -1, keepdims=True)
    b = np.where(d < 0, -b, b)
    d = np.clip(np.abs(d), 0, 1)
    t = np.asarray(t, float)[..., None]
    th = np.arccos(d)
    s = np.sin(th)
    close = s < 1e-5
    s = np.where(close, 1.0, s)
    w0 = np.where(close, 1 - t, np.sin((1 - t) * th) / s)
    w1 = np.where(close, t, np.sin(t * th) / s)
    return norm(a * w0 + b * w1)


def continuous(q):
    """Flip signs so neighbouring frames (axis 0) take the short way round."""
    d = np.sum(q[1:] * q[:-1], -1)
    sign = np.cumprod(np.where(d < 0, -1.0, 1.0), axis=0)
    q = q.copy()
    q[1:] *= sign[..., None]
    return q
