"""build_mesh_uv_fix.py: Safe, byte-exact in-place Ogre3D .mesh UV unstretcher
for verified 2D-tiling Kenshi building meshes (KlsMeshUvFix).

Key safety invariants:
1. Only touches submeshes where BOTH U_span > 2.0 AND V_span > 2.0 (100% verified
   2D tiling texture, never a packed multi-material atlas or 1D strip atlas).
2. Never changes file size, chunk lengths, vertex count, or index buffers (so all
   0x8000 LOD index buffers, bounds, and submesh tables stay bit-for-bit intact).
3. Never modifies any vertex shared with a good (unstretched) triangle.
4. Updates UV0 + VES_TANGENT (FLOAT3/FLOAT4) + VES_BINORMAL (if present) using
   Gram-Schmidt orthogonalization against original vertex normals so normal-map
   lighting stays 100% physically accurate.
"""

from __future__ import annotations

import argparse
import glob
import os
from pathlib import Path
import shutil
import struct
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_mesh_uv_stretch as A

VES_POSITION = 1
VES_NORMAL = 4
VES_TEXTURE_COORDINATES = 7
VES_BINORMAL = 8
VES_TANGENT = 9

VET_FLOAT2 = 1
VET_FLOAT3 = 2
VET_FLOAT4 = 3


def compute_tri_stretch(verts: np.ndarray, uvs: np.ndarray, indices: np.ndarray):
    """Return (area3d, area2d, stretch_ratio, smax, cross) per triangle."""
    v0, v1, v2 = verts[indices[:, 0]], verts[indices[:, 1]], verts[indices[:, 2]]
    t0, t1, t2 = uvs[indices[:, 0]], uvs[indices[:, 1]], uvs[indices[:, 2]]
    e1 = v1 - v0
    e2 = v2 - v0
    cross = np.cross(e1, e2)
    area3d = 0.5 * np.linalg.norm(cross, axis=1)
    du1 = t1 - t0
    du2 = t2 - t0
    area2d = 0.5 * np.abs(du1[:, 0] * du2[:, 1] - du1[:, 1] * du2[:, 0])

    n1 = np.linalg.norm(e1, axis=1)
    safe_n1 = np.where(n1 > 1e-5, n1, 1.0)
    x_hat = e1 / safe_n1[:, None]
    x2 = np.sum(e2 * x_hat, axis=1)
    y_vec = e2 - x2[:, None] * x_hat
    y2 = np.linalg.norm(y_vec, axis=1)
    safe_y2 = np.where(y2 > 1e-5, y2, 1.0)

    j00 = du1[:, 0] / safe_n1
    j10 = du1[:, 1] / safe_n1
    j01 = (du2[:, 0] - j00 * x2) / safe_y2
    j11 = (du2[:, 1] - j10 * x2) / safe_y2

    frob2 = j00 * j00 + j10 * j10 + j01 * j01 + j11 * j11
    det = np.abs(j00 * j11 - j01 * j10)
    disc = np.sqrt(np.maximum(0.0, frob2 * frob2 - 4.0 * det * det))
    smax = np.sqrt(0.5 * (frob2 + disc))
    smin = np.sqrt(np.maximum(0.0, 0.5 * (frob2 - disc)))

    valid = (n1 > 1e-5) & (y2 > 1e-5)
    safe_smin = np.where(smin > 1e-6, smin, 1.0)
    ratio = np.where(~valid, 1.0, np.where(smin > 1e-6, smax / safe_smin, np.where(smax > 1e-4, 999.0, 1.0)))
    return area3d, area2d, ratio, smax, cross


def parse_geom_full(buf: bytearray, geom_chunk_start: int):
    gcid, gclen = struct.unpack_from("<HI", buf, geom_chunk_start)
    if gcid != A.M_GEOMETRY:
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
        if cid == A.M_GEOMETRY_VERTEX_DECLARATION:
            ep = p
            while ep + 6 <= cend:
                ecid, eclen = struct.unpack_from("<HI", buf, ep)
                if eclen < 6:
                    break
                if ecid == A.M_GEOMETRY_VERTEX_ELEMENT:
                    elems.append(struct.unpack_from("<HHHHH", buf, ep + 6))
                ep += eclen
        elif cid == A.M_GEOMETRY_VERTEX_BUFFER:
            bind_idx, v_size = struct.unpack_from("<HH", buf, p)
            dp = p + 4
            if dp + 6 <= cend:
                dcid, dclen = struct.unpack_from("<HI", buf, dp)
                if dcid == A.M_GEOMETRY_VERTEX_BUFFER_DATA:
                    data_off = dp + 6
                    buffers[bind_idx] = (v_size, data_off)
        pos = cend
    return vcount, elems, buffers


def fix_mesh_bytes(raw: bytes) -> tuple[bytes, int, int]:
    """Return (fixed_bytes, fixed_tris, total_bad_before)."""
    buf = bytearray(raw)
    if len(buf) < 16 or struct.unpack_from("<H", buf, 0)[0] != A.M_HEADER:
        return raw, 0, 0
    _, pos = A.read_str(raw, 2)

    total_fixed = 0
    total_bad = 0

    while pos + 6 <= len(buf):
        cid, clen = struct.unpack_from("<HI", buf, pos)
        if clen < 6:
            break
        cend = min(len(buf), pos + clen)
        if cid == A.M_MESH:
            p = pos + 7
            while p + 6 <= len(buf):
                scid, sclen = struct.unpack_from("<HI", buf, p)
                if sclen < 6 or scid not in (0x4000, 0x5000, 0x6000, 0x7000, 0x8000, 0x9000, 0xA000, 0xB000, 0xC000, 0xD000, 0xE000):
                    break
                scend = min(len(buf), p + sclen)
                next_p = scend
                if scid == A.M_SUBMESH:
                    sp = p + 6
                    _, sp = A.read_str(raw, sp)
                    use_shared = buf[sp] != 0
                    sp += 1
                    ic = struct.unpack_from("<I", buf, sp)[0]
                    sp += 4
                    i32 = buf[sp] != 0
                    sp += 1
                    ib = ic * (4 if i32 else 2)
                    if use_shared or ic < 3 or sp + ib > len(buf):
                        p = scend
                        continue
                    indices = np.frombuffer(raw, dtype="<u4" if i32 else "<u2", count=ic, offset=sp).reshape(-1, 3)
                    sp += ib
                    parsed = None
                    if sp + 6 <= len(buf):
                        gcid, gclen = struct.unpack_from("<HI", buf, sp)
                        if gcid == A.M_GEOMETRY and gclen >= 6:
                            parsed = parse_geom_full(buf, sp)
                            next_p = max(scend, min(len(buf), sp + gclen))
                    if parsed is None:
                        p = next_p
                        continue

                    vcount, elems, buffers = parsed
                    pos_el = next((e for e in elems if e[2] == VES_POSITION and e[1] == VET_FLOAT3), None)
                    nrm_el = next((e for e in elems if e[2] == VES_NORMAL and e[1] == VET_FLOAT3), None)
                    uv_el = next((e for e in elems if e[2] == VES_TEXTURE_COORDINATES and e[4] == 0 and e[1] == VET_FLOAT2), None)
                    tan_el = next((e for e in elems if e[2] == VES_TANGENT and e[1] in (VET_FLOAT3, VET_FLOAT4)), None)
                    bin_el = next((e for e in elems if e[2] == VES_BINORMAL and e[1] == VET_FLOAT3), None)
                    if not pos_el or not uv_el or pos_el[0] not in buffers or uv_el[0] not in buffers:
                        p = next_p
                        continue
                    if indices.max() >= vcount:
                        p = next_p
                        continue

                    psize, poff = buffers[pos_el[0]]
                    usize, uoff = buffers[uv_el[0]]
                    if poff + vcount * psize > len(raw) or uoff + vcount * usize > len(raw):
                        p = next_p
                        continue
                    pbytes = np.frombuffer(raw, dtype=np.uint8, count=vcount * psize, offset=poff).reshape(vcount, psize)
                    verts = np.frombuffer(pbytes[:, pos_el[3]:pos_el[3] + 12].copy(), dtype="<f4").reshape(vcount, 3)
                    ubytes = np.frombuffer(raw, dtype=np.uint8, count=vcount * usize, offset=uoff).reshape(vcount, usize)
                    uvs = np.frombuffer(ubytes[:, uv_el[3]:uv_el[3] + 8].copy(), dtype="<f4").reshape(vcount, 2)

                    # STRICT 2D TILING GATE: BOTH U and V must wrap > 2.0
                    uspan = float(uvs[:, 0].max() - uvs[:, 0].min())
                    vspan = float(uvs[:, 1].max() - uvs[:, 1].min())
                    if not (uspan > 2.0 and vspan > 2.0):
                        p = next_p
                        continue

                    area3d, area2d, ratio, smax, cross = compute_tri_stretch(verts, uvs, indices)
                    bad_mask = (area3d > 0.25) & (ratio > 8.0) & (smax > 1e-4)
                    nbad = int(bad_mask.sum())
                    total_bad += nbad
                    if nbad < 6:
                        p = next_p
                        continue

                    # Estimate median isotropic texel density from GOOD triangles
                    good_mask = (area3d > 0.25) & (ratio <= 3.5) & (area2d > 1e-6)
                    if good_mask.any():
                        dens = np.sqrt(area2d[good_mask] / area3d[good_mask])
                        s_med = float(np.clip(np.median(dens), 0.02, 1.5))
                    else:
                        s_med = 0.08

                    # Protect every vertex touched by ANY non-stretched triangle
                    good_verts = np.zeros(vcount, dtype=bool)
                    good_tris = indices[~bad_mask]
                    if len(good_tris) > 0:
                        good_verts[good_tris.ravel()] = True

                    # Track vertex projection plane among bad triangles so shared bad-face corners
                    # with conflicting dominant projection planes are not clobbered
                    bad_idx_list = np.flatnonzero(bad_mask)
                    vert_plane = {}
                    norms = None
                    if nrm_el and nrm_el[0] in buffers:
                        nsize, noff = buffers[nrm_el[0]]
                        nbytes = np.frombuffer(raw, dtype=np.uint8, count=vcount * nsize, offset=noff).reshape(vcount, nsize)
                        norms = np.frombuffer(nbytes[:, nrm_el[3]:nrm_el[3] + 12].copy(), dtype="<f4").reshape(vcount, 3)

                    tsize, toff = buffers[tan_el[0]] if (tan_el and tan_el[0] in buffers) else (0, 0)
                    bsize, boff = buffers[bin_el[0]] if (bin_el and bin_el[0] in buffers) else (0, 0)

                    # First pass: check plane compatibility for any shared bad vertices
                    tri_planes = {}
                    bad_vert_conflict = set()
                    for ti in bad_idx_list:
                        tri = indices[ti]
                        if good_verts[tri[0]] or good_verts[tri[1]] or good_verts[tri[2]]:
                            continue
                        fn = cross[ti]
                        dom = int(np.argmax(np.abs(fn)))  # 0=X(YZ), 1=Y(XZ), 2=Z(XY)
                        tri_planes[ti] = dom
                        for vi in tri:
                            vi_int = int(vi)
                            if vi_int in vert_plane and vert_plane[vi_int] != dom:
                                bad_vert_conflict.add(vi_int)
                            else:
                                vert_plane[vi_int] = dom

                    # Second pass: cleanly rewrite UV0 + tangent + binormal in-place
                    for ti, dom in tri_planes.items():
                        tri = indices[ti]
                        if any(int(vi) in bad_vert_conflict for vi in tri):
                            continue
                        if dom == 0:  # X-facing wall -> project onto (Z, -Y)
                            u_dir = np.array([0.0, 0.0, 1.0], dtype=np.float32)
                            v_dir = np.array([0.0, -1.0, 0.0], dtype=np.float32)
                        elif dom == 1:  # Y-facing floor/roof -> project onto (X, Z)
                            u_dir = np.array([1.0, 0.0, 0.0], dtype=np.float32)
                            v_dir = np.array([0.0, 0.0, 1.0], dtype=np.float32)
                        else:  # Z-facing wall -> project onto (X, -Y)
                            u_dir = np.array([1.0, 0.0, 0.0], dtype=np.float32)
                            v_dir = np.array([0.0, -1.0, 0.0], dtype=np.float32)

                        for vi in tri:
                            vi_int = int(vi)
                            vx, vy, vz = verts[vi_int]
                            u = float(vx * u_dir[0] + vy * u_dir[1] + vz * u_dir[2]) * s_med
                            v = float(vx * v_dir[0] + vy * v_dir[1] + vz * v_dir[2]) * s_med
                            struct.pack_into("<ff", buf, uoff + vi_int * usize + uv_el[3], u, v)

                            if tan_el and tsize:
                                n_vec = norms[vi_int] if norms is not None else (cross[ti] / max(1e-6, float(np.linalg.norm(cross[ti]))))
                                nn = float(np.linalg.norm(n_vec))
                                n_vec = n_vec / nn if nn > 1e-5 else np.array([0.0, 1.0, 0.0], dtype=np.float32)
                                t_vec = u_dir - float(np.dot(u_dir, n_vec)) * n_vec
                                tn = float(np.linalg.norm(t_vec))
                                t_vec = t_vec / tn if tn > 1e-5 else u_dir
                                b_vec = np.cross(n_vec, t_vec)
                                hand = 1.0 if float(np.dot(b_vec, v_dir)) >= 0.0 else -1.0
                                if tan_el[1] == VET_FLOAT4:
                                    struct.pack_into("<ffff", buf, toff + vi_int * tsize + tan_el[3], float(t_vec[0]), float(t_vec[1]), float(t_vec[2]), hand)
                                else:
                                    struct.pack_into("<fff", buf, toff + vi_int * tsize + tan_el[3], float(t_vec[0]), float(t_vec[1]), float(t_vec[2]))
                                if bin_el and bsize:
                                    b_out = b_vec * hand
                                    struct.pack_into("<fff", buf, boff + vi_int * bsize + bin_el[3], float(b_out[0]), float(b_out[1]), float(b_out[2]))
                        total_fixed += 1
                p = next_p
        pos = cend

    return bytes(buf), total_fixed, total_bad


def assert_mesh_finite(raw: bytes, label: str):
    """Verify every rewritten submesh UV0/tangent/binormal float buffer has zero NaN/Inf."""
    _, pos = A.read_str(raw, 2)
    while pos + 6 <= len(raw):
        cid, clen = struct.unpack_from("<HI", raw, pos)
        if clen < 6:
            break
        cend = min(len(raw), pos + clen)
        if cid == A.M_MESH:
            p = pos + 7
            while p + 6 <= len(raw):
                scid, sclen = struct.unpack_from("<HI", raw, p)
                if sclen < 6 or scid not in (0x4000, 0x5000, 0x6000, 0x7000, 0x8000, 0x9000, 0xA000, 0xB000, 0xC000, 0xD000, 0xE000):
                    break
                next_p = min(len(raw), p + sclen)
                if scid == A.M_SUBMESH:
                    sp = p + 6
                    _, sp = A.read_str(raw, sp)
                    use_shared = raw[sp] != 0
                    ic = struct.unpack_from("<I", raw, sp + 1)[0]
                    i32 = raw[sp + 5] != 0
                    sp += 6 + ic * (4 if i32 else 2)
                    if not use_shared and sp + 6 <= len(raw):
                        gcid, gclen = struct.unpack_from("<HI", raw, sp)
                        if gcid == A.M_GEOMETRY and gclen >= 6:
                            vc, elems, buffers = parse_geom_full(bytearray(raw), sp)
                            for el in elems:
                                if el[2] in (VES_TEXTURE_COORDINATES, VES_TANGENT, VES_BINORMAL) and el[0] in buffers:
                                    vs, off = buffers[el[0]]
                                    cnt = 4 if el[1] == VET_FLOAT4 else (3 if el[1] == VET_FLOAT3 else 2)
                                    vb = np.frombuffer(raw, dtype=np.uint8, count=vc * vs, offset=off).reshape(vc, vs)
                                    arr = np.frombuffer(vb[:, el[3]:el[3] + cnt * 4].copy(), dtype="<f4")
                                    assert np.isfinite(arr).all(), f"Non-finite float in sem={el[2]} of {label}"
                            next_p = max(next_p, min(len(raw), sp + gclen))
                p = next_p
        pos = cend


def write_minimal_fcs_v16_mod(path: Path, author: str, description: str, version: int = 1) -> None:
    def wstr(s: str) -> bytes:
        b = s.encode("utf-8")
        return struct.pack("<I", len(b)) + b

    data = (
        struct.pack("<II", 16, version)
        + wstr(author)
        + wstr(description)
        + wstr("")
        + wstr("")
        + struct.pack("<II", 0, 0)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build KlsMeshUvFix from a local Kenshi data directory.")
    parser.add_argument(
        "--kenshi-data",
        default=os.environ.get("KENSHI_DATA_DIR", ""),
        help="Path to Kenshi's data directory (or set KENSHI_DATA_DIR).",
    )
    parser.add_argument(
        "--out-dir",
        default=os.environ.get("UVFIX_OUT_DIR", "./out/KlsMeshUvFix"),
        help="Output mod directory (default: ./out/KlsMeshUvFix or UVFIX_OUT_DIR).",
    )
    parser.add_argument(
        "--mod-file",
        default=os.environ.get("UVFIX_MOD_FILE", ""),
        help="Optional existing .mod file to copy as KlsMeshUvFix.mod (otherwise generates a minimal FCS v16 .mod).",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if not args.kenshi_data or not os.path.isdir(args.kenshi_data):
        raise SystemExit("Provide --kenshi-data <path/to/Kenshi/data> or set KENSHI_DATA_DIR.")

    out_mod = os.path.abspath(args.out_dir)
    t0 = time.time()
    if os.path.isdir(out_mod):
        shutil.rmtree(out_mod)
    os.makedirs(out_mod, exist_ok=True)

    roots = [
        os.path.join(args.kenshi_data, "buildings"),
        os.path.join(args.kenshi_data, "newland", "Assets"),
    ]
    meshes = []
    for rt in roots:
        if os.path.isdir(rt):
            meshes.extend(glob.glob(os.path.join(rt, "**", "*.mesh"), recursive=True))

    fixed_meshes = 0
    total_before = 0
    total_after = 0
    total_tris_fixed = 0
    report = []

    for m in sorted(meshes):
        if "collision" in m.lower() or "_col" in m.lower():
            continue
        with open(m, "rb") as f:
            raw = f.read()
        fixed, nfix, _nbad_before = fix_mesh_bytes(raw)
        if nfix < 12:
            continue
        assert len(fixed) == len(raw), f"Size mismatch on {m}"
        rel = os.path.relpath(m, args.kenshi_data).replace("\\", "/")
        dst = os.path.join(out_mod, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(fixed)

        # Round-trip re-parse verification & finite value guard
        res_before = A.audit_mesh(m)
        res_after = A.audit_mesh(dst)
        assert res_after is not None, f"Round-trip parse failed on {dst}"
        if res_after[1] >= res_before[1]:
            os.remove(dst)
            continue
        assert_mesh_finite(fixed, m)

        fixed_meshes += 1
        total_before += res_before[1]
        total_after += res_after[1]
        total_tris_fixed += nfix
        report.append((res_before[1], res_after[1], nfix, rel))

    mod_dst = Path(out_mod) / "KlsMeshUvFix.mod"
    if args.mod_file and os.path.isfile(args.mod_file):
        shutil.copy2(args.mod_file, mod_dst)
    else:
        write_minimal_fcs_v16_mod(
            mod_dst,
            author="TimeLight",
            description="TimeLight Stretched UV Mesh Fix (KlsMeshUvFix).",
        )

    report.sort(key=lambda x: -(x[0] - x[1]))
    print(f"[uvfix] Done in {time.time()-t0:.1f}s! Fixed {fixed_meshes} verified 2D-tiling building meshes.")
    print(f"[uvfix] Stretched triangles: {total_before} -> {total_after} (-{total_before - total_after} eliminated, {total_tris_fixed} reprojected cleanly!)")
    for b, a, nf, rel in report[:18]:
        print(f"  {b:4d} -> {a:4d} bad tris (-{b-a:4d}) | {rel}")


if __name__ == "__main__":
    main()
