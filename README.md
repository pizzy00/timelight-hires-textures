# TimeLight Hi-Res Texture Suite [Kenshi & MeitouClient]

![TimeLight Hi-Res Texture Suite Cover](media/cover.jpg)

A modular high-resolution texture and mesh-UV restoration suite for **Kenshi** and **[MeitouClient](https://github.com/VlcekM/MeitouClient)**. Designed to stay faithful to Kenshi's original color balance, material identity, and art direction while eliminating blurry upscales, alpha artifacts, and stretched building UVs.

- **Interactive Comparison Gallery:** https://beepistoostrong.com/textures/
- **Bug Reports & Feedback (Discord):** https://discord.gg/uz6HxCxSWx

> **Beta / Work in Progress:** This suite is an active work in progress. Visual edge cases or bugs may still appear, and packs will continue receiving polish updates.
>
> **AI Tooling Disclosure:** Built with AI-assisted image restoration and automated visual quality-verification workflows combined with manual inspection, alongside deterministic Ogre3D mesh and DDS tooling. All source code and utilities in this repository are open source under GPL-3.0.

![TimeLight Hi-Res Before and After Swipe](media/swipe.gif)

---

## Suite Lineup

Every texture pack is encoded cleanly as native DX9 DDS (`DXT1` / `DXT5`) with full mipmap chains, exact vanilla aspect ratios, channel-accurate specular and cutout alpha, and matched normal maps for full compatibility with stock Kenshi and MeitouClient.

| Pack / Module | Mod Folder & Plugin | Engine Support | Files & Assets | Unpacked Size | Steam Workshop |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **TimeLight Hi-Res World & Terrain Textures** | `KlsHiResTextures` (`KlsHiResTextures.mod`) | Kenshi & MeitouClient | 766 files (764 DDS) | 5.673 GB (5,808.7 MB) | [Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=https://steamcommunity.com/sharedfiles/filedetails/?id=3854059085) |
| **TimeLight Hi-Res Characters, Armor & Creatures** | `KlsHiResCharacters` (`KlsHiResCharacters.mod`) | Kenshi & MeitouClient | 284 files (281 DDS, 1 PNG) | 3.161 GB (3,237.2 MB) | [Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=https://steamcommunity.com/sharedfiles/filedetails/?id=3854059124) |
| **TimeLight Hi-Res Towns, Atlases & Props** | `KlsHiResGapCloser` (`KlsHiResGapCloser.mod`) | Kenshi & MeitouClient | 606 files (599 DDS, 5 PNG) | 5.39 GB (5,519.5 MB) | [Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=https://steamcommunity.com/sharedfiles/filedetails/?id=3854059176) |
| **TimeLight Stretched UV Mesh Fix** | `KlsMeshUvFix` (`KlsMeshUvFix.mod`) | Kenshi & MeitouClient | 158 files (156 `.mesh`) | 0.2 GB (204.6 MB / 100.3 MB zip) | [Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=https://steamcommunity.com/sharedfiles/filedetails/?id=3854059225) |
| **TimeLight True 4K Terrain** *(Optional Addon)* | `KlsTerrain4K` (`KlsTerrain4K.mod`) | **MeitouClient Only** | 299 files (295 DDS) | 4.833 GB (4,949.4 MB) | [Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=https://steamcommunity.com/sharedfiles/filedetails/?id=3854059269) |

### Module Details

1. **TimeLight Hi-Res World & Terrain Textures (`KlsHiResTextures`)**
   Overhauls Kenshi's terrain biomes, cliffs, roads, buildings, interiors, furniture, weapons, foliage, and props up to 4K while preserving original art direction and material response.
2. **TimeLight Hi-Res Characters, Armor & Creatures (`KlsHiResCharacters`)**
   Upgrades character skins, faces, hair, armor plates, clothing, bandages, creatures, and combat splatter details while keeping vanilla colors and proportions intact.
3. **TimeLight Hi-Res Towns, Atlases & Props (`KlsHiResGapCloser`)**
   Completes full world coverage across town walls, gates, 8K mega-structure atlases, doors, banners, crafting benches, and remaining clothing/terrain assets with **zero file overlap** against the other packs.
4. **TimeLight Stretched UV Mesh Fix (`KlsMeshUvFix`)**
   Repairs 156 Kenshi building, wall, rock, and environment `.mesh` files whose stock UV coordinates spanned extreme tile ranges, eliminating over 113,000 stretched triangles with verified vertex buffers and orthogonalized tangent/binormal frames.
5. **TimeLight True 4K Terrain (`KlsTerrain4K`, Optional `[MeitouClient Only]`)**
   Upgrades 159 biome ground textures and matched micro-detail normal maps to 4096x4096 and unlocks high-density 4K terrain cache synthesis with live resolution toggles in MeitouClient. Requires MeitouClient and does not run on stock Kenshi or RE_Kenshi.

![Side by Side Comparison](media/side_by_side.png)

---

## Recommended Load Order

Enable the modules you want in this order (all four base modules work together with zero file overlap):

```text
KlsHiResTextures.mod
KlsHiResCharacters.mod
KlsHiResGapCloser.mod
KlsMeshUvFix.mod
```

If you are playing on **MeitouClient** and want the optional 4K terrain addon, place it below the base packs:

```text
KlsTerrain4K.mod
```

---

## Repository Contents

- [`media/`](media/): Public showcase imagery (`cover.jpg`, `side_by_side.png`, `swipe.gif`).
- [`tools/mesh_uv_fix/`](tools/mesh_uv_fix/): Open-source Ogre3D `.mesh` UV-stretch auditor (`audit_mesh_uv_stretch.py`) and byte-exact in-place UV/tangent repair tool (`build_mesh_uv_fix.py`).
- [`tools/release_qa/`](tools/release_qa/): Release metadata writer and multi-pack QA verifier (`prepare_public_release.py`) that checks DDS headers, full mipmap chains, `.mesh` headers, cross-pack zero-overlap, and text hygiene.
- [`terrain4k/`](terrain4k/): Open-source C# code mod (`KlsTerrain4K.dll`, MeitouClient API 4, `net11.0`) for `TimeLight True 4K Terrain [MeitouClient Only]`, including native Settings UI and live `MaterialCache` controls.

*(Note: No copyrighted Kenshi game textures or meshes are committed to this repository; large binary asset packs are distributed via Steam Workshop and release archives.)*

---

## License

Free and open source under the **GNU General Public License v3.0** (`GPL-3.0`). See [LICENSE](LICENSE).
