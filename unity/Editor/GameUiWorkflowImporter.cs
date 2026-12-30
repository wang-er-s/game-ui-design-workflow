using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using TMPro;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace GameUiWorkflow
{
    public class GameUiWorkflowImporter : EditorWindow
    {
        [Serializable]
        private class UnitySpriteEntry
        {
            public string name;
            public string texture;
            public float[] rect;
            public float[] pivot;
            public float[] border;
            public float pixelsPerUnit = 100f;
        }

        [Serializable]
        private class TopLeftRect
        {
            public float x, y, width, height;
        }

        [Serializable]
        private class AnchorSpec
        {
            public string preset;
            public float[] min;
            public float[] max;
            public float[] pivot;
        }

        [Serializable]
        private class GroupSpec
        {
            public string id;
            public string name;
            public int zIndex = -1;
            public string parent;
            public float x, y, width, height;
            public JToken anchor;
        }

        [Serializable]
        private class UnityPlacementEntry
        {
            public string id;
            public int zIndex;
            public string parent;
            public string texture;
            public TopLeftRect topLeft;
            public AnchorSpec anchor;
            public float anchoredX;
            public float anchoredY;
            public float[] sizeDelta;
            public float[] offsetMin;
            public float[] offsetMax;
        }

        [Serializable]
        private class UnityPageData
        {
            public string spriteMode;
            public UnitySpriteEntry[] sprites;
            public UnityPlacementEntry[] placements;
            public GroupSpec[] groups;
        }

        [Serializable]
        private class SliceSpec
        {
            public string type;
            public float[] margins;
            public float[] margins_ratio;
            public float border_scale;
        }

        [Serializable]
        private class LayoutLayerSpec
        {
            public int zIndex;
            public string id;
            public string parent;
            public JToken anchor;
            public string file;
            public string hires_file;
            public string shared_ref;
            public SliceSpec slice;
            public float x, y, width, height;
        }

        [Serializable]
        private class LayoutTextSpec
        {
            public string id;
            public string parent;
            public JToken anchor;
            public string text;
            public float? x;
            public float? y;
            public float? centerX;
            public float? centerY;
            public float? fontSize;
            public float? font_size;
            public string fontWeight;
            public string font_weight;
            public string color;
            public string fill;
            public string strokeColor;
            public string stroke_color;
            public string stroke;
            public float? strokeWidth;
            public float? stroke_width;
            public string align;
            public int? zIndex;
            public string font;
            public float? letterSpacing;
        }

        [Serializable]
        private class BitmapFontManifestEntry
        {
            public string fnt;
            public string texture;
            public string tpJson;
        }

        [Serializable]
        private class PageLayoutSpec
        {
            public int schema_version;
            public string screen_id;
            public CanvasSpec canvas;
            public GroupSpec[] groups;
            public LayoutLayerSpec[] layers;
            public LayoutTextSpec[] texts;
        }

        [Serializable]
        private class CanvasSpec
        {
            public float width;
            public float height;
        }

        private class ResolvedPage
        {
            public string PageId;
            public string PrefabName;
            public float CanvasWidth;
            public float CanvasHeight;
            public UnitySpriteEntry[] Sprites;
            public UnityPlacementEntry[] Placements;
            public GroupSpec[] Groups = Array.Empty<GroupSpec>();
            public Dictionary<string, LayoutLayerSpec> LayerMeta = new Dictionary<string, LayoutLayerSpec>(StringComparer.Ordinal);
            public LayoutTextSpec[] Texts = Array.Empty<LayoutTextSpec>();
        }

        private class SpriteRequest
        {
            public string Key;
            public string SourceFullPath;
            public string TargetAssetPath;
            public Vector4 Border;
            public float PixelsPerUnit;
            public bool IsSharedHires;
        }

        [SerializeField] private string manifestPath = "";
        [SerializeField] private string outputRoot = "Assets/Res/UI";
        [SerializeField] private bool reuseSharedSprites;
        [SerializeField] private bool addStandaloneCanvas;
        [SerializeField] private TMP_FontAsset fontOverride;
        [SerializeField] private string[] detectedPages = Array.Empty<string>();
        [SerializeField] private GameObject[] importedPrefabs = Array.Empty<GameObject>();

        private string statusMessage;
        private MessageType statusType = MessageType.Info;
        private Vector2 scrollPos;
        private Vector2 pageListScroll;

        private static Type s_ImageType;
        private static Type s_TextType;
        private static Type s_ButtonType;
        private static bool s_ComponentTypesResolved;

        [MenuItem("Tools/Game UI Workflow/Import Unity JSON...")]
        public static void Open() => GetWindow<GameUiWorkflowImporter>("Game UI → Unity");

        private void OnGUI()
        {
            minSize = new Vector2(520, 440);
            using (new EditorGUILayout.HorizontalScope())
            {
                GUILayout.Space(12);
                using (new EditorGUILayout.VerticalScope())
                {
                    EditorGUILayout.Space(12);
                    using (var scroll = new EditorGUILayout.ScrollViewScope(scrollPos))
                    {
                        scrollPos = scroll.scrollPosition;

                        EditorGUILayout.LabelField("导入来源（export_engine_manifest.py 导出的 Unity JSON）", EditorStyles.boldLabel);
                        var selected = PathField("Unity JSON", manifestPath, false);
                        if (selected != manifestPath) SetManifest(selected);

                        if (string.IsNullOrWhiteSpace(manifestPath))
                        {
                            EditorGUILayout.HelpBox(
                                "拖入 exports/unity/<project>.json 或包含该清单的导出目录。\n支持单页与多页 v3 Unity 清单，自动写入九宫格 spriteBorder 并生成 UGUI Prefab。",
                                MessageType.None);
                        }

                        EditorGUILayout.Space(12);
                        EditorGUILayout.LabelField("导入目标与选项", EditorStyles.boldLabel);
                        var nextOut = PathField("输出目录", outputRoot, true);
                        if (nextOut != outputRoot)
                        {
                            outputRoot = nextOut;
                            statusMessage = null;
                            try { outputRoot = ValidateOutput(outputRoot); }
                            catch (Exception ex) { statusMessage = ex.Message; statusType = MessageType.Error; }
                        }

                        reuseSharedSprites = EditorGUILayout.ToggleLeft(
                            "跨页复用 assets/shared/layers 高清九宫格图（写入 Common/Sprites）",
                            reuseSharedSprites);
                        addStandaloneCanvas = EditorGUILayout.ToggleLeft(
                            "根节点附加独立 Canvas / CanvasScaler（默认关闭，生成全屏拉伸 RectTransform 适配 UIRoot）",
                            addStandaloneCanvas);
                        fontOverride = (TMP_FontAsset)EditorGUILayout.ObjectField(
                            new GUIContent("文字字体（可选）", "留空自动使用 TMP 默认字体或工程内 Harmony SDF"),
                            fontOverride,
                            typeof(TMP_FontAsset),
                            false);

                        if (detectedPages.Length > 0)
                        {
                            EditorGUILayout.Space(8);
                            using (new EditorGUILayout.HorizontalScope())
                            {
                                EditorGUILayout.LabelField($"待生成 Prefab（{detectedPages.Length} 页）", EditorStyles.boldLabel);
                                if (GUILayout.Button("刷新", GUILayout.Width(56))) SetManifest(manifestPath);
                            }
                            using (var list = new EditorGUILayout.ScrollViewScope(pageListScroll, GUILayout.Height(160)))
                            {
                                pageListScroll = list.scrollPosition;
                                foreach (var page in detectedPages)
                                    EditorGUILayout.LabelField("• " + page, GUILayout.Height(18));
                            }
                        }

                        if (!string.IsNullOrEmpty(statusMessage))
                        {
                            EditorGUILayout.Space(10);
                            EditorGUILayout.HelpBox(statusMessage, statusType);
                        }

                        if (importedPrefabs.Length > 0)
                        {
                            EditorGUILayout.Space(10);
                            EditorGUILayout.LabelField($"生成结果（{importedPrefabs.Length} 个 Prefab）", EditorStyles.boldLabel);
                            foreach (var prefab in importedPrefabs)
                                EditorGUILayout.ObjectField(prefab, typeof(GameObject), false);
                        }
                    }

                    EditorGUILayout.Space(8);
                    bool ready = detectedPages.Length > 0
                        && File.Exists(manifestPath)
                        && !EditorApplication.isCompiling
                        && !EditorApplication.isPlayingOrWillChangePlaymode;
                    try { ValidateOutput(outputRoot); } catch { ready = false; }

                    string btnLabel = EditorApplication.isCompiling ? "Unity 正在编译…"
                        : EditorApplication.isPlayingOrWillChangePlaymode ? "退出 Play Mode 后导入"
                        : detectedPages.Length > 0 ? $"导入并生成 {detectedPages.Length} 个 Prefab"
                        : "选择 Unity JSON 后导入";

                    using (new EditorGUI.DisabledScope(!ready))
                    {
                        if (GUILayout.Button(btnLabel, GUILayout.Height(36)))
                            RunGuiImport();
                    }
                    EditorGUILayout.Space(12);
                }
                GUILayout.Space(12);
            }

            HandleDragAndDrop();
        }

        private void HandleDragAndDrop()
        {
            var evt = Event.current;
            if ((evt.type != EventType.DragUpdated && evt.type != EventType.DragPerform) || DragAndDrop.paths.Length == 0)
                return;

            var path = DragAndDrop.paths[0];
            bool ok = Directory.Exists(path)
                || (File.Exists(path) && Path.GetExtension(path).Equals(".json", StringComparison.OrdinalIgnoreCase));
            if (!ok) return;

            DragAndDrop.visualMode = DragAndDropVisualMode.Copy;
            if (evt.type == EventType.DragPerform)
            {
                DragAndDrop.AcceptDrag();
                SetManifest(path);
                GUI.FocusControl(null);
            }
            evt.Use();
        }

        private static string PathField(string label, string value, bool directory)
        {
            using (new EditorGUILayout.HorizontalScope())
            {
                EditorGUILayout.LabelField(new GUIContent(label, value), GUILayout.Width(84));
                value = EditorGUILayout.DelayedTextField(value);
                if (GUILayout.Button("浏览…", GUILayout.Width(64)))
                {
                    var initial = string.IsNullOrEmpty(value) ? Application.dataPath
                        : Directory.Exists(value) ? value : Path.GetDirectoryName(value);
                    var picked = directory
                        ? EditorUtility.OpenFolderPanel(label, initial, "")
                        : EditorUtility.OpenFilePanel(label, initial, "json");
                    if (!string.IsNullOrEmpty(picked)) value = picked;
                }
            }
            return value;
        }

        private void SetManifest(string inputPath)
        {
            statusMessage = null;
            importedPrefabs = Array.Empty<GameObject>();
            detectedPages = Array.Empty<string>();
            manifestPath = inputPath ?? "";
            if (string.IsNullOrWhiteSpace(manifestPath)) return;

            try
            {
                var resolved = ResolveManifestFile(manifestPath);
                manifestPath = resolved;
                var pages = LoadManifestPages(resolved, out _);
                detectedPages = pages.Select(p => $"{p.PageId} → {p.PrefabName}.prefab ({p.Placements.Length} layers, {p.Texts.Length} texts)").ToArray();
            }
            catch (Exception ex)
            {
                statusMessage = ex.Message;
                statusType = MessageType.Error;
            }
        }

        private void RunGuiImport()
        {
            statusMessage = null;
            importedPrefabs = Array.Empty<GameObject>();
            try
            {
                var paths = Import(manifestPath, outputRoot, reuseSharedSprites, fontOverride, addStandaloneCanvas);
                importedPrefabs = paths.Select(AssetDatabase.LoadAssetAtPath<GameObject>).Where(p => p != null).ToArray();
                if (importedPrefabs.Length > 0) EditorGUIUtility.PingObject(importedPrefabs[0]);
                statusMessage = $"导入完成：已生成 {importedPrefabs.Length} 个 Prefab 至 {outputRoot}。";
                statusType = MessageType.Info;
            }
            catch (Exception ex)
            {
                statusMessage = ex.Message;
                statusType = MessageType.Error;
                Debug.LogException(ex);
            }
        }

        /// <summary>
        /// Batchmode CLI entry point:
        /// Unity -batchmode -quit -projectPath &lt;proj&gt; -executeMethod GameUiWorkflow.GameUiWorkflowImporter.ImportFromCommandLine
        ///   -manifest &lt;path/to/unity.json&gt; -output Assets/Res/UI/Dormitory [-shared] [-font Assets/Res/Font/Harmony\ SDF.asset]
        /// </summary>
        public static void ImportFromCommandLine()
        {
            var args = Environment.GetCommandLineArgs();
            string manifest = GetArg(args, "-manifest");
            string output = GetArg(args, "-output") ?? "Assets/Res/UI";
            bool shared = args.Any(a => string.Equals(a, "-shared", StringComparison.OrdinalIgnoreCase));
            bool withCanvas = args.Any(a => string.Equals(a, "-with-canvas", StringComparison.OrdinalIgnoreCase));
            string fontPath = GetArg(args, "-font");

            if (string.IsNullOrWhiteSpace(manifest))
                throw new ArgumentException("Missing required CLI argument: -manifest <path/to/unity.json>");

            TMP_FontAsset font = null;
            if (!string.IsNullOrWhiteSpace(fontPath))
                font = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(fontPath);

            var prefabs = Import(manifest, output, shared, font, withCanvas);
            Debug.Log($"[GameUIWorkflow] Imported {prefabs.Length} prefab(s) into {output}:\n" + string.Join("\n", prefabs));
        }

        public static string[] Import(
            string manifestJsonPath,
            string outputDirectory = "Assets/Res/UI",
            bool reuseShared = false,
            TMP_FontAsset font = null,
            bool addCanvas = false)
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode)
                throw new InvalidOperationException("请先退出 Play Mode 再导入。");

            var resolvedManifest = ResolveManifestFile(manifestJsonPath);
            outputDirectory = ValidateOutput(outputDirectory);
            var pages = LoadManifestPages(resolvedManifest, out var sourceRoot);
            if (pages.Count == 0)
                throw new InvalidDataException("Unity 清单中未找到任何页面。");

            bool hasAnyTexts = pages.Any(p => p.Texts != null && p.Texts.Length > 0);
            var resolvedFont = font ?? FindDefaultFontAsset();
            if (hasAnyTexts && resolvedFont == null)
                throw new InvalidOperationException("找不到 TMP 字体资源，请导入 TMP Essential Resources 或在导入窗口中指定字体。");

            var sharedMargins = LoadSharedMargins(sourceRoot);
            var sourceFullRoot = Path.GetFullPath(sourceRoot).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            var assetsFull = Path.GetFullPath(Application.dataPath).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            bool sourceInAssets = sourceFullRoot.Equals(assetsFull, StringComparison.OrdinalIgnoreCase)
                || sourceFullRoot.StartsWith(assetsFull + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);

            // Deduplicate identical external textures across pages into Common/Sprites by SHA-256.
            var hashToSharedDest = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            var externalPathUsage = new Dictionary<string, HashSet<string>>(StringComparer.OrdinalIgnoreCase);
            var fileHashes = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

            if (!sourceInAssets)
            {
                foreach (var page in pages)
                {
                    foreach (var sp in page.Sprites)
                    {
                        var full = ResolveSafeTexture(sourceRoot, sp.texture);
                        var hash = GetFileSha256(full, fileHashes);
                        if (!externalPathUsage.TryGetValue(hash, out var usedPages))
                        {
                            usedPages = new HashSet<string>(StringComparer.Ordinal);
                            externalPathUsage[hash] = usedPages;
                        }
                        usedPages.Add(page.PageId);
                    }
                }
            }

            // Plan all Sprite imports and validate border bounds before touching Assets.
            var spriteRequests = new Dictionary<string, SpriteRequest>(StringComparer.OrdinalIgnoreCase);
            var pageLayerToSpriteKey = new Dictionary<string, string>(StringComparer.Ordinal);
            var pageLayerPpuMultiplier = new Dictionary<string, float>(StringComparer.Ordinal);

            foreach (var page in pages)
            {
                var spriteByName = new Dictionary<string, UnitySpriteEntry>(StringComparer.Ordinal);
                foreach (var sp in page.Sprites) spriteByName[sp.name] = sp;

                string pageFolder = ValidateOutput(outputDirectory + "/" + SafeName(page.PrefabName));

                foreach (var placement in page.Placements)
                {
                    if (!spriteByName.TryGetValue(placement.id, out var sp))
                        throw new InvalidDataException($"页面 {page.PageId} 缺少 sprite 定义：{placement.id}");

                    page.LayerMeta.TryGetValue(placement.id, out var meta);

                    string chosenSource = null;
                    Vector4 chosenBorder = ParseUnityBorder(sp.border);
                    float ppu = sp.pixelsPerUnit > 0 ? sp.pixelsPerUnit : 100f;
                    bool isSharedHires = false;
                    float ppuMult = 1f;

                    if (reuseShared && meta != null && !string.IsNullOrEmpty(meta.shared_ref))
                    {
                        var sharedId = meta.shared_ref.Split('@')[0].Replace('-', '_');
                        var sharedCandidate = Path.Combine(sourceRoot, "assets", "shared", "layers", sharedId + ".png");
                        if (File.Exists(sharedCandidate))
                        {
                            RejectLinks(sharedCandidate);
                            chosenSource = Path.GetFullPath(sharedCandidate);
                            isSharedHires = true;
                            if (sharedMargins.TryGetValue(sharedId, out var sm))
                            {
                                chosenBorder = sm;
                            }
                            else if (meta.slice != null && meta.slice.type == "9-slice" && meta.slice.margins != null && meta.slice.margins.Length == 4)
                            {
                                // layout.json margins are [L, R, T, B]; Unity border is [L, B, R, T].
                                chosenBorder = new Vector4(meta.slice.margins[0], meta.slice.margins[3], meta.slice.margins[1], meta.slice.margins[2]);
                            }

                            var targetBorder = ParseUnityBorder(sp.border);
                            if (chosenBorder.x > 0 && targetBorder.x > 0)
                                ppuMult = chosenBorder.x / targetBorder.x;
                            else if (chosenBorder.y > 0 && targetBorder.y > 0)
                                ppuMult = chosenBorder.y / targetBorder.y;
                        }
                    }

                    if (chosenSource == null)
                        chosenSource = ResolveSafeTexture(sourceRoot, sp.texture);

                    string targetAssetPath;
                    if (sourceInAssets && chosenSource.StartsWith(assetsFull + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    {
                        targetAssetPath = ValidateOutput(chosenSource);
                    }
                    else if (isSharedHires)
                    {
                        targetAssetPath = ValidateOutput(Path.Combine(outputDirectory, "Common", "Sprites", Path.GetFileName(chosenSource)));
                    }
                    else
                    {
                        var hash = GetFileSha256(chosenSource, fileHashes);
                        if (externalPathUsage.TryGetValue(hash, out var usedPages) && usedPages.Count > 1)
                        {
                            if (!hashToSharedDest.TryGetValue(hash, out targetAssetPath))
                            {
                                var candidate = ValidateOutput(Path.Combine(outputDirectory, "Common", "Sprites", Path.GetFileName(chosenSource)));
                                if (spriteRequests.ContainsKey(candidate))
                                {
                                    var stem = Path.GetFileNameWithoutExtension(chosenSource);
                                    var ext = Path.GetExtension(chosenSource);
                                    candidate = ValidateOutput(Path.Combine(outputDirectory, "Common", "Sprites", stem + "_" + hash.Substring(0, 8) + ext));
                                }
                                targetAssetPath = candidate;
                                hashToSharedDest[hash] = targetAssetPath;
                            }
                        }
                        else
                        {
                            targetAssetPath = ValidateOutput(Path.Combine(pageFolder, "Sprites", Path.GetFileName(chosenSource)));
                        }
                    }

                    if (spriteRequests.TryGetValue(targetAssetPath, out var existingReq))
                    {
                        if (!existingReq.SourceFullPath.Equals(chosenSource, StringComparison.OrdinalIgnoreCase)
                            && GetFileSha256(existingReq.SourceFullPath, fileHashes) != GetFileSha256(chosenSource, fileHashes))
                        {
                            throw new InvalidDataException("不同切图映射到相同目标路径，请调整文件名：" + targetAssetPath);
                        }
                        if (existingReq.Border != chosenBorder && chosenBorder != Vector4.zero && existingReq.Border != Vector4.zero)
                        {
                            // Keep first border if shared hires; for 1:1 textures each page/file should stay consistent.
                            Debug.LogWarning($"[GameUIWorkflow] 共享贴图 {targetAssetPath} 存在不同九宫格边距，保留 {existingReq.Border}。");
                        }
                    }
                    else
                    {
                        spriteRequests[targetAssetPath] = new SpriteRequest
                        {
                            Key = targetAssetPath,
                            SourceFullPath = chosenSource,
                            TargetAssetPath = targetAssetPath,
                            Border = chosenBorder,
                            PixelsPerUnit = ppu,
                            IsSharedHires = isSharedHires,
                        };
                    }

                    string mapKey = page.PageId + "::" + placement.id;
                    pageLayerToSpriteKey[mapKey] = targetAssetPath;
                    pageLayerPpuMultiplier[mapKey] = Mathf.Max(0.01f, ppuMult);
                }
            }

            var copiedFiles = new List<string>();
            var originalPrefabs = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
            var createdPrefabs = new List<string>();
            var previewScene = EditorSceneManager.NewPreviewScene();
            GameObject activeRoot = null;

            try
            {
                // 1. Copy external PNGs if source is outside Assets.
                foreach (var req in spriteRequests.Values)
                {
                    var dstFull = Path.GetFullPath(req.TargetAssetPath);
                    if (dstFull.Equals(req.SourceFullPath, StringComparison.OrdinalIgnoreCase)) continue;
                    Directory.CreateDirectory(Path.GetDirectoryName(dstFull));
                    if (!File.Exists(dstFull) || !File.ReadAllBytes(dstFull).SequenceEqual(File.ReadAllBytes(req.SourceFullPath)))
                    {
                        bool existed = File.Exists(dstFull);
                        File.Copy(req.SourceFullPath, dstFull, true);
                        if (!existed) copiedFiles.Add(req.TargetAssetPath);
                    }
                }

                AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);

                // 2. Configure TextureImporter & exact 9-slice spriteBorder on all referenced Sprites.
                var loadedSprites = new Dictionary<string, Sprite>(StringComparer.OrdinalIgnoreCase);
                foreach (var req in spriteRequests.Values)
                {
                    var importer = AssetImporter.GetAtPath(req.TargetAssetPath) as TextureImporter;
                    if (!importer) throw new InvalidDataException("无法获取 TextureImporter：" + req.TargetAssetPath);

                    importer.GetSourceTextureWidthAndHeight(out var texW, out var texH);
                    var b = req.Border;
                    if (b.x < 0 || b.y < 0 || b.z < 0 || b.w < 0 || b.x + b.z >= texW || b.y + b.w >= texH)
                        throw new InvalidDataException($"九宫格边距 {b} 超出贴图尺寸 {texW}x{texH}：{req.TargetAssetPath}");

                    bool changed = false;
                    if (importer.textureType != TextureImporterType.Sprite) { importer.textureType = TextureImporterType.Sprite; changed = true; }
                    if (importer.spriteImportMode != SpriteImportMode.Single) { importer.spriteImportMode = SpriteImportMode.Single; changed = true; }
                    if (Math.Abs(importer.spritePixelsPerUnit - req.PixelsPerUnit) > 0.001f) { importer.spritePixelsPerUnit = req.PixelsPerUnit; changed = true; }
                    bool isPng = Path.GetExtension(req.TargetAssetPath).Equals(".png", StringComparison.OrdinalIgnoreCase);
                    if (importer.alphaIsTransparency != isPng) { importer.alphaIsTransparency = isPng; changed = true; }
                    if (importer.mipmapEnabled) { importer.mipmapEnabled = false; changed = true; }
                    if (importer.npotScale != TextureImporterNPOTScale.None) { importer.npotScale = TextureImporterNPOTScale.None; changed = true; }
                    if (importer.wrapMode != TextureWrapMode.Clamp) { importer.wrapMode = TextureWrapMode.Clamp; changed = true; }
                    if (importer.filterMode != FilterMode.Bilinear) { importer.filterMode = FilterMode.Bilinear; changed = true; }

                    var settings = new TextureImporterSettings();
                    importer.ReadTextureSettings(settings);
                    if (settings.spriteMeshType != SpriteMeshType.FullRect) { settings.spriteMeshType = SpriteMeshType.FullRect; changed = true; }
                    if (settings.spriteBorder != b) { settings.spriteBorder = b; changed = true; }
                    if (changed)
                    {
                        importer.SetTextureSettings(settings);
                        importer.SaveAndReimport();
                    }

                    var sprite = AssetDatabase.LoadAssetAtPath<Sprite>(req.TargetAssetPath);
                    if (!sprite) throw new InvalidDataException("未能生成 Sprite：" + req.TargetAssetPath);
                    loadedSprites[req.Key] = sprite;
                }

                // 2.5 Import referenced BMFont bitmap fonts (.fnt + .png) as TMP_FontAsset (Color Bitmap).
                var loadedBitmapFonts = ImportBitmapFonts(
                    resolvedManifest,
                    sourceRoot,
                    outputDirectory,
                    pages,
                    copiedFiles);

                // 3. Build & save one UGUI Prefab per page.
                ResolveComponentTypes();
                var prefabPaths = new List<string>(pages.Count);

                foreach (var page in pages)
                {
                    string pageFolder = ValidateOutput(outputDirectory + "/" + SafeName(page.PrefabName));
                    Directory.CreateDirectory(Path.GetFullPath(pageFolder));
                    string prefabPath = pageFolder + "/" + SafeName(page.PrefabName) + ".prefab";

                    if (File.Exists(prefabPath))
                        originalPrefabs[prefabPath] = File.ReadAllBytes(prefabPath);

                    if (addCanvas)
                    {
                        activeRoot = new GameObject(
                            SafeName(page.PrefabName),
                            typeof(RectTransform),
                            typeof(Canvas),
                            typeof(CanvasScaler),
                            typeof(GraphicRaycaster));
                        SceneManager.MoveGameObjectToScene(activeRoot, previewScene);
                        var canvasRect = (RectTransform)activeRoot.transform;
                        canvasRect.sizeDelta = new Vector2(page.CanvasWidth, page.CanvasHeight);
                        activeRoot.GetComponent<Canvas>().renderMode = RenderMode.ScreenSpaceOverlay;
                        var scaler = activeRoot.GetComponent<CanvasScaler>();
                        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
                        scaler.referenceResolution = new Vector2(page.CanvasWidth, page.CanvasHeight);
                        scaler.matchWidthOrHeight = 0.5f;
                    }
                    else
                    {
                        activeRoot = new GameObject(SafeName(page.PrefabName), typeof(RectTransform));
                        SceneManager.MoveGameObjectToScene(activeRoot, previewScene);
                        var fullRect = (RectTransform)activeRoot.transform;
                        fullRect.anchorMin = Vector2.zero;
                        fullRect.anchorMax = Vector2.one;
                        fullRect.pivot = new Vector2(0.5f, 0.5f);
                        fullRect.offsetMin = Vector2.zero;
                        fullRect.offsetMax = Vector2.zero;
                    }

                    var rootRect = (RectTransform)activeRoot.transform;
                    var canvasBounds = new Rect(0f, 0f, page.CanvasWidth, page.CanvasHeight);

                    // Index rects & build parent -> children hierarchy tree (preserving zIndex order at each level).
                    var nodeRects = new Dictionary<string, Rect>(StringComparer.Ordinal);
                    foreach (var g in page.Groups ?? Array.Empty<GroupSpec>())
                        if (!string.IsNullOrEmpty(g?.id))
                            nodeRects[g.id] = new Rect(g.x, g.y, g.width, g.height);
                    foreach (var p in page.Placements)
                    {
                        float lx = p.topLeft != null ? p.topLeft.x : 0f;
                        float ly = p.topLeft != null ? p.topLeft.y : 0f;
                        float lw = p.topLeft != null ? p.topLeft.width : (p.sizeDelta != null && p.sizeDelta.Length == 2 ? p.sizeDelta[0] : 0f);
                        float lh = p.topLeft != null ? p.topLeft.height : (p.sizeDelta != null && p.sizeDelta.Length == 2 ? p.sizeDelta[1] : 0f);
                        nodeRects[p.id] = new Rect(lx, ly, lw, lh);
                    }

                    var childrenByParent = new Dictionary<string, List<(int z, int order, GroupSpec grp, UnityPlacementEntry placement, LayoutTextSpec text)>>(StringComparer.Ordinal);
                    const string RootKey = "__ROOT__";
                    void AddChild(string parentId, (int z, int order, GroupSpec grp, UnityPlacementEntry placement, LayoutTextSpec text) entry)
                    {
                        string key = (!string.IsNullOrEmpty(parentId) && nodeRects.ContainsKey(parentId)) ? parentId : RootKey;
                        if (!childrenByParent.TryGetValue(key, out var list))
                        {
                            list = new List<(int, int, GroupSpec, UnityPlacementEntry, LayoutTextSpec)>();
                            childrenByParent[key] = list;
                        }
                        list.Add(entry);
                    }

                    int order = 0;
                    foreach (var g in page.Groups ?? Array.Empty<GroupSpec>())
                        if (!string.IsNullOrEmpty(g?.id))
                            AddChild(g.parent, (g.zIndex, order++, g, null, null));
                    foreach (var p in page.Placements)
                    {
                        page.LayerMeta.TryGetValue(p.id, out var lmeta);
                        string parentId = !string.IsNullOrEmpty(p.parent) ? p.parent : lmeta?.parent;
                        AddChild(parentId, (p.zIndex, order++, null, p, null));
                    }
                    foreach (var t in page.Texts ?? Array.Empty<LayoutTextSpec>())
                        AddChild(t.parent, (t.zIndex ?? 9000, order++, null, null, t));

                    void BuildSubtree(string parentKey, RectTransform parentRt, Rect parentBounds)
                    {
                        if (!childrenByParent.TryGetValue(parentKey, out var items)) return;
                        items.Sort((a, b) => a.z != b.z ? a.z.CompareTo(b.z) : a.order.CompareTo(b.order));
                        foreach (var item in items)
                        {
                            if (item.grp != null)
                            {
                                var g = item.grp;
                                var go = new GameObject(SafeName(!string.IsNullOrWhiteSpace(g.name) ? g.name : g.id), typeof(RectTransform));
                                var rt = (RectTransform)go.transform;
                                rt.SetParent(parentRt, false);
                                var gRect = nodeRects[g.id];
                                ApplyAnchoredRect(rt, gRect, parentBounds, ResolveAnchorToken(g.anchor));
                                BuildSubtree(g.id, rt, gRect);
                            }
                            else if (item.placement != null)
                            {
                                var pl = item.placement;
                                var go = new GameObject(SafeName(pl.id), typeof(RectTransform));
                                var rt = (RectTransform)go.transform;
                                rt.SetParent(parentRt, false);
                                page.LayerMeta.TryGetValue(pl.id, out var meta);
                                var lRect = nodeRects[pl.id];
                                var anchor = pl.anchor != null ? ResolveAnchorSpec(pl.anchor) : ResolveAnchorToken(meta?.anchor);
                                ApplyAnchoredRect(rt, lRect, parentBounds, anchor);

                                var image = (Image)go.AddComponent(s_ImageType);
                                string mapKey = page.PageId + "::" + pl.id;
                                var spriteKey = pageLayerToSpriteKey[mapKey];
                                var sprite = loadedSprites[spriteKey];
                                image.sprite = sprite;
                                bool hasBorder = sprite.border != Vector4.zero;
                                image.type = hasBorder ? Image.Type.Sliced : Image.Type.Simple;
                                if (hasBorder) image.pixelsPerUnitMultiplier = pageLayerPpuMultiplier[mapKey];
                                image.color = Color.white;
                                bool isButton = IsButtonNodeId(pl.id);
                                image.raycastTarget = isButton;
                                if (isButton)
                                {
                                    var btn = (Button)go.AddComponent(s_ButtonType);
                                    btn.targetGraphic = image;
                                }

                                BuildSubtree(pl.id, rt, lRect);
                            }
                            else if (item.text != null)
                            {
                                var tx = item.text;
                                string nodeName = !string.IsNullOrWhiteSpace(tx.id) ? SafeName(tx.id) : "Txt_" + item.order;
                                var go = new GameObject(nodeName, typeof(RectTransform));
                                var rt = (RectTransform)go.transform;
                                rt.SetParent(parentRt, false);

                                float fs = Mathf.Max(1f, tx.fontSize ?? tx.font_size ?? 24f);
                                float th = Mathf.Max(32f, fs * 1.45f);
                                bool isCentered = tx.centerX.HasValue && tx.centerY.HasValue;
                                Rect tRect;
                                TextAlignmentOptions alignment;
                                if (isCentered)
                                {
                                    float tw = Mathf.Max(64f, parentBounds.width);
                                    tRect = new Rect(tx.centerX.Value - tw * 0.5f, tx.centerY.Value - th * 0.5f, tw, th);
                                    alignment = string.IsNullOrWhiteSpace(tx.align) ? TextAlignmentOptions.Center : ParseAlignment(tx.align);
                                }
                                else
                                {
                                    float lx = tx.x ?? 0f;
                                    float ly = tx.y ?? 0f;
                                    float tw = Mathf.Max(64f, parentBounds.xMax - lx);
                                    tRect = new Rect(lx, ly, tw, th);
                                    alignment = string.IsNullOrWhiteSpace(tx.align) ? TextAlignmentOptions.TopLeft : ParseAlignment(tx.align);
                                }
                                ApplyAnchoredRect(rt, tRect, parentBounds, ResolveAnchorToken(tx.anchor));

                                var tmp = (TextMeshProUGUI)go.AddComponent(s_TextType);
                                tmp.text = tx.text ?? "";
                                tmp.fontSize = fs;
                                tmp.alignment = alignment;
#if UNITY_6000_0_OR_NEWER
                                tmp.textWrappingMode = TextWrappingModes.NoWrap;
#else
                                tmp.enableWordWrapping = false;
#endif
                                tmp.overflowMode = TextOverflowModes.Overflow;
                                tmp.raycastTarget = false;

                                if (!string.IsNullOrWhiteSpace(tx.font) && loadedBitmapFonts.TryGetValue(tx.font, out var bmpFont))
                                {
                                    tmp.font = bmpFont;
                                    tmp.color = Color.white;
                                    if (tx.letterSpacing.HasValue) tmp.characterSpacing = tx.letterSpacing.Value;
                                }
                                else
                                {
                                    if (resolvedFont != null) tmp.font = resolvedFont;
                                    var weightStr = tx.fontWeight ?? tx.font_weight;
                                    if (!string.IsNullOrWhiteSpace(weightStr) &&
                                        (string.Equals(weightStr.Trim(), "bold", StringComparison.OrdinalIgnoreCase) ||
                                         (int.TryParse(weightStr.Trim(), out var wNum) && wNum >= 600)))
                                    {
                                        tmp.fontStyle |= FontStyles.Bold;
                                    }
                                    tmp.color = ParseCssColor(tx.color ?? tx.fill, Color.white);
                                    ApplyStroke(tmp, tx.strokeColor ?? tx.stroke_color ?? tx.stroke, tx.strokeWidth ?? tx.stroke_width ?? 0f);
                                }
                            }
                        }
                    }

                    BuildSubtree(RootKey, rootRect, canvasBounds);

                    if (!PrefabUtility.SaveAsPrefabAsset(activeRoot, prefabPath))
                        throw new IOException("保存 Prefab 失败：" + prefabPath);

                    createdPrefabs.Add(prefabPath);
                    prefabPaths.Add(prefabPath);
                    Object.DestroyImmediate(activeRoot);
                    activeRoot = null;
                }

                AssetDatabase.SaveAssets();
                AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
                return prefabPaths.ToArray();
            }
            catch
            {
                foreach (var f in copiedFiles)
                    if (File.Exists(f) && !AssetDatabase.DeleteAsset(f)) File.Delete(f);
                foreach (var p in createdPrefabs)
                {
                    if (originalPrefabs.TryGetValue(p, out var orig)) File.WriteAllBytes(p, orig);
                    else if (File.Exists(p) && !AssetDatabase.DeleteAsset(p)) File.Delete(p);
                }
                AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
                throw;
            }
            finally
            {
                if (activeRoot != null) Object.DestroyImmediate(activeRoot);
                EditorSceneManager.ClosePreviewScene(previewScene);
            }
        }

        private static List<ResolvedPage> LoadManifestPages(string manifestFile, out string sourceRoot)
        {
            var raw = File.ReadAllText(manifestFile);
            var rootObj = JObject.Parse(raw);

            if (rootObj["schema_version"]?.Value<int>() != 1)
                throw new InvalidDataException("不支持的清单 schema_version，期望 1。");
            if (!string.Equals(rootObj["engine"]?.Value<string>(), "unity", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("不是 Unity 导出清单（engine != unity）。");
            if (!string.Equals(rootObj["spriteMode"]?.Value<string>(), "Single", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("当前导入器仅支持独立图 spriteMode=Single 清单。");

            var pages = new List<ResolvedPage>();
            var layoutToken = rootObj["layout"] as JObject;
            string firstTexture = null;

            if (rootObj["pages"] is JObject pagesObj)
            {
                var layoutIndexByPage = new Dictionary<string, string>(StringComparer.Ordinal);
                if (layoutToken != null && layoutToken["pages"] is JArray idxPages)
                {
                    foreach (var entry in idxPages.Children<JObject>())
                    {
                        var pid = entry["page_id"]?.Value<string>() ?? entry["id"]?.Value<string>();
                        var lpath = entry["layout_path"]?.Value<string>();
                        if (!string.IsNullOrEmpty(pid) && !string.IsNullOrEmpty(lpath))
                            layoutIndexByPage[pid] = lpath;
                    }
                }

                float defaultW = layoutToken?["canvas"]?["width"]?.Value<float>() ?? 756f;
                float defaultH = layoutToken?["canvas"]?["height"]?.Value<float>() ?? 1344f;

                foreach (var prop in pagesObj.Properties())
                {
                    var pd = prop.Value.ToObject<UnityPageData>();
                    if (pd?.sprites == null || pd.placements == null)
                        throw new InvalidDataException("页面数据不完整：" + prop.Name);
                    if (firstTexture == null && pd.sprites.Length > 0) firstTexture = pd.sprites[0].texture;

                    pages.Add(new ResolvedPage
                    {
                        PageId = prop.Name,
                        PrefabName = ToUiPrefabName(prop.Name),
                        CanvasWidth = defaultW,
                        CanvasHeight = defaultH,
                        Sprites = pd.sprites,
                        Placements = pd.placements,
                        Groups = pd.groups ?? Array.Empty<GroupSpec>(),
                    });
                }

                sourceRoot = FindSourceRoot(manifestFile, firstTexture);

                foreach (var page in pages)
                {
                    if (layoutIndexByPage.TryGetValue(page.PageId, out var relLayout))
                    {
                        var lp = ResolveSafeSubpath(sourceRoot, relLayout);
                        if (File.Exists(lp))
                        {
                            var pl = JsonConvert.DeserializeObject<PageLayoutSpec>(File.ReadAllText(lp));
                            ApplyPageLayoutMetadata(page, pl);
                        }
                    }
                }
            }
            else
            {
                var pd = rootObj.ToObject<UnityPageData>();
                if (pd?.sprites == null || pd.placements == null)
                    throw new InvalidDataException("单页 Unity 清单缺少 sprites 或 placements。");
                if (pd.sprites.Length > 0) firstTexture = pd.sprites[0].texture;
                sourceRoot = FindSourceRoot(manifestFile, firstTexture);

                var pl = layoutToken?.ToObject<PageLayoutSpec>();
                string pid = !string.IsNullOrWhiteSpace(pl?.screen_id)
                    ? pl.screen_id
                    : Path.GetFileNameWithoutExtension(manifestFile);

                var page = new ResolvedPage
                {
                    PageId = pid,
                    PrefabName = ToUiPrefabName(pid),
                    CanvasWidth = pl?.canvas?.width ?? 756f,
                    CanvasHeight = pl?.canvas?.height ?? 1344f,
                    Sprites = pd.sprites,
                    Placements = pd.placements,
                    Groups = pd.groups ?? Array.Empty<GroupSpec>(),
                };
                ApplyPageLayoutMetadata(page, pl);
                pages.Add(page);
            }

            foreach (var page in pages)
            {
                if (page.CanvasWidth <= 0 || page.CanvasHeight <= 0)
                    throw new InvalidDataException($"页面 {page.PageId} 画布尺寸无效。");
            }

            return pages;
        }

        private static void ApplyPageLayoutMetadata(ResolvedPage page, PageLayoutSpec pl)
        {
            if (pl == null) return;
            if (pl.canvas != null && pl.canvas.width > 0 && pl.canvas.height > 0)
            {
                page.CanvasWidth = pl.canvas.width;
                page.CanvasHeight = pl.canvas.height;
            }
            if (pl.groups != null && pl.groups.Length > 0 && (page.Groups == null || page.Groups.Length == 0))
                page.Groups = pl.groups;
            if (pl.layers != null)
            {
                foreach (var layer in pl.layers)
                    if (!string.IsNullOrEmpty(layer?.id))
                        page.LayerMeta[layer.id] = layer;
            }
            if (pl.texts != null) page.Texts = pl.texts;
        }

        private static (Vector2 min, Vector2 max, Vector2 pivot) ResolveAnchorPreset(string preset)
        {
            switch ((preset ?? "center").Trim().ToLowerInvariant())
            {
                case "top-left": return (new Vector2(0f, 1f), new Vector2(0f, 1f), new Vector2(0.5f, 0.5f));
                case "top-center": return (new Vector2(0.5f, 1f), new Vector2(0.5f, 1f), new Vector2(0.5f, 0.5f));
                case "top-right": return (new Vector2(1f, 1f), new Vector2(1f, 1f), new Vector2(0.5f, 0.5f));
                case "middle-left": return (new Vector2(0f, 0.5f), new Vector2(0f, 0.5f), new Vector2(0.5f, 0.5f));
                case "middle-right": return (new Vector2(1f, 0.5f), new Vector2(1f, 0.5f), new Vector2(0.5f, 0.5f));
                case "bottom-left": return (new Vector2(0f, 0f), new Vector2(0f, 0f), new Vector2(0.5f, 0.5f));
                case "bottom-center": return (new Vector2(0.5f, 0f), new Vector2(0.5f, 0f), new Vector2(0.5f, 0.5f));
                case "bottom-right": return (new Vector2(1f, 0f), new Vector2(1f, 0f), new Vector2(0.5f, 0.5f));
                case "stretch-full": return (new Vector2(0f, 0f), new Vector2(1f, 1f), new Vector2(0.5f, 0.5f));
                case "stretch-top": return (new Vector2(0f, 1f), new Vector2(1f, 1f), new Vector2(0.5f, 1f));
                case "stretch-bottom": return (new Vector2(0f, 0f), new Vector2(1f, 0f), new Vector2(0.5f, 0f));
                case "stretch-left": return (new Vector2(0f, 0f), new Vector2(0f, 1f), new Vector2(0f, 0.5f));
                case "stretch-right": return (new Vector2(1f, 0f), new Vector2(1f, 1f), new Vector2(1f, 0.5f));
                default: return (new Vector2(0.5f, 0.5f), new Vector2(0.5f, 0.5f), new Vector2(0.5f, 0.5f));
            }
        }

        private static (Vector2 min, Vector2 max, Vector2 pivot) ResolveAnchorSpec(AnchorSpec spec)
        {
            if (spec == null) return ResolveAnchorPreset("center");
            var fb = ResolveAnchorPreset(spec.preset);
            var mn = spec.min != null && spec.min.Length == 2 ? new Vector2(spec.min[0], spec.min[1]) : fb.min;
            var mx = spec.max != null && spec.max.Length == 2 ? new Vector2(spec.max[0], spec.max[1]) : fb.max;
            var pv = spec.pivot != null && spec.pivot.Length == 2 ? new Vector2(spec.pivot[0], spec.pivot[1]) : fb.pivot;
            return (mn, mx, pv);
        }

        private static (Vector2 min, Vector2 max, Vector2 pivot) ResolveAnchorToken(JToken token)
        {
            if (token == null || token.Type == JTokenType.Null) return ResolveAnchorPreset("center");
            if (token.Type == JTokenType.String) return ResolveAnchorPreset(token.Value<string>());
            if (token is JObject) return ResolveAnchorSpec(token.ToObject<AnchorSpec>());
            return ResolveAnchorPreset("center");
        }

        private static void ApplyAnchoredRect(RectTransform rt, Rect child, Rect parent, (Vector2 min, Vector2 max, Vector2 pivot) anchor)
        {
            rt.anchorMin = anchor.min;
            rt.anchorMax = anchor.max;
            rt.pivot = anchor.pivot;

            float childLeft = child.x - parent.x;
            float childRight = (child.x + child.width) - parent.x;
            float childBottom = (parent.y + parent.height) - (child.y + child.height);
            float childTop = (parent.y + parent.height) - child.y;

            rt.offsetMin = new Vector2(childLeft - anchor.min.x * parent.width, childBottom - anchor.min.y * parent.height);
            rt.offsetMax = new Vector2(childRight - anchor.max.x * parent.width, childTop - anchor.max.y * parent.height);
        }

        private static Dictionary<string, Vector4> LoadSharedMargins(string sourceRoot)
        {
            var result = new Dictionary<string, Vector4>(StringComparer.OrdinalIgnoreCase);
            var smPath = Path.Combine(sourceRoot, "shared_manifest.json");
            if (!File.Exists(smPath)) return result;

            try
            {
                var obj = JObject.Parse(File.ReadAllText(smPath));
                var arr = (obj["shared_assets"] ?? obj["assets"]) as JArray;
                if (arr == null) return result;
                foreach (var entry in arr.Children<JObject>())
                {
                    var id = (entry["component_id"]?.Value<string>() ?? entry["id"]?.Value<string>() ?? "").Replace('-', '_');
                    if (string.IsNullOrEmpty(id)) continue;
                    if (!string.Equals(entry["slice_type"]?.Value<string>(), "9-slice", StringComparison.OrdinalIgnoreCase)) continue;

                    var m = entry["slice_margins"];
                    if (m is JArray ma && ma.Count == 4)
                        result[id] = new Vector4(ma[0].Value<float>(), ma[3].Value<float>(), ma[1].Value<float>(), ma[2].Value<float>());
                    else if (m is JObject mo)
                        result[id] = new Vector4(
                            mo["left"]?.Value<float>() ?? 0f,
                            mo["bottom"]?.Value<float>() ?? 0f,
                            mo["right"]?.Value<float>() ?? 0f,
                            mo["top"]?.Value<float>() ?? 0f);
                }
            }
            catch (Exception ex)
            {
                Debug.LogWarning("[GameUIWorkflow] 读取 shared_manifest.json 失败：" + ex.Message);
            }
            return result;
        }

        private static string ResolveManifestFile(string input)
        {
            if (string.IsNullOrWhiteSpace(input)) throw new ArgumentException("请先选择 Unity JSON 文件或目录。");
            var full = Path.GetFullPath(input);
            RejectLinks(full);
            if (File.Exists(full)) return full;
            if (!Directory.Exists(full)) throw new FileNotFoundException("找不到导入路径：" + input, full);

            var unityDir = Path.Combine(full, "exports", "unity");
            if (Directory.Exists(unityDir))
            {
                var found = Directory.GetFiles(unityDir, "*.json", SearchOption.TopDirectoryOnly).OrderBy(f => f, StringComparer.Ordinal).FirstOrDefault();
                if (found != null) return found;
            }
            var direct = Directory.GetFiles(full, "*.json", SearchOption.TopDirectoryOnly)
                .FirstOrDefault(f =>
                {
                    try { return string.Equals(JObject.Parse(File.ReadAllText(f))["engine"]?.Value<string>(), "unity", StringComparison.OrdinalIgnoreCase); }
                    catch { return false; }
                });
            if (direct != null) return direct;
            throw new FileNotFoundException("目录内未找到 engine=unity 的导出清单 JSON：" + full);
        }

        private static string FindSourceRoot(string manifestFile, string sampleTextureRel)
        {
            var dir = Path.GetDirectoryName(Path.GetFullPath(manifestFile));
            for (int depth = 0; depth < 4 && !string.IsNullOrEmpty(dir); depth++)
            {
                if (!string.IsNullOrEmpty(sampleTextureRel))
                {
                    var probe = Path.Combine(dir, sampleTextureRel);
                    if (File.Exists(probe)) return dir;
                }
                if (File.Exists(Path.Combine(dir, "layout.json"))) return dir;
                dir = Path.GetDirectoryName(dir);
            }
            throw new DirectoryNotFoundException("无法定位与 Unity JSON 配套的切图根目录（需包含 pages/ 或 layers_1to1/）。");
        }

        private static Type FindUiComponentType(string fullPreferred1, string fullPreferred2, string shortName, Type baseType)
        {
            Type fallback = null;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type exact1 = null;
                Type exact2 = null;
                try
                {
                    exact1 = asm.GetType(fullPreferred1, false);
                    if (exact1 != null && baseType.IsAssignableFrom(exact1) && !exact1.IsAbstract) return exact1;
                    exact2 = asm.GetType(fullPreferred2, false);
                    if (exact2 != null && baseType.IsAssignableFrom(exact2) && !exact2.IsAbstract && fallback == null) fallback = exact2;
                }
                catch { /* ignore dynamic/unloadable assembly lookup */ }
            }
            if (fallback != null) return fallback;

            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type[] types;
                try { types = asm.GetTypes(); }
                catch (System.Reflection.ReflectionTypeLoadException ex) { types = ex.Types; }
                catch { continue; }
                if (types == null) continue;
                foreach (var t in types)
                {
                    if (t == null || !t.IsPublic || t.IsAbstract) continue;
                    if (t.Name == shortName && baseType.IsAssignableFrom(t)) return t;
                }
            }
            return baseType;
        }

        private static void ResolveComponentTypes()
        {
            if (s_ComponentTypesResolved) return;
            s_ComponentTypesResolved = true;
            // Prefer YIUIFramework.Custom* (e.g. YIUI projects), then Framework.Custom*, then any public Custom* subclass, else plain UGUI/TMP.
            s_ImageType = FindUiComponentType("YIUIFramework.CustomImage", "Framework.CustomImage", "CustomImage", typeof(Image));
            s_TextType = FindUiComponentType("YIUIFramework.CustomTextMeshProUGUI", "Framework.CustomTextMeshProUGUI", "CustomTextMeshProUGUI", typeof(TextMeshProUGUI));
            s_ButtonType = FindUiComponentType("YIUIFramework.CustomButton", "Framework.CustomButton", "CustomButton", typeof(Button));
            Debug.Log($"[GameUIWorkflow] UI component types: Image={s_ImageType.FullName}, Text={s_TextType.FullName}, Button={s_ButtonType.FullName}");
        }

        private static bool IsButtonNodeId(string id)
        {
            if (string.IsNullOrWhiteSpace(id)) return false;
            var low = id.Trim().ToLowerInvariant();
            return low == "btn" || low == "button"
                || low.StartsWith("btn_", StringComparison.Ordinal)
                || low.StartsWith("btn-", StringComparison.Ordinal)
                || low.StartsWith("button_", StringComparison.Ordinal)
                || low.StartsWith("button-", StringComparison.Ordinal);
        }

        private static Dictionary<string, TMP_FontAsset> ImportBitmapFonts(
            string manifestFile,
            string sourceRoot,
            string outputDirectory,
            List<ResolvedPage> pages,
            List<string> copiedFiles)
        {
            var result = new Dictionary<string, TMP_FontAsset>(StringComparer.Ordinal);
            var referencedIds = new HashSet<string>(StringComparer.Ordinal);
            foreach (var page in pages)
            {
                foreach (var tx in page.Texts ?? Array.Empty<LayoutTextSpec>())
                    if (!string.IsNullOrWhiteSpace(tx?.font))
                        referencedIds.Add(tx.font.Trim());
            }
            if (referencedIds.Count == 0) return result;

            var manifestFonts = new Dictionary<string, BitmapFontManifestEntry>(StringComparer.Ordinal);
            var rootObj = JObject.Parse(File.ReadAllText(manifestFile));
            if (rootObj["bitmapFonts"] is JObject bfObj)
            {
                foreach (var prop in bfObj.Properties())
                {
                    var entry = prop.Value.ToObject<BitmapFontManifestEntry>();
                    if (entry != null) manifestFonts[prop.Name] = entry;
                }
            }

            string fontsDir = ValidateOutput(outputDirectory + "/Fonts");
            Directory.CreateDirectory(Path.GetFullPath(fontsDir));
            bool needRefresh = false;

            foreach (var fontRef in referencedIds)
            {
                string fntRel = null;
                string texRel = null;
                if (manifestFonts.TryGetValue(fontRef, out var entry))
                {
                    fntRel = entry.fnt;
                    texRel = entry.texture;
                }
                else if (fontRef.EndsWith(".fnt", StringComparison.OrdinalIgnoreCase))
                {
                    fntRel = fontRef;
                }
                else
                {
                    fntRel = $"assets/fonts/{fontRef}/{fontRef}.fnt";
                }

                string srcFnt = ResolveSafeSubpath(sourceRoot, fntRel);
                if (!File.Exists(srcFnt))
                    throw new FileNotFoundException($"找不到位图字体 .fnt：{fntRel}", srcFnt);

                var parsed = ParseAngelCodeFnt(File.ReadAllText(srcFnt), Path.GetFileNameWithoutExtension(srcFnt));
                if (string.IsNullOrWhiteSpace(texRel))
                    texRel = Path.Combine(Path.GetDirectoryName(fntRel) ?? "", parsed.PageFile).Replace('\\', '/');
                string srcTex = ResolveSafeTexture(sourceRoot, texRel);

                string safeId = SafeName(Path.GetFileNameWithoutExtension(srcFnt));
                string dstTexAsset = ValidateOutput(fontsDir + "/" + Path.GetFileName(srcTex));
                string dstFntAsset = ValidateOutput(fontsDir + "/" + Path.GetFileName(srcFnt));

                foreach (var pair in new[] { (srcTex, dstTexAsset), (srcFnt, dstFntAsset) })
                {
                    string dstFull = Path.GetFullPath(pair.Item2);
                    if (dstFull.Equals(pair.Item1, StringComparison.OrdinalIgnoreCase)) continue;
                    if (!File.Exists(dstFull) || !File.ReadAllBytes(dstFull).SequenceEqual(File.ReadAllBytes(pair.Item1)))
                    {
                        bool existed = File.Exists(dstFull);
                        File.Copy(pair.Item1, dstFull, true);
                        if (!existed) copiedFiles.Add(pair.Item2);
                        needRefresh = true;
                    }
                }

                if (needRefresh)
                {
                    AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
                    needRefresh = false;
                }

                var texImporter = AssetImporter.GetAtPath(dstTexAsset) as TextureImporter;
                if (texImporter != null)
                {
                    bool changed = false;
                    if (texImporter.textureType != TextureImporterType.Default) { texImporter.textureType = TextureImporterType.Default; changed = true; }
                    if (!texImporter.sRGBTexture) { texImporter.sRGBTexture = true; changed = true; }
                    if (!texImporter.alphaIsTransparency) { texImporter.alphaIsTransparency = true; changed = true; }
                    if (texImporter.mipmapEnabled) { texImporter.mipmapEnabled = false; changed = true; }
                    if (texImporter.npotScale != TextureImporterNPOTScale.None) { texImporter.npotScale = TextureImporterNPOTScale.None; changed = true; }
                    if (texImporter.textureCompression != TextureImporterCompression.Uncompressed) { texImporter.textureCompression = TextureImporterCompression.Uncompressed; changed = true; }
                    if (texImporter.wrapMode != TextureWrapMode.Clamp) { texImporter.wrapMode = TextureWrapMode.Clamp; changed = true; }
                    if (texImporter.filterMode != FilterMode.Bilinear) { texImporter.filterMode = FilterMode.Bilinear; changed = true; }
                    if (changed) texImporter.SaveAndReimport();
                }

                var atlasTex = AssetDatabase.LoadAssetAtPath<Texture2D>(dstTexAsset);
                if (atlasTex == null)
                    throw new InvalidDataException("无法加载位图字体贴图：" + dstTexAsset);

                string assetPath = ValidateOutput(fontsDir + "/" + safeId + ".asset");
                var fontAsset = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(assetPath);
                if (fontAsset == null)
                {
                    fontAsset = ScriptableObject.CreateInstance<TMP_FontAsset>();
                    fontAsset.name = safeId;
                    AssetDatabase.CreateAsset(fontAsset, assetPath);
                }

                var shader = Shader.Find("TextMeshPro/Bitmap Custom Atlas")
                    ?? Shader.Find("TextMeshPro/Sprite")
                    ?? Shader.Find("TextMeshPro/Bitmap")
                    ?? Shader.Find("TextMeshPro/Mobile/Bitmap");
                Material mat = fontAsset.material;
                if (mat == null)
                {
                    mat = new Material(shader);
                    mat.name = safeId + " Material";
                    AssetDatabase.AddObjectToAsset(mat, fontAsset);
                    fontAsset.material = mat;
                }
                else if (shader != null && mat.shader != shader)
                {
                    mat.shader = shader;
                }
                int scaleW = parsed.ScaleW > 0 ? parsed.ScaleW : atlasTex.width;
                int scaleH = parsed.ScaleH > 0 ? parsed.ScaleH : atlasTex.height;
                if (mat.HasProperty("_MainTex")) mat.SetTexture("_MainTex", atlasTex);
                if (mat.HasProperty("_FaceColor")) mat.SetColor("_FaceColor", Color.white);
                if (mat.HasProperty("_TextureWidth")) mat.SetFloat("_TextureWidth", scaleW);
                if (mat.HasProperty("_TextureHeight")) mat.SetFloat("_TextureHeight", scaleH);

                var faceInfo = new UnityEngine.TextCore.FaceInfo
                {
                    familyName = safeId,
                    pointSize = parsed.LineHeight,
                    scale = 1f,
                    lineHeight = parsed.LineHeight,
                    ascentLine = parsed.BaseLine,
                    capLine = parsed.BaseLine,
                    baseline = 0f,
                    descentLine = parsed.BaseLine - parsed.LineHeight,
                };
                fontAsset.faceInfo = faceInfo;
                fontAsset.atlasTextures = new[] { atlasTex };
                fontAsset.atlasPopulationMode = AtlasPopulationMode.Static;

                float minBottom = parsed.BaseLine - parsed.LineHeight;
                fontAsset.glyphTable.Clear();
                fontAsset.characterTable.Clear();
                for (int i = 0; i < parsed.Chars.Count; i++)
                {
                    var ch = parsed.Chars[i];
                    var rect = new UnityEngine.TextCore.GlyphRect(ch.x, scaleH - ch.y - ch.height, ch.width, ch.height);
                    float bearingY = parsed.BaseLine - ch.yoffset;
                    var metrics = new UnityEngine.TextCore.GlyphMetrics(ch.width, ch.height, ch.xoffset, bearingY, ch.xadvance);
                    var glyph = new UnityEngine.TextCore.Glyph((uint)i, metrics, rect, 1f, 0);
                    fontAsset.glyphTable.Add(glyph);
                    fontAsset.characterTable.Add(new TMP_Character((uint)ch.id, glyph));
                    minBottom = Mathf.Min(minBottom, bearingY - ch.height);
                }
                faceInfo.descentLine = minBottom;
                fontAsset.faceInfo = faceInfo;

                // Unity 6 declares atlasWidth/Height/Padding/RenderMode as internal set, and empty m_Version triggers UpgradeFontAsset() clearing glyphs.
                var soFont = new SerializedObject(fontAsset);
                var verProp = soFont.FindProperty("m_Version");
                if (verProp != null) verProp.stringValue = "1.1.0";
                var wProp = soFont.FindProperty("m_AtlasWidth");
                if (wProp != null) wProp.intValue = scaleW;
                var hProp = soFont.FindProperty("m_AtlasHeight");
                if (hProp != null) hProp.intValue = scaleH;
                var padProp = soFont.FindProperty("m_AtlasPadding");
                if (padProp != null) padProp.intValue = 0;
                var rmProp = soFont.FindProperty("m_AtlasRenderMode");
                if (rmProp != null)
                {
                    rmProp.intValue = Convert.ToInt32(Enum.Parse(typeof(UnityEngine.TextCore.LowLevel.GlyphRenderMode), "COLOR"));
                }
                soFont.ApplyModifiedPropertiesWithoutUndo();

                fontAsset.ReadFontAssetDefinition();
                EditorUtility.SetDirty(mat);
                EditorUtility.SetDirty(fontAsset);
                result[fontRef] = fontAsset;
            }

            AssetDatabase.SaveAssets();
            return result;
        }

        private class ParsedFntChar
        {
            public int id, x, y, width, height, xoffset, yoffset, xadvance;
        }

        private class ParsedFntData
        {
            public int LineHeight = 64;
            public int BaseLine = 56;
            public int ScaleW;
            public int ScaleH;
            public string PageFile;
            public List<ParsedFntChar> Chars = new List<ParsedFntChar>();
        }

        private static ParsedFntData ParseAngelCodeFnt(string raw, string fallbackName)
        {
            var data = new ParsedFntData { PageFile = fallbackName + ".png" };
            var kvRe = new Regex(@"(\w+)=""([^""]*)""|(\w+)=([^\s]+)");
            foreach (var rawLine in raw.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
            {
                var line = rawLine.Trim();
                if (line.StartsWith("common ", StringComparison.Ordinal))
                {
                    foreach (Match m in kvRe.Matches(line))
                    {
                        var k = m.Groups[1].Success ? m.Groups[1].Value : m.Groups[3].Value;
                        var v = m.Groups[2].Success ? m.Groups[2].Value : m.Groups[4].Value;
                        if (k == "lineHeight" && int.TryParse(v, out var lh)) data.LineHeight = lh;
                        else if (k == "base" && int.TryParse(v, out var bl)) data.BaseLine = bl;
                        else if (k == "scaleW" && int.TryParse(v, out var sw)) data.ScaleW = sw;
                        else if (k == "scaleH" && int.TryParse(v, out var sh)) data.ScaleH = sh;
                    }
                }
                else if (line.StartsWith("page ", StringComparison.Ordinal))
                {
                    foreach (Match m in kvRe.Matches(line))
                    {
                        var k = m.Groups[1].Success ? m.Groups[1].Value : m.Groups[3].Value;
                        var v = m.Groups[2].Success ? m.Groups[2].Value : m.Groups[4].Value;
                        if (k == "file" && !string.IsNullOrWhiteSpace(v)) data.PageFile = v;
                    }
                }
                else if (line.StartsWith("char ", StringComparison.Ordinal))
                {
                    var ch = new ParsedFntChar();
                    bool hasId = false;
                    foreach (Match m in kvRe.Matches(line))
                    {
                        var k = m.Groups[1].Success ? m.Groups[1].Value : m.Groups[3].Value;
                        var v = m.Groups[2].Success ? m.Groups[2].Value : m.Groups[4].Value;
                        if (!int.TryParse(v, out var num)) continue;
                        if (k == "id") { ch.id = num; hasId = true; }
                        else if (k == "x") ch.x = num;
                        else if (k == "y") ch.y = num;
                        else if (k == "width") ch.width = num;
                        else if (k == "height") ch.height = num;
                        else if (k == "xoffset") ch.xoffset = num;
                        else if (k == "yoffset") ch.yoffset = num;
                        else if (k == "xadvance") ch.xadvance = num;
                    }
                    if (hasId) data.Chars.Add(ch);
                }
            }
            return data;
        }

        private static TMP_FontAsset FindDefaultFontAsset()
        {
            if (TMP_Settings.defaultFontAsset != null) return TMP_Settings.defaultFontAsset;
            var guids = AssetDatabase.FindAssets("t:TMP_FontAsset");
            TMP_FontAsset fallback = null;
            foreach (var guid in guids)
            {
                var path = AssetDatabase.GUIDToAssetPath(guid);
                var font = AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(path);
                if (font == null) continue;
                if (path.IndexOf("Harmony", StringComparison.OrdinalIgnoreCase) >= 0) return font;
                if (fallback == null) fallback = font;
            }
            return fallback;
        }

        private static void ApplyStroke(TextMeshProUGUI tmp, string strokeColorHex, float strokeWidthPx)
        {
            if (string.IsNullOrWhiteSpace(strokeColorHex) || strokeWidthPx <= 0f) return;
            var strokeColor = ParseCssColor(strokeColorHex, Color.black);
            float normalized = Mathf.Clamp(strokeWidthPx / Mathf.Max(8f, tmp.fontSize * 0.5f), 0f, 0.35f);

            var so = new SerializedObject(tmp);
            var customColor = so.FindProperty("customOutLineColor");
            var customWidth = so.FindProperty("customOutLineWidth");
            if (customColor != null && customWidth != null)
            {
                customColor.colorValue = strokeColor;
                customWidth.floatValue = normalized;
                var faceDilateProp = so.FindProperty("faceDilate");
                if (faceDilateProp != null)
                    faceDilateProp.floatValue = Mathf.Max(faceDilateProp.floatValue, normalized * 0.5f);
                so.ApplyModifiedPropertiesWithoutUndo();
            }
            else
            {
                tmp.outlineColor = strokeColor;
                tmp.outlineWidth = normalized;
            }
        }

        private static Vector4 ParseUnityBorder(float[] border)
        {
            if (border == null || border.Length != 4) return Vector4.zero;
            return new Vector4(border[0], border[1], border[2], border[3]);
        }

        private static TextAlignmentOptions ParseAlignment(string align)
        {
            if (string.Equals(align, "left", StringComparison.OrdinalIgnoreCase)) return TextAlignmentOptions.MidlineLeft;
            if (string.Equals(align, "right", StringComparison.OrdinalIgnoreCase)) return TextAlignmentOptions.MidlineRight;
            return TextAlignmentOptions.Center;
        }

        private static Color ParseCssColor(string value, Color fallback)
        {
            if (string.IsNullOrWhiteSpace(value)) return fallback;
            var trimmed = value.Trim();
            if (ColorUtility.TryParseHtmlString(trimmed, out var html)) return html;

            var m = Regex.Match(trimmed, @"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)", RegexOptions.IgnoreCase);
            if (m.Success)
            {
                float r = float.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture) / 255f;
                float g = float.Parse(m.Groups[2].Value, CultureInfo.InvariantCulture) / 255f;
                float b = float.Parse(m.Groups[3].Value, CultureInfo.InvariantCulture) / 255f;
                float a = m.Groups[4].Success ? float.Parse(m.Groups[4].Value, CultureInfo.InvariantCulture) : 1f;
                return new Color(Mathf.Clamp01(r), Mathf.Clamp01(g), Mathf.Clamp01(b), Mathf.Clamp01(a));
            }
            return fallback;
        }

        private static string ToUiPrefabName(string pageId)
        {
            if (string.IsNullOrWhiteSpace(pageId)) return "UI_Page";
            if (pageId.StartsWith("UI_", StringComparison.Ordinal)) return SafeName(pageId);
            var parts = pageId.Split(new[] { '-', '_', ' ' }, StringSplitOptions.RemoveEmptyEntries);
            var pascal = string.Concat(parts.Select(p => char.ToUpperInvariant(p[0]) + (p.Length > 1 ? p.Substring(1) : "")));
            return "UI_" + SafeName(pascal);
        }

        private static string GetFileSha256(string fullPath, Dictionary<string, string> cache)
        {
            if (cache.TryGetValue(fullPath, out var digest)) return digest;
            using (var sha = SHA256.Create())
            using (var stream = File.OpenRead(fullPath))
            {
                digest = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
            }
            cache[fullPath] = digest;
            return digest;
        }

        private static string ResolveSafeTexture(string sourceRoot, string relativePath)
        {
            var full = ResolveSafeSubpath(sourceRoot, relativePath);
            var ext = Path.GetExtension(full).ToLowerInvariant();
            if (ext != ".png" && ext != ".jpg" && ext != ".jpeg")
                throw new InvalidDataException("贴图仅支持 PNG/JPG：" + relativePath);
            if (!File.Exists(full))
                throw new FileNotFoundException("找不到贴图文件：" + relativePath, full);
            return full;
        }

        private static string ResolveSafeSubpath(string rootDir, string relativePath)
        {
            if (string.IsNullOrWhiteSpace(relativePath) || Path.IsPathRooted(relativePath))
                throw new InvalidDataException("路径必须为相对路径：" + relativePath);
            var root = Path.GetFullPath(rootDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
            var full = Path.GetFullPath(Path.Combine(root, relativePath));
            if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("路径不能越界到项目根目录之外：" + relativePath);
            RejectLinks(full);
            return full;
        }

        private static string ValidateOutput(string directory)
        {
            directory = (directory ?? "").Replace('\\', '/').TrimEnd('/');
            var absolute = Path.GetFullPath(directory).Replace('\\', '/');
            var assets = Path.GetFullPath(Application.dataPath).Replace('\\', '/');
            if (!absolute.Equals(assets, StringComparison.OrdinalIgnoreCase)
                && !absolute.StartsWith(assets + "/", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("输出目录必须位于当前 Unity 项目的 Assets 内：" + directory);
            RejectLinks(absolute);
            return "Assets" + absolute.Substring(assets.Length);
        }

        private static void RejectLinks(string path)
        {
            for (var current = Path.GetFullPath(path); !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
            {
                if ((File.Exists(current) || Directory.Exists(current))
                    && (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("输入/输出路径不能经过符号链接或目录联接：" + current);
            }
        }

        private static string SafeName(string name)
        {
            var invalid = Path.GetInvalidFileNameChars();
            var cleaned = new string((name ?? "UI_Node").Select(c => invalid.Contains(c) ? '_' : c).ToArray()).Trim().Trim('.');
            return string.IsNullOrEmpty(cleaned) ? "UI_Node" : cleaned;
        }

        private static string GetArg(string[] args, string flag)
        {
            for (int i = 0; i < args.Length - 1; i++)
                if (string.Equals(args[i], flag, StringComparison.OrdinalIgnoreCase))
                    return args[i + 1];
            return null;
        }
    }
}
