# Release QA Tools

Standalone Python 3.10+ verification utility (`prepare_public_release.py`) used to validate all 5 TimeLight Hi-Res modules before release.

## Checks Performed

- Valid DX9 DDS headers (`DXT1` / `DXT3` / `DXT5`)
- Complete mipmap chains (`1 + floor(log2(max(w, h)))`)
- Valid Ogre3D `[MeshSerializer_v*` headers on `.mesh` files
- Zero file overlap across `KlsHiResTextures`, `KlsHiResCharacters`, and `KlsHiResGapCloser`
- Text hygiene audit across `.mod`, `.info`, `.txt`, and `.md` files (zero em/en dashes, optional custom blocklist)
- Optional `.mod` / `_.info` metadata generation and `KlsMeshUvFix` release zip packaging

## Usage

```bash
python prepare_public_release.py --mods-dir "/path/to/Kenshi/mods" --release-dir "./public_release"
```

Pass `--rewrite-meta` to update `.mod` and `_.info` metadata, `--zip-uvfix` to build `TimeLight_KlsMeshUvFix_v1.0.0.zip`, or `--forbidden-tokens-file <path>` to supply additional text-audit rules.
