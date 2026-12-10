# Mesh UV Fix Tools (`KlsMeshUvFix`)

Deterministic Ogre3D `.mesh` auditing and byte-exact UV/tangent repair scripts for **TimeLight Stretched UV Mesh Fix**.

## Requirements

- Python 3.10+
- `numpy`
- A local Kenshi installation (`data/` directory containing `buildings/` and `newland/Assets/`)

## Usage

### 1. Audit Building Meshes for Stretched UVs

```bash
python audit_mesh_uv_stretch.py --kenshi-data "/path/to/Kenshi/data"
```

### 2. Build `KlsMeshUvFix`

```bash
python build_mesh_uv_fix.py --kenshi-data "/path/to/Kenshi/data" --out-dir "./out/KlsMeshUvFix"
```

Environment variable alternatives: `KENSHI_DATA_DIR`, `UVFIX_OUT_DIR`, `UVFIX_MOD_FILE`.

## Safety Invariants

1. **2D-tiling gate:** Only modifies submeshes where both `U_span > 2.0` and `V_span > 2.0` (never touches packed multi-material atlases or 1D strip atlases).
2. **Byte-exact structure:** Preserves exact file size, chunk lengths, vertex counts, LOD index buffers, and bounding boxes.
3. **Good-vertex protection:** Never alters any vertex shared with an unstretched triangle.
4. **Tangent-frame orthogonalization:** Recomputes `VES_TANGENT` and `VES_BINORMAL` via Gram-Schmidt orthogonalization against original vertex normals so normal-map lighting remains accurate.
