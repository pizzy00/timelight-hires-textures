"""Read-only Ogre3D binary .mesh UV-stretch auditor for Kenshi buildings (100% CPU)."""
from __future__ import annotations

import argparse
import glob
import os
import struct

import numpy as np

M_HEADER = 0x1000
M_MESH = 0x3000
M_SUBMESH = 0x4000
M_GEOMETRY = 0x5000
M_GEOMETRY_VERTEX_DECLARATION = 0x5100
M_GEOMETRY_VERTEX_ELEMENT = 0x5110
M_GEOMETRY_VERTEX_BUFFER = 0x5200
M_GEOMETRY_VERTEX_BUFFER_DATA = 0x5210

VES_POSITION = 1
VES_TEXTURE_COORDINATES = 7


def read_str(buf: bytes, pos: int) -> tuple[str, int]:
    end = buf.index(b"\n", pos)
    return buf[pos:end].decode("utf-8", errors="ignore"), end + 1


def parse_geometry(buf: bytes, geom_chunk_start: int):
    gcid, gclen = struct.unpack_from("<HI", buf, geom_chunk_start)
    if gcid != M_GEOMETRY:
        return None
    end = min(len(buf), geom_chunk_start + gclen)
    vcount = struct.unpack_from("<I", buf, geom_chunk_start + 6)[0]
    pos = geom_chunk_start + 10
    elems = []
    buffers = {}
    while pos + 6 <= end:
        cid, clen = struct.unpack_from("<HI", buf, pos)
        if clen < 6:
            break
        cend = min(len(buf), pos + clen)
        p = pos + 6
        if cid == M_GEOMETRY_VERTEX_DECLARATION:
            ep = p
            while ep + 6 <= cend:
                ecid, eclen = struct.unpack_from("<HI", buf, ep)
                if eclen < 6:
                    break
                if ecid == M_GEOMETRY_VERTEX_ELEMENT:
                    src, vtype, sem, off, idx = struct.unpack_from("<HHHHH", buf, ep + 6)
                    elems.append((src, vtype, sem, off, idx))
                ep += eclen
        elif cid == M_GEOMETRY_VERTEX_BUFFER:
            bind_idx, v_size = struct.unpack_from("<HH", buf, p)
            dp = p + 4
            if dp + 6 <= cend:
                dcid, dclen = struct.unpack_from("<HI", buf, dp)
                if dcid == M_GEOMETRY_VERTEX_BUFFER_DATA:
                    data_off = dp + 6
                    buffers[bind_idx] = (v_size, data_off, min(len(buf), data_off + vcount * v_size))
        pos = cend

    pos_el = next((e for e in elems if e[2] == VES_POSITION), None)
    uv_el = next((e for e in elems if e[2] == VES_TEXTURE_COORDINATES and e[4] == 0), None)
    if not pos_el or not uv_el or pos_el[0] not in buffers or uv_el[0] not in buffers:
        return None

    psize, poff, pend = buffers[pos_el[0]]
    usize, uoff, uend = buffers[uv_el[0]]
    if pend - poff < vcount * psize or uend - uoff < vcount * usize:
        return None

    pbytes = np.frombuffer(buf, dtype=np.uint8, count=vcount * psize, offset=poff).reshape(vcount, psize)
    verts = np.frombuffer(pbytes[:, pos_el[3]:pos_el[3] + 12].copy(), dtype="<f4").reshape(vcount, 3)

    ubytes = np.frombuffer(buf, dtype=np.uint8, count=vcount * usize, offset=uoff).reshape(vcount, usize)
    uvs = np.frombuffer(ubytes[:, uv_el[3]:uv_el[3] + 8].copy(), dtype="<f4").reshape(vcount, 2)
    return verts, uvs


def audit_mesh(path: str):
    with open(path, "rb") as f:
        buf = f.read()
    if len(buf) < 16 or struct.unpack_from("<H", buf, 0)[0] != M_HEADER:
        return None
    _, pos = read_str(buf, 2)

    shared_geom = None
    submeshes = []

    while pos + 6 <= len(buf):
        cid, clen = struct.unpack_from("<HI", buf, pos)
        if clen < 6:
            break
        cend = min(len(buf), pos + clen)
        if cid == M_MESH:
            p = pos + 6 + 1  # skip skeletallyAnimated bool
            while p + 6 <= len(buf):
                scid, sclen = struct.unpack_from("<HI", buf, p)
                if sclen < 6 or scid not in (0x4000, 0x5000, 0x6000, 0x7000, 0x8000, 0x9000, 0xA000, 0xB000, 0xC000, 0xD000, 0xE000):
                    break
                scend = min(len(buf), p + sclen)
                if scid == M_GEOMETRY:
                    shared_geom = parse_geometry(buf, p)
                    p = scend
                elif scid == M_SUBMESH:
                    sp = p + 6
                    mat_name, sp = read_str(buf, sp)
                    use_shared = buf[sp] != 0
                    sp += 1
                    idx_count = struct.unpack_from("<I", buf, sp)[0]
                    sp += 4
                    idx_32 = buf[sp] != 0
                    sp += 1
                    idx_bytes = idx_count * (4 if idx_32 else 2)
                    if sp + idx_bytes <= len(buf) and idx_count >= 3:
                        indices = np.frombuffer(buf, dtype="<u4" if idx_32 else "<u2", count=idx_count, offset=sp).reshape(-1, 3)
                    else:
                        indices = None
                    sp += idx_bytes
                    geom = None
                    next_p = scend
                    if not use_shared and sp + 6 <= len(buf):
                        gcid, gclen = struct.unpack_from("<HI", buf, sp)
                        if gcid == M_GEOMETRY and gclen >= 6:
                            geom = parse_geometry(buf, sp)
                            next_p = max(scend, min(len(buf), sp + gclen))
                    submeshes.append((mat_name, use_shared, indices, geom))
                    p = next_p
                else:
                    p = scend
        pos = cend

    bad_tris = 0
    total_tris = 0
    bad_mats = set()
    max_ratio = 1.0

    for mat_name, use_shared, indices, geom in submeshes:
        g = shared_geom if use_shared else geom
        if g is None or indices is None or len(indices) == 0:
            continue
        verts, uvs = g
        if indices.max() >= len(verts):
            continue
        v0, v1, v2 = verts[indices[:, 0]], verts[indices[:, 1]], verts[indices[:, 2]]
        t0, t1, t2 = uvs[indices[:, 0]], uvs[indices[:, 1]], uvs[indices[:, 2]]
        e1 = v1 - v0
        e2 = v2 - v0
        area3d = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)
        du1 = t1 - t0
        du2 = t2 - t0

        # Compute 2x2 Jacobian singular value ratio (true anisotropic stretch) for non-tiny triangles
        mask = area3d > 0.25  # Ignore tiny decorative bevels < 0.25 sq units
        total_tris += int(mask.sum())
        if not mask.any():
            continue
        e1m, e2m = e1[mask], e2[mask]
        u1m, u2m = du1[mask], du2[mask]

        # Orthonormal 2D basis in triangle plane
        n1 = np.linalg.norm(e1m, axis=1)
        ok = n1 > 1e-4
        if not ok.any():
            continue
        x_hat = e1m[ok] / n1[ok, None]
        x2 = np.sum(e2m[ok] * x_hat, axis=1)
        y_vec = e2m[ok] - x2[:, None] * x_hat
        y2 = np.linalg.norm(y_vec, axis=1)
        ok2 = y2 > 1e-4
        if not ok2.any():
            continue
        l1 = n1[ok][ok2]
        x2_v = x2[ok2]
        y2_v = y2[ok2]
        u1_v = u1m[ok][ok2]
        u2_v = u2m[ok][ok2]

        # J = [dU/dx, dU/dy]
        j00 = u1_v[:, 0] / l1
        j10 = u1_v[:, 1] / l1
        j01 = (u2_v[:, 0] - j00 * x2_v) / y2_v
        j11 = (u2_v[:, 1] - j10 * x2_v) / y2_v

        # Singular values of 2x2 matrix J
        frob2 = j00 * j00 + j10 * j10 + j01 * j01 + j11 * j11
        det = np.abs(j00 * j11 - j01 * j10)
        disc = np.sqrt(np.maximum(0.0, frob2 * frob2 - 4.0 * det * det))
        smax = np.sqrt(0.5 * (frob2 + disc))
        smin = np.sqrt(np.maximum(0.0, 0.5 * (frob2 - disc)))

        # Extreme stretch: smax / max(smin, 1e-6) > 8.0 AND smax > 1e-4
        ratio = np.where(smin > 1e-6, smax / smin, np.where(smax > 1e-4, 999.0, 1.0))
        stretched = (ratio > 8.0) & (smax > 1e-4)
        nb = int(stretched.sum())
        if nb > 0:
            bad_tris += nb
            bad_mats.add(mat_name)
            max_ratio = max(max_ratio, float(np.minimum(ratio[stretched], 999.0).max()))

    return total_tris, bad_tris, max_ratio, sorted(bad_mats)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit Ogre3D .mesh files for extreme UV stretching.")
    parser.add_argument(
        "--kenshi-data",
        default=os.environ.get("KENSHI_DATA_DIR", ""),
        help="Path to Kenshi's data directory (or set KENSHI_DATA_DIR).",
    )
    parser.add_argument("--top", type=int, default=25, help="Number of top stretched meshes to print.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.kenshi_data or not os.path.isdir(args.kenshi_data):
        raise SystemExit("Provide --kenshi-data <path/to/Kenshi/data> or set KENSHI_DATA_DIR.")

    roots = [
        os.path.join(args.kenshi_data, "buildings"),
        os.path.join(args.kenshi_data, "newland", "Assets", "Buildings"),
    ]
    meshes = []
    for rt in roots:
        if os.path.isdir(rt):
            meshes.extend(glob.glob(os.path.join(rt, "**", "*.mesh"), recursive=True))
    print(f"Scanning {len(meshes)} building .mesh files for stretched UVs...")
    hits = []
    parsed_ok = 0
    for m in meshes:
        if "collision" in m.lower() or "_col" in m.lower():
            continue
        try:
            res = audit_mesh(m)
        except Exception:
            continue
        if res is None:
            continue
        parsed_ok += 1
        tot, bad, mr, mats = res
        if bad >= 6:
            rel = os.path.relpath(m, args.kenshi_data).replace("\\", "/")
            hits.append((bad, tot, mr, rel, mats))

    hits.sort(key=lambda x: (-x[0], -x[2]))
    print(f"Parsed {parsed_ok} render meshes | Meshes with >=6 large stretched UV triangles: {len(hits)}")
    print(f"\n=== TOP {args.top} MOST UV-STRETCHED BUILDING MESHES ===")
    for bad, tot, mr, rel, mats in hits[:args.top]:
        print(f"  {bad:4d}/{tot:<5d} tris (max {mr:5.1f}x) | {rel} | mats={mats[:3]}")


if __name__ == "__main__":
    main()
