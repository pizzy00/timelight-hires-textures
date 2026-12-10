#!/usr/bin/env python3
"""Rewrite clean TimeLight public .mod / _.info metadata in staging & mods directories,
run full 5-pack release QA (zero overlap, valid DDS/mesh headers, full mip chains,
text hygiene checks), and emit a summary JSON report.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import time
import zipfile
from pathlib import Path

PACK_META = {
    "KlsHiResTextures": {
        "title": "TimeLight Hi-Res World & Terrain Textures",
        "tags": ["Buildings", "Environment/Map", "Graphical", "Items/Weapons"],
        "desc": (
            "TimeLight Hi-Res World & Terrain Textures overhauls Kenshi's terrain biomes, cliffs, roads, "
            "buildings, interiors, furniture, weapons, foliage, and props while staying faithful to the original art direction.\n\n"
            "Every diffuse texture preserves original color balance and material identity with channel-accurate "
            "specular and cutout alpha plus matched micro-detail normal maps. Encoded cleanly as DX9 DXT1/DXT5 "
            "with full mipmap chains for native vanilla Kenshi compatibility."
        ),
    },
    "KlsHiResCharacters": {
        "title": "TimeLight Hi-Res Characters, Armor & Creatures",
        "tags": ["Characters", "Clothing/Armour", "Creatures", "Graphical"],
        "desc": (
            "TimeLight Hi-Res Characters, Armor & Creatures upgrades Kenshi's character skins, heads, hair, "
            "armor sets, clothing, bandages, creatures, and combat splatter details while keeping vanilla proportions and colors intact.\n\n"
            "Encoded cleanly as DX9 DXT1/DXT5 with full mipmap chains and calibrated specular/cutout alpha channels."
        ),
    },
    "KlsHiResGapCloser": {
        "title": "TimeLight Hi-Res Towns, Atlases & Props",
        "tags": ["Buildings", "Environment/Map", "Graphical", "Total Overhaul"],
        "desc": (
            "TimeLight Hi-Res Towns, Atlases & Props completes full world coverage across town walls, gates, "
            "8K mega-structure atlases, doors, banners, crafting benches, and remaining clothing/terrain assets.\n\n"
            "Zero file overlap with TimeLight Hi-Res World & Terrain Textures and Characters packs. Clean DX9 DDS with full mip chains."
        ),
    },
    "KlsMeshUvFix": {
        "title": "TimeLight Stretched UV Mesh Fix",
        "tags": ["Buildings", "Bug Fixes", "Environment/Map", "Graphical"],
        "desc": (
            "TimeLight Stretched UV Mesh Fix repairs 156 Kenshi building, wall, rock, and environment .mesh files "
            "that ship with extreme tiled UV spans causing blurry or smeared streaks regardless of texture resolution.\n\n"
            "Eliminates over 113,000 stretched triangles with verified vertex buffers and clean tangent/binormal frames."
        ),
    },
    "KlsTerrain4K": {
        "title": "TimeLight True 4K Terrain (MeitouClient Addon)",
        "tags": ["Environment/Map", "Graphical", "Total Overhaul"],
        "desc": (
            "TimeLight True 4K Terrain upgrades 159 biome ground textures and matched micro-detail normal maps to 4096x4096 "
            "and unlocks high-density 4K terrain cache synthesis with live resolution toggles in MeitouClient."
        ),
    },
}

DEFAULT_FORBIDDEN_TOKENS = [
    chr(0x2014),  # em dash
    chr(0x2013),  # en dash
]


def load_forbidden_tokens(tokens_arg: str, tokens_file: str) -> list[str]:
    tokens = list(DEFAULT_FORBIDDEN_TOKENS)
    if tokens_arg:
        tokens.extend(t.strip().lower() for t in tokens_arg.split(",") if t.strip())
    if tokens_file:
        p = Path(tokens_file)
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    tokens.append(line.lower())
    return list(dict.fromkeys(tokens))


def write_fcs_v16_mod(path: Path, author: str, description: str, version: int = 1) -> None:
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


def write_mod_info(path: Path, mod_name: str, title: str, tags: list[str]) -> None:
    tag_lines = "\n".join(f"    <string>{t}</string>" for t in tags)
    xml = (
        '<?xml version="1.0"?>\n'
        '<ModData xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n'
        "  <id>0</id>\n"
        f"  <mod>{mod_name}</mod>\n"
        f"  <title>{title}</title>\n"
        "  <tags>\n"
        f"{tag_lines}\n"
        "  </tags>\n"
        "  <visibility>0</visibility>\n"
        "</ModData>\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml, encoding="utf-8")


def audit_text_clean(label: str, text: str, allow_meitou: bool, forbidden_tokens: list[str]) -> list[str]:
    low = text.lower()
    hits = []
    for tok in forbidden_tokens:
        if tok in low:
            hits.append(f"{label}: contains {tok!r}")
    if not allow_meitou and "meitou" in low:
        hits.append(f"{label}: contains 'meitou' in vanilla pack")
    return hits


def parse_dds(path: Path) -> tuple[int, int, int, str] | None:
    try:
        with open(path, "rb") as f:
            h = f.read(128)
        if len(h) < 128 or h[:4] != b"DDS ":
            return None
        flags = struct.unpack_from("<I", h, 8)[0]
        ht, w = struct.unpack_from("<II", h, 12)
        mips = struct.unpack_from("<I", h, 28)[0]
        mc = mips if ((flags & 0x20000) and mips > 0) else 1
        pfflags = struct.unpack_from("<I", h, 80)[0]
        fourcc = h[84:88].decode("ascii", errors="ignore").strip("\x00 ") if (pfflags & 4) else "RAW"
        return int(w), int(ht), int(mc), fourcc
    except Exception:
        return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify TimeLight Hi-Res mod packs and emit a QA report.")
    parser.add_argument(
        "--mods-dir",
        default=os.environ.get("KENSHI_MODS_DIR", "./mods"),
        help="Path to Kenshi mods directory containing the built packs (or set KENSHI_MODS_DIR).",
    )
    parser.add_argument(
        "--out-root",
        default=os.environ.get("TIMELIGHT_OUT_ROOT", ""),
        help="Optional staging root containing <PackName>/ folders to also update metadata in.",
    )
    parser.add_argument(
        "--release-dir",
        default=os.environ.get("TIMELIGHT_RELEASE_DIR", "./public_release"),
        help="Directory to write release_qa_report.json and optional zip archive.",
    )
    parser.add_argument(
        "--rewrite-meta",
        action="store_true",
        help="Rewrite <Pack>.mod and _<Pack>.info files before auditing.",
    )
    parser.add_argument(
        "--zip-uvfix",
        action="store_true",
        help="Create TimeLight_KlsMeshUvFix_v1.0.0.zip inside --release-dir.",
    )
    parser.add_argument(
        "--forbidden-tokens",
        default=os.environ.get("TIMELIGHT_FORBIDDEN_TOKENS", ""),
        help="Optional comma-separated extra forbidden substrings to check in pack text files.",
    )
    parser.add_argument(
        "--forbidden-tokens-file",
        default=os.environ.get("TIMELIGHT_FORBIDDEN_TOKENS_FILE", ""),
        help="Optional newline-delimited file of extra forbidden substrings.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    t0 = time.time()
    mods_dir = Path(args.mods_dir).resolve()
    release_dir = Path(args.release_dir).resolve()
    out_root = Path(args.out_root).resolve() if args.out_root else None
    forbidden_tokens = load_forbidden_tokens(args.forbidden_tokens, args.forbidden_tokens_file)

    release_dir.mkdir(parents=True, exist_ok=True)
    qa_report = {"packs": {}, "overlaps": [], "text_audit_errors": [], "errors": []}

    # 1. Audit (and optionally rewrite) .mod and _.info metadata
    for pk, meta in PACK_META.items():
        allow_meitou = pk == "KlsTerrain4K"
        qa_report["text_audit_errors"].extend(
            audit_text_clean(f"{pk}.title", meta["title"], allow_meitou, forbidden_tokens)
        )
        qa_report["text_audit_errors"].extend(
            audit_text_clean(f"{pk}.desc", meta["desc"], allow_meitou, forbidden_tokens)
        )
        if args.rewrite_meta:
            targets = [mods_dir / pk]
            if out_root is not None:
                targets.append(out_root / pk)
            for dst_root in targets:
                if dst_root.is_dir():
                    write_fcs_v16_mod(dst_root / f"{pk}.mod", "TimeLight", meta["desc"], version=1)
                    write_mod_info(dst_root / f"_{pk}.info", pk, meta["title"], meta["tags"])

    # 2. Scan all 5 packs in mods_dir
    tex_pack_files: dict[str, set[str]] = {}
    for pk in PACK_META:
        pdir = mods_dir / pk
        if not pdir.is_dir():
            qa_report["errors"].append(f"Missing pack dir: {pdir}")
            continue
        files = [p for p in pdir.rglob("*") if p.is_file()]
        total_bytes = sum(p.stat().st_size for p in files)
        dds_files = [p for p in files if p.suffix.lower() == ".dds"]
        mesh_files = [p for p in files if p.suffix.lower() == ".mesh"]
        png_files = [p for p in files if p.suffix.lower() == ".png"]
        bad_dds = []
        bad_mips = []
        bad_mesh = []
        leaks = []

        for dp in dds_files:
            rel = dp.relative_to(pdir).as_posix()
            if "loading_screen" in rel.lower() or "showmods" in rel.lower():
                leaks.append(rel)
            info = parse_dds(dp)
            if not info:
                bad_dds.append((rel, "invalid_header"))
                continue
            w, h, mc, fcc = info
            if w <= 0 or h <= 0 or fcc not in ("DXT1", "DXT3", "DXT5"):
                bad_dds.append((rel, f"{w}x{h} {fcc}"))
            want_mips = 1 + int(math.floor(math.log2(max(w, h))))
            if mc != want_mips:
                bad_mips.append((rel, mc, want_mips))

        for mp in mesh_files:
            rel = mp.relative_to(pdir).as_posix()
            with open(mp, "rb") as f:
                hdr = f.read(32)
            if b"[MeshSerializer_v" not in hdr:
                bad_mesh.append(rel)

        allow_meitou = pk == "KlsTerrain4K"
        for tp in files:
            if tp.suffix.lower() in (".info", ".txt", ".md"):
                qa_report["text_audit_errors"].extend(
                    audit_text_clean(
                        f"{pk}/{tp.name}",
                        tp.read_text(encoding="utf-8", errors="ignore"),
                        allow_meitou,
                        forbidden_tokens,
                    )
                )
            elif tp.suffix.lower() == ".mod":
                raw_txt = tp.read_bytes().decode("utf-8", errors="ignore")
                qa_report["text_audit_errors"].extend(
                    audit_text_clean(f"{pk}/{tp.name}", raw_txt, allow_meitou, forbidden_tokens)
                )

        if pk in ("KlsHiResTextures", "KlsHiResCharacters", "KlsHiResGapCloser"):
            tex_pack_files[pk] = {
                p.relative_to(pdir).as_posix().lower()
                for p in files
                if p.suffix.lower() in (".dds", ".png", ".jpg", ".jpeg", ".tga")
            }

        qa_report["packs"][pk] = {
            "title": PACK_META[pk]["title"],
            "path": str(pdir),
            "total_files": len(files),
            "total_gb": round(total_bytes / (1024 ** 3), 3),
            "total_mb": round(total_bytes / (1024 ** 2), 1),
            "dds_count": len(dds_files),
            "png_count": len(png_files),
            "mesh_count": len(mesh_files),
            "bad_dds": len(bad_dds),
            "bad_mips": len(bad_mips),
            "bad_mesh": len(bad_mesh),
            "leaks": leaks,
            "bad_dds_sample": bad_dds[:10],
            "bad_mips_sample": bad_mips[:10],
        }

    # 3. Check cross-pack file overlap among the 3 texture packs
    pnames = list(tex_pack_files.keys())
    for i in range(len(pnames)):
        for j in range(i + 1, len(pnames)):
            a, b = pnames[i], pnames[j]
            ov = sorted(tex_pack_files[a] & tex_pack_files[b])
            if ov:
                qa_report["overlaps"].append({"a": a, "b": b, "count": len(ov), "sample": ov[:15]})

    # 4. Optional clean release zip for KlsMeshUvFix (~100 MB)
    if args.zip_uvfix:
        mesh_zip = release_dir / "TimeLight_KlsMeshUvFix_v1.0.0.zip"
        mesh_src = mods_dir / "KlsMeshUvFix"
        if mesh_src.is_dir():
            with zipfile.ZipFile(mesh_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                for p in sorted(mesh_src.rglob("*")):
                    if p.is_file():
                        zf.write(p, arcname=f"KlsMeshUvFix/{p.relative_to(mesh_src).as_posix()}")
            qa_report["mesh_uvfix_zip"] = {"path": str(mesh_zip), "mb": round(mesh_zip.stat().st_size / (1024 ** 2), 1)}

    out_json = release_dir / "release_qa_report.json"
    out_json.write_text(json.dumps(qa_report, indent=2), encoding="utf-8")
    print(f"[QA] Done in {time.time()-t0:.1f}s -> {out_json}")
    for pk, st in qa_report["packs"].items():
        print(
            f"  {pk:20s} files={st['total_files']:4d} size={st['total_mb']:7.1f} MB "
            f"bad_dds={st['bad_dds']} bad_mips={st['bad_mips']} bad_mesh={st['bad_mesh']} leaks={len(st['leaks'])}"
        )
    print(f"  Overlaps: {len(qa_report['overlaps'])} | Text audit errors: {len(qa_report['text_audit_errors'])}")
    if qa_report["text_audit_errors"]:
        print("TEXT ERRORS:", qa_report["text_audit_errors"])
    if qa_report["overlaps"]:
        print("OVERLAPS:", qa_report["overlaps"])


if __name__ == "__main__":
    main()
