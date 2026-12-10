# TimeLight True 4K Terrain (`KlsTerrain4K`) [MeitouClient Only]

C# code mod (`net11.0`, MeitouClient API 4) that unlocks 4096x4096 near terrain texture arrays, live resolution switching, and Fine 2x `MaterialCache` texel density in [MeitouClient](https://github.com/VlcekM/MeitouClient).

## Overview

- **Target Engine:** MeitouClient Only (`>=0.27.0 <0.28.0`; does not work in stock Kenshi or RE_Kenshi).
- **Package Size:** 299 files (295 DDS textures), 4.833 GB (4,949.4 MB).
- **In-Game Controls:**
  - Native **Settings > Mods** panel (`Near terrain resolution`, `MaterialCache sharpness`, `Max 4K near slots`).
  - Dev console command (`terrain4k [status|biomes|slots|size 2048|4096|cache fine|stock|off|maxslots 24|32|40|rescan]`).
- **Bug Reports:** https://discord.gg/uz6HxCxSWx

## Files

- [`Entry.cs`](Entry.cs): `IMod` entry point, runtime Harmony patches for `TerrainTextures` / `MaterialCache` / `AssetLocator`, config persistence, and API 4 console command.
- [`Settings.cs`](Settings.cs): Native MeitouClient API 4 `Settings > Mods` options group (`Terrain4KSettings` / `Terrain4KOptions`).
- [`KlsTerrain4K.csproj`](KlsTerrain4K.csproj): `net11.0` build project targeting local MeitouClient references without bundling game assemblies.
- [`meitou.json`](meitou.json): MeitouClient code-mod manifest (`apiVersion: 4`).

## Building from Source

Requires the .NET SDK supporting `net11.0` and a local MeitouClient installation:

```bash
dotnet build -c Release -p:GameDir=/path/to/MeitouClient
```

If your .NET BCL reference assemblies (`System.Private.CoreLib.dll`, `System.Runtime.dll`, etc.) live in a separate directory from `MeitouClient.dll`, pass `-p:BclDir=/path/to/bcl` as well.

By default, the build outputs the mod folder (`KlsTerrain4K.dll` and `meitou.json`) to `terrain4k/out/KlsTerrain4K/`. Override with `-p:PackageDir=/path/to/Kenshi/mods/KlsTerrain4K/`.

## License

Free and open source under the **GNU General Public License v3.0** (`GPL-3.0`). See [../LICENSE](../LICENSE).
