"""Read the textured mesh that COLMAP's mesh_texturer writes, and save it as OBJ."""

from __future__ import annotations

import os
import struct

_FMT = {"float": "f", "float32": "f", "double": "d", "float64": "d", "uchar": "B", "uint8": "B",
        "char": "b", "int8": "b", "short": "h", "ushort": "H", "int": "i", "int32": "i",
        "uint": "I", "uint32": "I"}


def read_textured_ply(path: str):
    """Binary little-endian PLY: vertex x y z (+ more), face vertex_indices and texcoord.

    Returns (vertices, faces, uvs) where uvs[i] holds one (u, v) per corner of face i
    (empty when the file has no texture coordinates)."""
    with open(path, "rb") as fh:
        header = []
        while True:
            line = fh.readline()
            if not line:
                raise ValueError("Not a PLY file")
            line = line.decode("ascii", "replace").strip()
            header.append(line)
            if line == "end_header":
                break
        if "format binary_little_endian 1.0" not in header:
            raise ValueError("Only binary little-endian PLY is supported")
        elements = []  # (name, count, [props])
        for h in header:
            p = h.split()
            if p[:1] == ["element"]:
                elements.append((p[1], int(p[2]), []))
            elif p[:1] == ["property"] and elements:
                elements[-1][2].append(p[1:])
        data = fh.read()

    off = 0
    verts, faces, uvs = [], [], []
    for name, count, props in elements:
        if all(pr[0] != "list" for pr in props):
            fmt = "<" + "".join(_FMT[pr[0]] for pr in props)
            size = struct.calcsize(fmt)
            names = [pr[-1] for pr in props]
            ix, iy, iz = names.index("x"), names.index("y"), names.index("z")
            for i in range(count):
                row = struct.unpack_from(fmt, data, off + i * size)
                if name == "vertex":
                    verts.append((row[ix], row[iy], row[iz]))
            off += count * size
            continue
        for _ in range(count):
            face, tex = None, []
            for pr in props:
                if pr[0] == "list":
                    cfmt, vfmt, pname = _FMT[pr[1]], _FMT[pr[2]], pr[3]
                    (n,) = struct.unpack_from("<" + cfmt, data, off)
                    off += struct.calcsize(cfmt)
                    vals = struct.unpack_from(f"<{n}{vfmt}", data, off)
                    off += n * struct.calcsize(vfmt)
                    if pname in ("vertex_indices", "vertex_index"):
                        face = vals
                    elif pname == "texcoord":
                        tex = [(vals[2 * k], vals[2 * k + 1]) for k in range(n // 2)]
                else:
                    off += struct.calcsize(_FMT[pr[0]])
            if name == "face" and face is not None:
                faces.append(tuple(face))
                uvs.append(tex)
    return verts, faces, uvs


def write_obj(path: str, verts, faces, uvs, texture_path: str | None, transform=None, offset=(0.0, 0.0, 0.0)):
    """OBJ + MTL. Vertices become transform @ v + offset (transform: 3x3 row-major)."""
    base = os.path.splitext(path)[0]
    mtl_name = os.path.basename(base) + ".mtl"
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# Ultimate Tracker Overlord reference mesh\n")
        fh.write(f"mtllib {mtl_name}\n")
        for v in verts:
            if transform:
                v = tuple(transform[i][0] * v[0] + transform[i][1] * v[1] + transform[i][2] * v[2] + offset[i]
                          for i in range(3))
            fh.write(f"v {v[0]:.6g} {v[1]:.6g} {v[2]:.6g}\n")
        has_uv = any(uvs)
        if has_uv:
            for tex in uvs:
                for u, w in tex:
                    fh.write(f"vt {u:.6g} {w:.6g}\n")
        fh.write("o Ultimate_Mesh\n")
        fh.write("usemtl Ultimate_MeshTexture\n")
        t = 1
        for face, tex in zip(faces, uvs):
            if has_uv and len(tex) == len(face):
                fh.write("f " + " ".join(f"{i + 1}/{t + k}" for k, i in enumerate(face)) + "\n")
                t += len(tex)
            else:
                fh.write("f " + " ".join(str(i + 1) for i in face) + "\n")
                t += len(tex)
    with open(base + ".mtl", "w", encoding="utf-8", newline="\n") as fh:
        fh.write("newmtl Ultimate_MeshTexture\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nillum 1\n")
        if texture_path:
            rel = os.path.relpath(texture_path, os.path.dirname(path)).replace("\\", "/")
            fh.write(f"map_Kd {rel}\n")
