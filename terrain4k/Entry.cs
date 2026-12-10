using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using System.Text.Json;
using HarmonyLib;
using Meitou.Data.Ogre;
using Meitou.Game.Rendering.Terrain;
using Meitou.Modding;

namespace KlsTerrain4K
{
    public sealed class Terrain4KEntry : IMod
    {
        public void Initialize(ModContext context)
        {
            Terrain4KRuntime.Init(context);
        }
    }

    internal static class Terrain4KRuntime
    {
        public const string Version = "1.0.0";
        private const float StockCacheTexel = 0.03125f;
        private const float FineCacheTexel = 0.015625f;

        private static WeakReference<TerrainTextures> _texturesRef;

        private static FieldInfo _fLayerSize;
        private static FieldInfo _fLevelCount;
        private static FieldInfo _fDiffuseArray;
        private static FieldInfo _fNormalArray;
        private static FieldInfo _fOwner;
        private static FieldInfo _fNextFree;
        private static FieldInfo _fInFlight;
        private static FieldInfo _fNearLoading;
        private static FieldInfo _fState;
        private static FieldInfo _fPairSlot;
        private static FieldInfo _fPairDiffuse;
        private static FieldInfo _fPairNormal;
        private static MethodInfo _mAllocateArray;
        private static MethodInfo _mWriteNear;
        private static MethodInfo _mSetCapacity;
        private static MethodInfo _mReleaseCache;

        public static int TargetLayerSize = 4096;
        public static int MaxNearSlotsAt4K = 32;
        public static string CacheMode = "fine"; // "fine" | "stock" | "off"
        public static bool CacheTexelPatched = false;
        public static int CacheTexelPatchCount = 0;
        private static volatile int _cacheGen = 1;
        private static int _appliedCacheGen = 1;
        private static volatile bool _forceNearResize = false;

        public static string ConfigPath = "";
        public static string PilotDir = "";
        public static string ModTexDir = "";
        public static string LastNote = "init";
        public static int SwapsCompleted = 0;
        private static volatile Dictionary<string, string> _pilotFiles = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        public static float GetCacheTexel()
        {
            return CacheMode == "fine" ? FineCacheTexel : StockCacheTexel;
        }

        public static void RefreshPilotFiles()
        {
            var map = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            void Scan(string dir)
            {
                try
                {
                    if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir))
                    {
                        foreach (var f in Directory.EnumerateFiles(dir, "*.dds", SearchOption.AllDirectories))
                        {
                            map[Path.GetFileName(f)] = f;
                        }
                    }
                }
                catch { }
            }
            // Mod folder first, then live drop-in pilot folder (so drop-ins take precedence without restart)
            Scan(ModTexDir);
            Scan(PilotDir);
            _pilotFiles = map;
        }

        public static void Init(ModContext context)
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string cfgDir = Path.Combine(home, ".config", "meitou");
            ConfigPath = Path.Combine(cfgDir, "kls_terrain4k.cfg");
            PilotDir = Path.Combine(home, ".local", "share", "Meitou", "terrain4k_pilot");
            ModTexDir = !string.IsNullOrEmpty(context.Folder)
                ? Path.Combine(context.Folder, "newland", "land", "textures")
                : "";
            LoadConfig();
            RefreshPilotFiles();

            if (!string.IsNullOrEmpty(context.Id))
            {
                try { context.Harmony.UnpatchAll(context.Id); } catch { }
            }

            var tt = typeof(TerrainTextures);
            _fLayerSize = AccessTools.Field(tt, "_layerSize");
            _fLevelCount = AccessTools.Field(tt, "_levelCount");
            _fDiffuseArray = AccessTools.Field(tt, "_diffuseArray");
            _fNormalArray = AccessTools.Field(tt, "_normalArray");
            _fOwner = AccessTools.Field(tt, "_owner");
            _fNextFree = AccessTools.Field(tt, "_nextFree");
            _fInFlight = AccessTools.Field(tt, "_inFlight");
            _fNearLoading = AccessTools.Field(tt, "_nearLoading");
            _fState = AccessTools.Field(tt, "_state");
            _mAllocateArray = AccessTools.Method(tt, "AllocateArray");
            _mWriteNear = AccessTools.Method(tt, "WriteNear");
            var capProp = AccessTools.Property(tt, "Capacity");
            _mSetCapacity = capProp?.GetSetMethod(nonPublic: true);

            var pairType = tt.GetNestedType("Pair", BindingFlags.NonPublic | BindingFlags.Public);
            if (pairType != null)
            {
                _fPairSlot = AccessTools.Field(pairType, "Slot");
                _fPairDiffuse = AccessTools.Field(pairType, "Diffuse");
                _fPairNormal = AccessTools.Field(pairType, "Normal");
            }

            var mcType = tt.Assembly.GetType("Meitou.Game.Rendering.Terrain.MaterialCache");
            if (mcType != null)
            {
                _mReleaseCache = AccessTools.Method(mcType, "ReleaseCache");
            }

            int ok = 0, failed = 0;
            try
            {
                var createMethod = AccessTools.Method(tt, nameof(TerrainTextures.Create));
                if (createMethod != null)
                {
                    context.Harmony.Patch(
                        createMethod,
                        prefix: new HarmonyMethod(typeof(Terrain4KRuntime), nameof(CreatePrefix)),
                        postfix: new HarmonyMethod(typeof(Terrain4KRuntime), nameof(CreatePostfix)));
                    ok++;
                }
            }
            catch (Exception e) { failed++; Console.Error.WriteLine("mod       kls-terrain-4k: Create patch failed: " + e.Message); }

            try
            {
                var updateMethod = AccessTools.Method(tt, nameof(TerrainTextures.Update));
                if (updateMethod != null)
                {
                    context.Harmony.Patch(
                        updateMethod,
                        prefix: new HarmonyMethod(typeof(Terrain4KRuntime), nameof(UpdatePrefix)));
                    ok++;
                }
            }
            catch (Exception e) { failed++; Console.Error.WriteLine("mod       kls-terrain-4k: Update patch failed: " + e.Message); }

            try
            {
                var nearLimitMethod = AccessTools.Method(tt, "NearSlotLimit");
                if (nearLimitMethod != null)
                {
                    context.Harmony.Patch(
                        nearLimitMethod,
                        postfix: new HarmonyMethod(typeof(Terrain4KRuntime), nameof(NearSlotLimitPostfix)));
                    ok++;
                }
            }
            catch (Exception e) { failed++; Console.Error.WriteLine("mod       kls-terrain-4k: NearSlotLimit patch failed: " + e.Message); }

            try
            {
                var findMethod = AccessTools.Method(typeof(AssetLocator), nameof(AssetLocator.Find), new[] { typeof(string), typeof(string).MakeByRefType() });
                if (findMethod != null)
                {
                    context.Harmony.Patch(
                        findMethod,
                        prefix: new HarmonyMethod(typeof(Terrain4KRuntime), nameof(AssetFindPrefix)));
                    ok++;
                }
            }
            catch (Exception e) { failed++; Console.Error.WriteLine("mod       kls-terrain-4k: AssetLocator.Find patch failed: " + e.Message); }

            // Patch MaterialCache methods so Fine (0.015625) vs Stock (0.03125) CacheTexel toggles cleanly live!
            if (mcType != null)
            {
                try
                {
                    var transpiler = new HarmonyMethod(typeof(Terrain4KRuntime), nameof(CacheTexelTranspiler));
                    int patchedMethods = 0;
                    foreach (var mname in new[] { "Centre", "BakeLevel", "Apply" })
                    {
                        var m = AccessTools.Method(mcType, mname);
                        if (m != null)
                        {
                            context.Harmony.Patch(m, transpiler: transpiler);
                            patchedMethods++;
                        }
                    }
                    var rec = AccessTools.Method(mcType, "Record");
                    if (rec != null)
                    {
                        context.Harmony.Patch(rec, prefix: new HarmonyMethod(typeof(Terrain4KRuntime), nameof(MaterialCacheRecordPrefix)));
                    }
                    CacheTexelPatched = patchedMethods >= 2 && CacheTexelPatchCount >= 2;
                    ok++;
                }
                catch (Exception e)
                {
                    failed++;
                    Console.Error.WriteLine("mod       kls-terrain-4k: MaterialCache transpiler failed: " + e.Message);
                }
            }

            // Register official API 4 dev console command
            try
            {
                context.AddConsoleCommand(
                    "terrain4k",
                    "terrain4k [status|biomes|slots|size 2048|4096|cache fine|stock|off|maxslots 24|32|40|rescan]",
                    "TimeLight True 4K Terrain: live-swap near terrain arrays (2048/4096), toggle Fine 2x MaterialCache, and inspect active slots.",
                    ctx =>
                    {
                        var (_, text) = RunCommand(ctx.Arguments);
                        return text;
                    });
            }
            catch (Exception e) { context.LogError("console command registration failed: " + e.Message); }

            // Register native Settings > Mods UI panel (API 4)
            try
            {
                Terrain4KOptions.Start(context);
            }
            catch (Exception e)
            {
                context.LogError("Settings UI init failed: " + e.Message);
            }

            ApplyCacheModeRuntime();
            context.Log($"v{Version} ready ({ok} patches ok, {failed} failed; targetLayerSize={TargetLayerSize}, cacheMode={CacheMode}, texelPatched={CacheTexelPatched}({CacheTexelPatchCount}), pilotFiles={_pilotFiles.Count}; console: terrain4k)");
        }

        public static IEnumerable<CodeInstruction> CacheTexelTranspiler(IEnumerable<CodeInstruction> instructions)
        {
            var getter = AccessTools.Method(typeof(Terrain4KRuntime), nameof(GetCacheTexel));
            foreach (var inst in instructions)
            {
                if (inst.opcode == OpCodes.Ldc_R4 && inst.operand is float f && MathF.Abs(f - StockCacheTexel) < 1e-6f)
                {
                    CacheTexelPatchCount++;
                    yield return new CodeInstruction(OpCodes.Call, getter);
                }
                else
                {
                    yield return inst;
                }
            }
        }

        public static void MaterialCacheRecordPrefix(object __instance)
        {
            if (__instance == null || _mReleaseCache == null) return;
            int g = _cacheGen;
            if (g != _appliedCacheGen)
            {
                _appliedCacheGen = g;
                try { _mReleaseCache.Invoke(__instance, null); } catch { }
            }
        }

        public static void LoadConfig()
        {
            try
            {
                if (!File.Exists(ConfigPath)) return;
                foreach (var raw in File.ReadAllLines(ConfigPath))
                {
                    var line = raw.Trim();
                    if (line.Length == 0 || line.StartsWith("#")) continue;
                    int eq = line.IndexOf('=');
                    if (eq <= 0) continue;
                    string k = line.Substring(0, eq).Trim().ToLowerInvariant();
                    string v = line.Substring(eq + 1).Trim().ToLowerInvariant();
                    if (k == "layersize" && int.TryParse(v, out int sz) && (sz == 512 || sz == 1024 || sz == 2048 || sz == 4096))
                        TargetLayerSize = sz;
                    else if (k == "cachemode" && (v == "fine" || v == "stock" || v == "off"))
                        CacheMode = v;
                    else if (k == "disablematerialcache" && (v == "1" || v == "true" || v == "on"))
                        CacheMode = "off";
                    else if (k == "maxnearslots4k" && int.TryParse(v, out int slots) && slots >= 16 && slots <= 64)
                        MaxNearSlotsAt4K = slots;
                }
            }
            catch (Exception e)
            {
                Console.Error.WriteLine("mod       kls-terrain-4k: config read failed: " + e.Message);
            }
        }

        public static bool SaveConfig(out string err)
        {
            err = "";
            try
            {
                string dir = Path.GetDirectoryName(ConfigPath);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                File.WriteAllText(ConfigPath, $"layerSize={TargetLayerSize}\ncacheMode={CacheMode}\nmaxNearSlots4k={MaxNearSlotsAt4K}\n");
                return true;
            }
            catch (Exception e)
            {
                err = e.Message;
                return false;
            }
        }

        public static void ApplyCacheModeRuntime()
        {
            try { TerrainMaterialCache.Enabled = CacheMode != "off"; } catch { }
            _cacheGen++;
        }

        public static void SetLayerSize(int sz, bool save, bool syncUi)
        {
            RefreshPilotFiles();
            TargetLayerSize = sz;
            if (save) SaveConfig(out _);
            if (syncUi) Terrain4KOptions.SyncFromRuntime();
        }

        public static void SetCacheMode(string mode, bool save, bool syncUi)
        {
            mode = (mode ?? "").Trim().ToLowerInvariant();
            if (mode == "on") mode = "stock";
            if (mode != "fine" && mode != "stock" && mode != "off") return;
            CacheMode = mode;
            ApplyCacheModeRuntime();
            if (save) SaveConfig(out _);
            if (syncUi) Terrain4KOptions.SyncFromRuntime();
        }

        public static void SetMaxNearSlots(int cap, bool save, bool syncUi)
        {
            MaxNearSlotsAt4K = Math.Clamp(cap, 16, 64);
            _forceNearResize = true;
            if (save) SaveConfig(out _);
            if (syncUi) Terrain4KOptions.SyncFromRuntime();
        }

        public static bool AssetFindPrefix(string name, out string how, ref string __result)
        {
            how = "";
            if (TargetLayerSize >= 4096 && !string.IsNullOrEmpty(name))
            {
                var map = _pilotFiles;
                if (map.Count > 0)
                {
                    string bare = Path.GetFileName(name.Replace('\\', '/'));
                    if (map.TryGetValue(bare, out string hit) && File.Exists(hit))
                    {
                        how = "kls-terrain-4k";
                        __result = hit;
                        return false;
                    }
                }
            }
            return true;
        }

        public static void CreatePrefix(ref int layerSize)
        {
            if (TargetLayerSize >= 512 && (TargetLayerSize & (TargetLayerSize - 1)) == 0)
            {
                Console.WriteLine($"mod       kls-terrain-4k: TerrainTextures.Create layerSize {layerSize} -> {TargetLayerSize}");
                layerSize = TargetLayerSize;
            }
        }

        public static void CreatePostfix(TerrainTextures __result)
        {
            if (__result != null) _texturesRef = new WeakReference<TerrainTextures>(__result);
        }

        public static void NearSlotLimitPostfix(TerrainTextures __instance, ref int __result)
        {
            if (__instance == null || _fLayerSize == null) return;
            int cur = (int)_fLayerSize.GetValue(__instance);
            if (cur >= 4096 && __result > MaxNearSlotsAt4K)
            {
                __result = MaxNearSlotsAt4K;
            }
        }

        public static void UpdatePrefix(TerrainTextures __instance)
        {
            if (__instance == null) return;
            if (_texturesRef == null || !_texturesRef.TryGetTarget(out var curRef) || !ReferenceEquals(curRef, __instance))
            {
                _texturesRef = new WeakReference<TerrainTextures>(__instance);
            }

            if (!__instance.HasBiomes || _fLayerSize == null || _fLevelCount == null || _fDiffuseArray == null || _fNormalArray == null) return;

            int curSize = (int)_fLayerSize.GetValue(__instance);
            bool wantCapChange = _forceNearResize && curSize >= 4096 && __instance.Capacity != Math.Min(__instance.TotalPairs, MaxNearSlotsAt4K);
            if (curSize == TargetLayerSize && !wantCapChange) return;

            int inFlight = _fInFlight != null ? (int)_fInFlight.GetValue(__instance) : 0;
            int nearLoading = _fNearLoading != null ? (int)_fNearLoading.GetValue(__instance) : 0;
            if (inFlight > 0 || nearLoading > 0) return;

            var oldDiff = _fDiffuseArray.GetValue(__instance) as IDisposable;
            var oldNorm = _fNormalArray.GetValue(__instance) as IDisposable;
            if (oldDiff == null || oldNorm == null) return;

            _forceNearResize = false;
            try
            {
                int newSize = TargetLayerSize;
                int newLevels = (int)Math.Log2(newSize) + 1;
                int newCap = newSize >= 4096
                    ? Math.Min(__instance.TotalPairs, MaxNearSlotsAt4K)
                    : Math.Min(__instance.TotalPairs, Math.Max(__instance.Capacity, 32));
                if (newCap < 16) newCap = Math.Min(__instance.TotalPairs, 32);

                var sw = Stopwatch.StartNew();
                var newDiff = _mAllocateArray.Invoke(__instance, new object[] { true, newCap, newSize, newLevels, "terrain textures diffuse", false }) as IDisposable;
                var newNorm = _mAllocateArray.Invoke(__instance, new object[] { false, newCap, newSize, newLevels, "terrain textures normal", true }) as IDisposable;
                if (newDiff == null || newNorm == null)
                {
                    newDiff?.Dispose();
                    newNorm?.Dispose();
                    LastNote = $"allocation failed for {newSize}^2 ({newCap} slots)";
                    TargetLayerSize = curSize;
                    Console.Error.WriteLine("mod       kls-terrain-4k: " + LastNote);
                    return;
                }

                _fLayerSize.SetValue(__instance, newSize);
                _fLevelCount.SetValue(__instance, newLevels);
                _fDiffuseArray.SetValue(__instance, newDiff);
                _fNormalArray.SetValue(__instance, newNorm);
                if (_mSetCapacity != null && newCap != __instance.Capacity)
                    _mSetCapacity.Invoke(__instance, new object[] { newCap });

                __instance.Gpu.DeferDelete(() =>
                {
                    oldDiff.Dispose();
                    oldNorm.Dispose();
                });

                if (_fOwner?.GetValue(__instance) is Array oldOwner)
                {
                    foreach (var p in oldOwner)
                    {
                        if (p != null && _fPairSlot != null) _fPairSlot.SetValue(p, -1);
                    }
                    var elemType = oldOwner.GetType().GetElementType();
                    _fOwner.SetValue(__instance, Array.CreateInstance(elemType, newCap));
                }
                _fNextFree?.SetValue(__instance, 0);

                if (_fState?.GetValue(__instance) is Array states && _mWriteNear != null)
                {
                    for (int b = 0; b < states.Length; b++)
                        _mWriteNear.Invoke(__instance, new object[] { b });
                }

                SwapsCompleted++;
                long mb = __instance.ArrayBytes >> 20;
                LastNote = $"swapped near {curSize}^2 -> {newSize}^2 ({newCap} slots, total arrays {mb} MB in {sw.ElapsedMilliseconds} ms)";
                Console.WriteLine("mod       kls-terrain-4k: " + LastNote);
            }
            catch (Exception e)
            {
                LastNote = "swap error: " + e.GetType().Name + ": " + e.Message;
                TargetLayerSize = curSize;
                Console.Error.WriteLine("mod       kls-terrain-4k: " + LastNote);
            }
        }

        private static bool GetMaterialCacheEnabled()
        {
            try { return TerrainMaterialCache.Enabled; } catch { return false; }
        }

        private static (bool Ok, string Text) RunCommand(IReadOnlyList<string> args)
        {
            args ??= Array.Empty<string>();
            string cmd = args.Count > 0 ? args[0].ToLowerInvariant() : "status";
            TerrainTextures tex = null;
            _texturesRef?.TryGetTarget(out tex);

            if (cmd == "status")
            {
                int curLayerSize = (tex != null && _fLayerSize != null) ? (int)_fLayerSize.GetValue(tex) : 0;
                int inFlight = (tex != null && _fInFlight != null) ? (int)_fInFlight.GetValue(tex) : 0;
                int nearLoading = (tex != null && _fNearLoading != null) ? (int)_fNearLoading.GetValue(tex) : 0;
                int usedSlots = 0;
                int fourKHit = 0;
                if (tex != null && _fOwner?.GetValue(tex) is Array owners)
                {
                    var map = _pilotFiles;
                    foreach (var p in owners)
                    {
                        if (p == null) continue;
                        usedSlots++;
                        string d = _fPairDiffuse?.GetValue(p) as string;
                        if (!string.IsNullOrEmpty(d) && map.ContainsKey(Path.GetFileName(d.Replace('\\', '/'))))
                            fourKHit++;
                    }
                }

                var payload = new
                {
                    version = Version,
                    targetLayerSize = TargetLayerSize,
                    layerSize = curLayerSize,
                    farSize = tex?.FarSize ?? 0,
                    nearCapacity = tex?.Capacity ?? 0,
                    nearUsed = usedSlots,
                    near4kMatched = fourKHit,
                    maxNearSlots4k = MaxNearSlotsAt4K,
                    farSlots = tex?.FarSlots ?? 0,
                    arrayMB = tex != null ? (tex.ArrayBytes >> 20) : 0,
                    inFlight,
                    nearLoading,
                    idle = tex?.Idle ?? false,
                    swaps = SwapsCompleted,
                    cacheMode = CacheMode,
                    cacheTexel = GetCacheTexel(),
                    cacheTexelPatched = CacheTexelPatched,
                    materialCacheAvailable = true,
                    materialCacheEnabled = GetMaterialCacheEnabled(),
                    pilotDir = PilotDir,
                    pilotFilesCount = _pilotFiles.Count,
                    note = LastNote
                };
                return (true, JsonSerializer.Serialize(payload));
            }
            if (cmd == "rescan")
            {
                RefreshPilotFiles();
                // Trigger a reload of near slots if already at 4096 so newly dropped 4K files take effect immediately
                if (TargetLayerSize >= 4096) _forceNearResize = true;
                return (true, $"terrain4k rescanned: {_pilotFiles.Count} 4K DDS files available");
            }
            if (cmd == "slots")
            {
                var list = new List<object>();
                var map = _pilotFiles;
                if (tex != null && _fOwner?.GetValue(tex) is Array owners)
                {
                    for (int i = 0; i < owners.Length; i++)
                    {
                        var p = owners.GetValue(i);
                        if (p == null) continue;
                        string d = _fPairDiffuse?.GetValue(p) as string;
                        string n = _fPairNormal?.GetValue(p) as string;
                        string db = string.IsNullOrEmpty(d) ? null : Path.GetFileName(d.Replace('\\', '/'));
                        string nb = string.IsNullOrEmpty(n) ? null : Path.GetFileName(n.Replace('\\', '/'));
                        list.Add(new
                        {
                            slot = i,
                            diffuse = db,
                            normal = nb,
                            has4k = db != null && map.ContainsKey(db)
                        });
                    }
                }
                return (true, JsonSerializer.Serialize(new { nearUsed = list.Count, slots = list }));
            }
            if (cmd == "biomes")
            {
                var biomesList = new List<object>();
                if (tex != null)
                {
                    foreach (var b in tex.Resident)
                    {
                        var layers = new List<object>();
                        for (int i = 0; i < 6; i++)
                        {
                            string d = b.Diffuse != null && i < b.Diffuse.Length ? b.Diffuse[i] : null;
                            string n = b.Normal != null && i < b.Normal.Length ? b.Normal[i] : null;
                            layers.Add(new
                            {
                                idx = i,
                                diffuse = string.IsNullOrEmpty(d) ? null : Path.GetFileName(d.Replace('\\', '/')),
                                normal = string.IsNullOrEmpty(n) ? null : Path.GetFileName(n.Replace('\\', '/'))
                            });
                        }
                        biomesList.Add(new { name = b.Name, index = b.Index, layers });
                    }
                }
                return (true, JsonSerializer.Serialize(new { residentCount = biomesList.Count, residentBiomes = biomesList }));
            }
            if (cmd == "cache" && args.Count >= 2)
            {
                string v = args[1].ToLowerInvariant();
                if (v == "fine" || v == "stock" || v == "off" || v == "on")
                {
                    SetCacheMode(v, save: true, syncUi: true);
                    return (true, $"terrain4k cacheMode={CacheMode} (texel={GetCacheTexel()}, enabled={GetMaterialCacheEnabled()})");
                }
                return (false, "usage: terrain4k cache fine|stock|off");
            }
            if (cmd == "size" && args.Count >= 2)
            {
                if (int.TryParse(args[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out int sz)
                    && (sz == 512 || sz == 1024 || sz == 2048 || sz == 4096))
                {
                    SetLayerSize(sz, save: true, syncUi: true);
                    return (true, $"terrain4k targetLayerSize={sz} queued (4kFiles={_pilotFiles.Count}; live swap on next idle frame)");
                }
                return (false, "usage: terrain4k size 2048|4096");
            }
            if (cmd == "maxslots" && args.Count >= 2)
            {
                if (int.TryParse(args[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out int cap) && cap >= 16 && cap <= 64)
                {
                    SetMaxNearSlots(cap, save: true, syncUi: true);
                    return (true, $"terrain4k maxNearSlots4k={MaxNearSlotsAt4K} saved");
                }
                return (false, "usage: terrain4k maxslots 24|32|40");
            }
            return (false, "usage: terrain4k [status|biomes|slots|size 2048|4096|cache fine|stock|off|maxslots 24|32|40|rescan]");
        }
    }
}
