using System;
using System.Globalization;
using Meitou.Modding;

namespace KlsTerrain4K
{
    public sealed class Terrain4KSettings
    {
        [Setting("Near terrain resolution",
            Hint = "4096 uses true 4K ground and cliff textures (+0.85 GB VRAM); 2048 restores standard near terrain arrays live.",
            Options = new[] { "2048", "4096" })]
        public string LayerSize { get; set; } = "4096";

        [Setting("MaterialCache sharpness",
            Hint = "fine: 2x sharper cache grid (64 px/u, best FPS + sharp 4K); stock: Meitou default (32 px/u); off: native 4K bypass (saves ~240 MB VRAM, heavier GPU).",
            Options = new[] { "fine", "stock", "off" })]
        public string CacheMode { get; set; } = "fine";

        [Setting("Max 4K near slots",
            Hint = "Caps how many 4096x4096 terrain pairs stay resident in VRAM at once (32 = ~1.6 GB arrays, 24 = ~1.2 GB, 40 = ~2.0 GB).",
            Options = new[] { "24", "32", "40" })]
        public string MaxNearSlots4K { get; set; } = "32";
    }

    internal static class Terrain4KOptions
    {
        private static Terrain4KSettings _settings;
        private static ModSettingsGroup _group;
        private static bool _syncing;

        public static void Start(ModContext context)
        {
            _settings = new Terrain4KSettings();
            _group = context.AddSettings(_settings);

            _syncing = true;
            try
            {
                foreach (var s in _group.Settings)
                {
                    if (s.IsDefault) SyncPropertyFromRuntime(s.Key);
                }
            }
            finally
            {
                _syncing = false;
            }

            foreach (var s in _group.Settings)
            {
                if (!s.IsDefault) OnChanged(s.Key);
            }
            _group.Changed += s => OnChanged(s.Key);
        }

        public static void SyncFromRuntime()
        {
            if (_settings == null || _group == null || _syncing) return;
            _syncing = true;
            try
            {
                _settings.LayerSize = Terrain4KRuntime.TargetLayerSize.ToString(CultureInfo.InvariantCulture);
                _settings.CacheMode = Terrain4KRuntime.CacheMode;
                _settings.MaxNearSlots4K = Terrain4KRuntime.MaxNearSlotsAt4K.ToString(CultureInfo.InvariantCulture);
            }
            finally
            {
                _syncing = false;
            }
        }

        private static void SyncPropertyFromRuntime(string key)
        {
            if (_settings == null) return;
            switch (key)
            {
                case nameof(Terrain4KSettings.LayerSize):
                    _settings.LayerSize = Terrain4KRuntime.TargetLayerSize.ToString(CultureInfo.InvariantCulture);
                    break;
                case nameof(Terrain4KSettings.CacheMode):
                    _settings.CacheMode = Terrain4KRuntime.CacheMode;
                    break;
                case nameof(Terrain4KSettings.MaxNearSlots4K):
                    _settings.MaxNearSlots4K = Terrain4KRuntime.MaxNearSlotsAt4K.ToString(CultureInfo.InvariantCulture);
                    break;
            }
        }

        private static void OnChanged(string key)
        {
            if (_settings == null || _syncing) return;
            switch (key)
            {
                case nameof(Terrain4KSettings.LayerSize):
                    if (int.TryParse(_settings.LayerSize, NumberStyles.Integer, CultureInfo.InvariantCulture, out int sz) && (sz == 2048 || sz == 4096))
                    {
                        Terrain4KRuntime.SetLayerSize(sz, save: true, syncUi: false);
                    }
                    break;
                case nameof(Terrain4KSettings.CacheMode):
                    Terrain4KRuntime.SetCacheMode(_settings.CacheMode, save: true, syncUi: false);
                    break;
                case nameof(Terrain4KSettings.MaxNearSlots4K):
                    if (int.TryParse(_settings.MaxNearSlots4K, NumberStyles.Integer, CultureInfo.InvariantCulture, out int cap) && (cap == 24 || cap == 32 || cap == 40))
                    {
                        Terrain4KRuntime.SetMaxNearSlots(cap, save: true, syncUi: false);
                    }
                    break;
            }
        }
    }
}
