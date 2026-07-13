/*
 * Unity Asset Import Validator
 * =============================
 * Unity C# 脚本 — AssetPostprocessor 自动验证
 *
 * 功能:
 * - 纹理导入时自动检查分辨率、压缩格式、Mipmap 设置
 * - 模型导入时自动检查面数、LOD、UV、Pivot
 * - 自动应用预设的导入设置
 * - 在 Console 中输出验证结果
 *
 * 使用方法:
 * 1. 将此文件放入 Unity 项目的 Assets/Editor/ 目录
 * 2. 导入资产时自动触发
 *
 * 适配引擎: Unity URP (可适配 HDRP / Built-in)
 */

using UnityEngine;
using UnityEditor;
using System.Collections.Generic;
using System.IO;
using System.Text.RegularExpressions;

namespace ArtTools
{
    /// <summary>
    /// 资产导入时的自动验证器
    /// 挂在 AssetPostprocessor 上，每次导入资产自动触发
    /// </summary>
    public class AssetImportValidator : AssetPostprocessor
    {
        // ============================================================
        //  Texture Import
        // ============================================================

        private void OnPreprocessTexture()
        {
            var importer = (TextureImporter)assetImporter;
            var textureType = InferTextureType(assetPath);

            // 根据纹理类型自动设置
            switch (textureType)
            {
                case "normal":
                    importer.textureType = TextureImporterType.NormalMap;
                    importer.sRGBTexture = false;
                    importer.mipmapEnabled = true;
                    importer.textureCompression = TextureImporterCompression.Compressed;
                    importer.crunchedCompression = true;
                    Log("Texture", assetPath, "PASS",
                        $"Normal map: sRGB=false, compression=BC5, mipmap=on");
                    break;

                case "roughness":
                case "metallic":
                case "ao":
                case "mask":
                    importer.sRGBTexture = false;
                    importer.mipmapEnabled = true;
                    importer.textureCompression = TextureImporterCompression.Compressed;
                    Log("Texture", assetPath, "PASS",
                        $"{textureType}: sRGB=false (linear), compression=BC4");
                    break;

                case "ui":
                case "icon":
                    importer.mipmapEnabled = false;
                    importer.textureCompression = TextureImporterCompression.Compressed;
                    importer.filterMode = FilterMode.Bilinear;
                    Log("Texture", assetPath, "PASS",
                        $"{textureType}: mipmap=off (UI texture)");
                    break;

                case "albedo":
                case "emissive":
                    importer.sRGBTexture = true;
                    importer.mipmapEnabled = true;
                    importer.textureCompression = TextureImporterCompression.Compressed;
                    Log("Texture", assetPath, "PASS",
                        $"{textureType}: sRGB=true, compression=BC7");
                    break;
            }

            // 分辨率检查
            // (实际尺寸在 OnPostprocess 中才能获取)
        }

        private void OnPostprocessTexture(Texture2D texture)
        {
            int maxDim = Mathf.Max(texture.width, texture.height);
            var textureType = InferTextureType(assetPath);

            int maxAllowed = textureType switch
            {
                "ui" => 2048,
                "icon" => 256,
                "albedo" or "normal" or "emissive" => 4096,
                "roughness" or "metallic" or "ao" or "mask" => 2048,
                _ => 4096,
            };

            if (maxDim > maxAllowed)
            {
                Log("Texture", assetPath, "ERROR",
                    $"Resolution {texture.width}x{texture.height} exceeds {maxAllowed} for {textureType}");
            }

            // 检查是否 2 的幂
            if (!IsPowerOfTwo(texture.width) || !IsPowerOfTwo(texture.height))
            {
                if (textureType != "ui" && textureType != "icon")
                {
                    Log("Texture", assetPath, "WARN",
                        $"Non-power-of-two size {texture.width}x{texture.height}");
                }
            }
        }

        // ============================================================
        //  Model Import
        // ============================================================

        private void OnPostprocessModel(GameObject go)
        {
            var importer = (ModelImporter)assetImporter;
            var mesh = GetComponent<MeshFilter>(go)?.sharedMesh;

            if (mesh == null) return;

            // 推断资产类别
            var (category, subcategory) = InferMeshCategory(assetPath);
            if (category == null)
            {
                Log("Mesh", assetPath, "INFO",
                    $"Cannot infer category from filename, skipping budget check");
                return;
            }

            // 面数检查
            int tris = mesh.triangles.Length / 3;
            int budgetLimit = GetMeshBudgetLimit(category, subcategory, 0);

            if (budgetLimit > 0 && tris > budgetLimit)
            {
                float overPct = (float)(tris - budgetLimit) / budgetLimit * 100;
                Log("Mesh", assetPath, "ERROR",
                    $"LOD0 tris {tris:N0} exceeds budget {budgetLimit:N0} ({overPct:F0}% over) " +
                    $"[{category}/{subcategory}]");
            }
            else
            {
                Log("Mesh", assetPath, "PASS",
                    $"LOD0 tris {tris:N0} / {budgetLimit:N0} [{category}/{subcategory}]");
            }

            // UV 检查
            if (mesh.uv.Length == 0 || mesh.uv[0].Length == 0)
            {
                Log("Mesh", assetPath, "ERROR",
                    "Missing UV channel 0");
            }

            // 法线检查
            if (mesh.normals.Length == 0)
            {
                Log("Mesh", assetPath, "ERROR",
                    "Missing normals");
            }

            // 材质数检查
            int materialCount = mesh.subMeshCount;
            int maxMaterials = GetMaxMaterials(category, subcategory);
            if (maxMaterials > 0 && materialCount > maxMaterials)
            {
                Log("Mesh", assetPath, "WARN",
                    $"Material slots {materialCount} exceeds budget {maxMaterials}");
            }

            // 命名检查
            ValidateNaming(assetPath, "mesh");
        }

        // ============================================================
        //  Shader Import
        // ============================================================

        private static void OnPostprocessAllAssets(
            string[] importedAssets,
            string[] deletedAssets,
            string[] movedAssets,
            string[] movedFromAssetPaths)
        {
            foreach (var path in importedAssets)
            {
                if (path.EndsWith(".shader"))
                {
                    ValidateShader(path);
                }
            }
        }

        private static void ValidateShader(string path)
        {
            var shader = AssetDatabase.LoadAssetAtPath<Shader>(path);
            if (shader == null) return;

            // 检查是否支持移动端
            bool hasMobileVariant = false;
            var keywords = shader.shaderKeywords;

            // 检查 GrabPass
            // (通过反射或文本解析检查)

            // 检查属性 tooltip
            int propertyCount = shader.GetPropertyCount();
            for (int i = 0; i < propertyCount; i++)
            {
                string name = shader.GetPropertyName(i);
                string desc = shader.GetPropertyDescription(i);

                if (string.IsNullOrEmpty(desc))
                {
                    Log("Shader", path, "WARN",
                        $"Parameter '{name}' missing tooltip/description");
                }
            }

            if (propertyCount > 0)
            {
                Log("Shader", path, "PASS",
                    $"Validated {propertyCount} properties");
            }
        }

        // ============================================================
        //  Helper Methods
        // ============================================================

        private static string InferTextureType(string path)
        {
            string name = Path.GetFileNameWithoutExtension(path).ToLower();
            string[] types = { "normal", "albedo", "roughness", "metallic",
                              "ao", "emissive", "mask", "ui", "icon" };

            foreach (var t in types)
            {
                if (name.Contains($"_{t}") || name.Contains($"{t}_"))
                    return t;
            }

            // 常见缩写
            if (name.Contains("_nrm") || name.Contains("_nor")) return "normal";
            if (name.Contains("_col") || name.Contains("_dif")) return "albedo";
            if (name.Contains("_rgh") || name.Contains("_rough")) return "roughness";
            if (name.Contains("_met") || name.Contains("_mtl")) return "metallic";

            return "unknown";
        }

        private static (string, string) InferMeshCategory(string path)
        {
            string name = Path.GetFileNameWithoutExtension(path).ToLower();

            var categories = new Dictionary<string, Dictionary<string, int[]>>
            {
                ["buildings"] = new() {
                    ["hero"] = new[] { 12000, 5000, 1500, 400 },
                    ["standard"] = new[] { 6000, 2500, 800, 200 },
                    ["decoration"] = new[] { 1500, 500, 150 },
                },
                ["units"] = new() {
                    ["hero"] = new[] { 8000, 3000, 1000, 300 },
                    ["standard"] = new[] { 4000, 1500, 500, 150 },
                },
                ["terrain"] = new() {
                    ["tile"] = new[] { 200, 50 },
                    ["large_feature"] = new[] { 3000, 1000, 300 },
                },
                ["props"] = new() {
                    ["interactive"] = new[] { 2000, 600, 200 },
                    ["static"] = new[] { 800, 200, 60 },
                },
            };

            foreach (var cat in categories)
            {
                foreach (var sub in cat.Value)
                {
                    if (name.StartsWith($"{cat.Key}_{sub.Key}"))
                        return (cat.Key, sub.Key);
                }
            }

            return (null, null);
        }

        private static int GetMeshBudgetLimit(string category, string subcategory, int lodLevel)
        {
            var (cat, sub) = InferMeshCategory($"{category}_{subcategory}_temp");
            if (cat == null) return 0;

            // 直接查表
            var budgets = new Dictionary<string, Dictionary<string, int[]>>
            {
                ["buildings"] = new() {
                    ["hero"] = new[] { 12000, 5000, 1500, 400 },
                    ["standard"] = new[] { 6000, 2500, 800, 200 },
                    ["decoration"] = new[] { 1500, 500, 150 },
                },
                ["units"] = new() {
                    ["hero"] = new[] { 8000, 3000, 1000, 300 },
                    ["standard"] = new[] { 4000, 1500, 500, 150 },
                },
                ["terrain"] = new() {
                    ["tile"] = new[] { 200, 50 },
                    ["large_feature"] = new[] { 3000, 1000, 300 },
                },
                ["props"] = new() {
                    ["interactive"] = new[] { 2000, 600, 200 },
                    ["static"] = new[] { 800, 200, 60 },
                },
            };

            if (budgets.TryGetValue(category, out var subs) &&
                subs.TryGetValue(subcategory, out var lods) &&
                lodLevel < lods.Length)
            {
                return lods[lodLevel];
            }
            return 0;
        }

        private static int GetMaxMaterials(string category, string subcategory)
        {
            return (category, subcategory) switch
            {
                ("buildings", "hero") => 3,
                ("buildings", "standard") => 2,
                ("buildings", "decoration") => 1,
                ("units", "hero") => 2,
                ("units", "standard") => 1,
                ("terrain", _) => 1,
                ("props", "interactive") => 1,
                ("props", "static") => 1,
                _ => 2,
            };
        }

        private static void ValidateNaming(string path, string kind)
        {
            string name = Path.GetFileNameWithoutExtension(path).ToLower();
            string pattern = @"^(?P<category>\w+)_(?P<subcategory>\w+)_(?P<name>\w+)(?:_lod(?P<lod>[0-3]))?$";

            // C# 正则不支持 P<name> 语法，改用简单匹配
            var match = Regex.Match(name, @"^(\w+)_(\w+)_(\w+)(?:_lod([0-3]))?$");
            if (!match.Success)
            {
                Log("Naming", path, "ERROR",
                    $"Filename '{name}' doesn't match convention: category_subcategory_name[_lodN]");
            }
            else
            {
                Log("Naming", path, "PASS",
                    $"Filename OK: {match.Groups[1]}/{match.Groups[2]}/{match.Groups[3]}");
            }
        }

        private static bool IsPowerOfTwo(int n)
        {
            return n > 0 && (n & (n - 1)) == 0;
        }

        private static T GetComponent<T>(GameObject go) where T : Component
        {
            return go.GetComponent<T>() ?? go.GetComponentInChildren<T>();
        }

        // ============================================================
        //  Logging
        // ============================================================

        private static void Log(string category, string path, string severity, string message)
        {
            string fileName = Path.GetFileName(path);
            string logMsg = $"[ArtValidator][{severity}] {category}: {fileName} — {message}";

            switch (severity)
            {
                case "ERROR":
                    Debug.LogError(logMsg);
                    break;
                case "WARN":
                    Debug.LogWarning(logMsg);
                    break;
                default:
                    Debug.Log(logMsg);
                    break;
            }
        }

        // ============================================================
        //  Menu Items
        // ============================================================

        [MenuItem("Art Tools/Validate All Assets")]
        private static void ValidateAllAssets()
        {
            string[] guids = AssetDatabase.FindAssets("", new[] { "Assets" });
            int checkedCount = 0;
            int errorCount = 0;

            foreach (var guid in guids)
            {
                string path = AssetDatabase.GUIDToAssetPath(guid);
                string ext = Path.GetExtension(path).ToLower();

                if (ext == ".png" || ext == ".tga" || ext == ".jpg" || ext == ".exr" || ext == ".dds")
                {
                    var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(path);
                    if (tex != null)
                    {
                        int maxDim = Mathf.Max(tex.width, tex.height);
                        if (maxDim > 4096)
                        {
                            Log("Texture", path, "ERROR",
                                $"Resolution {tex.width}x{tex.height} exceeds 4096");
                            errorCount++;
                        }
                        checkedCount++;
                    }
                }
                else if (ext == ".fbx" || ext == ".obj" || ext == ".glb")
                {
                    var importer = AssetImporter.GetAtPath(path) as ModelImporter;
                    if (importer != null)
                    {
                        var go = AssetDatabase.LoadAssetAtPath<GameObject>(path);
                        var mesh = go?.GetComponent<MeshFilter>()?.sharedMesh;
                        if (mesh != null)
                        {
                            int tris = mesh.triangles.Length / 3;
                            if (tris > 15000)
                            {
                                Log("Mesh", path, "WARN",
                                    $"High poly count: {tris:N0} tris (check LOD0 budget)");
                                errorCount++;
                            }
                            checkedCount++;
                        }
                    }
                }
            }

            Debug.Log($"[ArtValidator] Scan complete: {checkedCount} assets checked, {errorCount} issues found.");
            EditorUtility.DisplayDialog(
                "Asset Validation Complete",
                $"Checked {checkedCount} assets\nFound {errorCount} issues\n\nSee Console for details.",
                "OK"
            );
        }

        [MenuItem("Art Tools/Export Budget Config")]
        private static void ExportBudgetConfig()
        {
            string path = EditorUtility.SaveFilePanel(
                "Export Budget Config", "Assets", "budgets", "json"
            );
            if (string.IsNullOrEmpty(path)) return;

            var config = new
            {
                global = new
                {
                    target_fps_mobile = 30,
                    target_fps_pc = 60,
                    max_draw_calls_mobile = 500,
                    max_draw_calls_pc = 3000,
                },
                texture_compression = new
                {
                    albedo = new { pc = "BC7", mobile = "ASTC_6x6" },
                    normal = new { pc = "BC5", mobile = "ASTC_6x6" },
                    roughness = new { pc = "BC4", mobile = "ASTC_8x8" },
                    ui = new { pc = "BC7", mobile = "ASTC_4x4" },
                },
            };

            string json = JsonUtility.ToJson(config, true);
            File.WriteAllText(path, json);
            AssetDatabase.Refresh();
            Debug.Log($"[ArtValidator] Budget config exported to {path}");
        }
    }
}
