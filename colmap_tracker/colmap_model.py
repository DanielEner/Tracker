"""Read COLMAP sparse models (TXT format) and convert camera poses.

Only what the scene exporters need: camera intrinsics, per-image poses and
the 3D points. No numpy, so the frozen app stays small.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

Vec3 = tuple[float, float, float]
Mat3 = tuple[Vec3, Vec3, Vec3]  # row-major


@dataclass
class Camera:
    camera_id: int
    model: str
    width: int
    height: int
    params: list[float]

    @property
    def fx(self) -> float:
        return self.params[0]

    @property
    def fy(self) -> float:
        if self.model in _MODELS_WITH_FY:
            return self.params[1]
        return self.params[0]

    @property
    def cx(self) -> float:
        return self.params[2 if self.model in _MODELS_WITH_FY else 1]

    @property
    def cy(self) -> float:
        return self.params[3 if self.model in _MODELS_WITH_FY else 2]


_MODELS_WITH_FY = {
    "PINHOLE",
    "OPENCV",
    "OPENCV_FISHEYE",
    "FULL_OPENCV",
    "FOV",
    "THIN_PRISM_FISHEYE",
    "RAD_TAN_THIN_PRISM_FISHEYE",
}


@dataclass
class Image:
    image_id: int
    qvec: tuple[float, float, float, float]  # w, x, y, z (world -> camera)
    tvec: Vec3
    camera_id: int
    name: str

    @property
    def frame(self) -> int:
        """Frame number taken from the last group of digits in the name."""
        stem = os.path.splitext(os.path.basename(self.name))[0]
        digits = re.findall(r"\d+", stem)
        return int(digits[-1]) if digits else self.image_id

    def world_to_cam(self) -> Mat3:
        return quat_to_mat(self.qvec)

    def center(self) -> Vec3:
        """Camera centre in world coordinates: C = -R^T t."""
        r = self.world_to_cam()
        t = self.tvec
        return tuple(-(r[0][i] * t[0] + r[1][i] * t[1] + r[2][i] * t[2]) for i in range(3))

    def cam_to_world_cg(self) -> Mat3:
        """Camera orientation in world space, using the CG convention
        (camera looks down -Z, +Y is up), as Maya and Blender expect."""
        rt = transpose(self.world_to_cam())
        flip = ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0))
        return matmul(rt, flip)


@dataclass
class Model:
    cameras: dict[int, Camera]
    images: list[Image]  # sorted by frame
    points: list[tuple[Vec3, tuple[int, int, int]]] = field(default_factory=list)


def _data_lines(path: str):
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            yield line.rstrip("\r\n")


def read_cameras(path: str) -> dict[int, Camera]:
    cams: dict[int, Camera] = {}
    for line in _data_lines(path):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        p = s.split()
        cams[int(p[0])] = Camera(int(p[0]), p[1], int(p[2]), int(p[3]), [float(v) for v in p[4:]])
    return cams


def read_images(path: str) -> list[Image]:
    images: list[Image] = []
    lines = list(_data_lines(path))
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("#"):
            i += 1
            continue
        p = s.split(maxsplit=9)
        images.append(
            Image(
                image_id=int(p[0]),
                qvec=(float(p[1]), float(p[2]), float(p[3]), float(p[4])),
                tvec=(float(p[5]), float(p[6]), float(p[7])),
                camera_id=int(p[8]),
                name=p[9].strip(),
            )
        )
        i += 2  # the next line lists the 2D points (it may be empty)
    images.sort(key=lambda im: (im.frame, im.name))
    return images


def read_points(path: str) -> list[tuple[Vec3, tuple[int, int, int]]]:
    pts = []
    if not os.path.isfile(path):
        return pts
    for line in _data_lines(path):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        p = s.split()
        pts.append(((float(p[1]), float(p[2]), float(p[3])), (int(p[4]), int(p[5]), int(p[6]))))
    return pts


def read_model(model_dir: str) -> Model:
    return Model(
        cameras=read_cameras(os.path.join(model_dir, "cameras.txt")),
        images=read_images(os.path.join(model_dir, "images.txt")),
        points=read_points(os.path.join(model_dir, "points3D.txt")),
    )


def count_images(model_dir: str) -> int:
    path = os.path.join(model_dir, "images.txt")
    if not os.path.isfile(path):
        return 0
    return len(read_images(path))


# ---------------------------------------------------------------- maths


def quat_to_mat(q) -> Mat3:
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / n, x / n, y / n, z / n
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)),
        (2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)),
        (2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)),
    )


def transpose(m: Mat3) -> Mat3:
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))


def matmul(a: Mat3, b: Mat3) -> Mat3:
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def matvec(m: Mat3, v: Vec3) -> Vec3:
    return tuple(m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] for i in range(3))


def _norm(v: Vec3) -> Vec3:
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v) if n > 1e-12 else (0.0, 0.0, 0.0)


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


@dataclass
class GroundPlane:
    center: Vec3  # COLMAP world coordinates
    normal: Vec3  # unit, pointing up (towards the cameras)
    size: float  # side length that covers the ground points and the camera path
    inliers: int


def camera_up(images: list[Image]) -> Vec3:
    """Rough up direction: the average of the cameras' "up" vectors."""
    up = (0.0, 0.0, 0.0)
    for im in images:
        up = tuple(u + c for u, c in zip(up, matvec(transpose(im.world_to_cam()), (0.0, -1.0, 0.0))))
    up = _norm(up)
    return up if up != (0.0, 0.0, 0.0) else (0.0, -1.0, 0.0)


def find_ground_plane(model: Model, max_tilt_deg: float = 40.0, seed: int = 1) -> GroundPlane | None:
    """The ground: the largest roughly horizontal plane of points below the cameras.

    RANSAC on a sample of the sparse points, then least-squares refits."""
    import random

    pts = [p for p, _ in model.points]
    images = model.images
    if len(pts) < 50 or not images:
        return None
    rng = random.Random(seed)
    centers = [im.center() for im in images]
    cam_mid = tuple(sum(c[i] for c in centers) / len(centers) for i in range(3))
    up0 = camera_up(images)
    dists = sorted(math.dist(p, cam_mid) for p in pts)
    scale = dists[len(dists) // 2] or 1.0
    thresh = 0.006 * scale
    cos_tilt = math.cos(math.radians(max_tilt_deg))
    sample = pts if len(pts) <= 3000 else rng.sample(pts, 3000)

    best = None
    for _ in range(1500):
        a, b, c = rng.sample(sample, 3)
        n = _norm(_cross(tuple(b[i] - a[i] for i in range(3)), tuple(c[i] - a[i] for i in range(3))))
        if n == (0.0, 0.0, 0.0):
            continue
        if _dot(n, up0) < 0:
            n = tuple(-v for v in n)
        if _dot(n, up0) < cos_tilt:
            continue
        d = -_dot(n, a)
        if _dot(n, cam_mid) + d <= 0:  # the cameras must be above the plane
            continue
        nx, ny, nz = n
        count = below = 0
        for x, y, z in sample:
            dist = nx * x + ny * y + nz * z + d
            if abs(dist) < thresh:
                count += 1
            elif dist < -3 * thresh:
                below += 1
        # The ground is the lowest surface: points under it are noise at most.
        score = count - 3 * below
        if best is None or score > best[0]:
            best = (score, n, d, count)
    if best is None or best[0] <= 0 or best[3] < max(20, 0.05 * len(sample)):
        return None

    _, n, d, _ = best
    inl = [p for p in pts if abs(_dot(n, p) + d) < thresh]
    for _ in range(3):  # refit: plane through the centroid, normal = least-variance direction
        cen = tuple(sum(p[i] for p in inl) / len(inl) for i in range(3))
        cov = [[sum((p[i] - cen[i]) * (p[j] - cen[j]) for p in inl) for j in range(3)] for i in range(3)]
        _, vecs = _sym_eig3(cov)
        n2 = _norm(vecs[0])
        n = n2 if _dot(n2, up0) >= 0 else tuple(-v for v in n2)
        d = -_dot(n, cen)
        inl = [p for p in pts if abs(_dot(n, p) + d) < thresh] or inl
    cen = tuple(sum(p[i] for p in inl) / len(inl) for i in range(3))
    span = max([math.dist(p, cen) for p in inl] + [math.dist(c, cen) for c in centers])
    return GroundPlane(center=cen, normal=n, size=2.5 * span, inliers=len(inl))


def upright_basis(images: list[Image], up_axis: str, ground_up: Vec3 | None = None) -> Mat3:
    """Rotation that makes the reconstruction stand upright.

    COLMAP picks an arbitrary world frame. Most hand-held or tripod shots
    keep the camera roughly level, so the average camera "up" is a good
    estimate of the true up direction, and the average viewing direction
    gives a sensible heading.

    up_axis "Y": Maya (Y up, average view towards -Z).
    up_axis "Z": Blender (Z up, average view towards +Y).
    """
    up = (0.0, 0.0, 0.0)
    fwd = (0.0, 0.0, 0.0)
    scatter = [[0.0] * 3 for _ in range(3)]
    for im in images:
        rt = transpose(im.world_to_cam())  # COLMAP camera -> world
        up = tuple(u + c for u, c in zip(up, matvec(rt, (0.0, -1.0, 0.0))))
        fwd = tuple(f + c for f, c in zip(fwd, matvec(rt, (0.0, 0.0, 1.0))))
        r = matvec(rt, (1.0, 0.0, 0.0))
        for i in range(3):
            for j in range(3):
                scatter[i][j] += r[i] * r[j]
    up = _norm(up)
    if up == (0.0, 0.0, 0.0):
        up = (0.0, -1.0, 0.0)
    # A level camera's "right" vector is horizontal, also when it tilts up
    # or down. When the camera pans enough, the right vectors span the
    # horizontal plane and its normal is the true up, free of camera tilt.
    vals, vecs = _sym_eig3(scatter)
    if ground_up is not None:  # a detected ground plane is the best reference
        up = _norm(ground_up)
    elif vals[2] > 0 and vals[1] / vals[2] > 0.005:
        normal = _norm(vecs[0])
        up = normal if _dot(normal, up) >= 0 else tuple(-c for c in normal)
    fwd = _norm(tuple(f - _dot(fwd, up) * u for f, u in zip(fwd, up)))
    if fwd == (0.0, 0.0, 0.0):  # camera looked straight up or down the whole time
        helper = (1.0, 0.0, 0.0) if abs(up[0]) < 0.9 else (0.0, 0.0, 1.0)
        fwd = _norm(_cross(up, helper))
    right = _norm(_cross(fwd, up))
    if up_axis.upper() == "Y":
        return (right, up, tuple(-c for c in fwd))
    return (right, fwd, up)


def scene_transform(images: list[Image], up_axis: str, upright: bool = True,
                    ground: GroundPlane | None = None) -> tuple[Mat3, Vec3]:
    """Rotation R and offset t for the whole scene: p_scene = R p + t.

    With a ground plane the scene is turned so the ground is level and moved
    so the ground lies at height 0 with its centre at the origin."""
    if upright:
        rot = upright_basis(images, up_axis, ground.normal if ground else None)
    elif up_axis.upper() == "Y":  # COLMAP's frame has Y down and Z forward: flip it to Y up
        rot = ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0))
    else:
        rot = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    if ground is None:
        return rot, (0.0, 0.0, 0.0)
    c = matvec(rot, ground.center)
    return rot, tuple(-v for v in c)


def ground_corners(ground: GroundPlane, along: Vec3 | None = None) -> list[Vec3]:
    """Four corners of the ground square, in COLMAP coordinates, counter-clockwise seen from above.

    along: a direction for the square's edges (e.g. the scene's X axis), so it lines up with the grid."""
    n = ground.normal
    u = (0.0, 0.0, 0.0)
    if along is not None:
        u = _norm(tuple(a - _dot(along, n) * c for a, c in zip(along, n)))
    if u == (0.0, 0.0, 0.0):
        helper = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 0.0, 1.0)
        u = _norm(_cross(helper, n))
    v = _cross(n, u)
    h = ground.size / 2
    return [tuple(ground.center[i] + h * (su * u[i] + sv * v[i]) for i in range(3))
            for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def _sym_eig3(a) -> tuple[list[float], list[Vec3]]:
    """Eigenvalues (ascending) and eigenvectors of a symmetric 3x3 (Jacobi)."""
    a = [list(r) for r in a]
    v = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(50):
        p, q = max(((0, 1), (0, 2), (1, 2)), key=lambda ij: abs(a[ij[0]][ij[1]]))
        if abs(a[p][q]) < 1e-15:
            break
        theta = 0.5 * math.atan2(2 * a[p][q], a[q][q] - a[p][p])
        c, s = math.cos(theta), math.sin(theta)
        for k in range(3):  # A = J^T A J
            akp, akq = a[k][p], a[k][q]
            a[k][p], a[k][q] = c * akp - s * akq, s * akp + c * akq
        for k in range(3):
            apk, aqk = a[p][k], a[q][k]
            a[p][k], a[q][k] = c * apk - s * aqk, s * apk + c * aqk
        for k in range(3):
            vkp, vkq = v[k][p], v[k][q]
            v[k][p], v[k][q] = c * vkp - s * vkq, s * vkp + c * vkq
    order = sorted(range(3), key=lambda i: a[i][i])
    return [a[i][i] for i in order], [tuple(v[k][i] for k in range(3)) for i in order]


def mat_to_euler_xyz(m: Mat3) -> Vec3:
    """Decompose R = Rz * Ry * Rx (Maya rotate order "xyz"), in degrees."""
    sy = -m[2][0]
    sy = max(-1.0, min(1.0, sy))
    y = math.asin(sy)
    if abs(sy) < 0.999999:
        x = math.atan2(m[2][1], m[2][2])
        z = math.atan2(m[1][0], m[0][0])
    else:  # gimbal lock
        x = math.atan2(-m[1][2], m[1][1])
        z = 0.0
    return (math.degrees(x), math.degrees(y), math.degrees(z))


def continuous_eulers(mats: list[Mat3]) -> list[Vec3]:
    """Euler angles without 360 degree jumps between neighbouring keys."""
    out: list[Vec3] = []
    for m in mats:
        a = mat_to_euler_xyz(m)
        b = (a[0] + 180.0, 180.0 - a[1], a[2] + 180.0)  # same rotation
        if out:
            prev = out[-1]
            best = None
            for cand in (a, b):
                c = tuple(v + 360.0 * round((p - v) / 360.0) for v, p in zip(cand, prev))
                d = sum(abs(v - p) for v, p in zip(c, prev))
                if best is None or d < best[0]:
                    best = (d, c)
            out.append(best[1])
        else:
            out.append(a)
    return out
