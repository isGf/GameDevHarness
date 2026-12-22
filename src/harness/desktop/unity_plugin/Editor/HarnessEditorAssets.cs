using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using UnityEditor;
using UnityEngine;
using Request = GameDevHarness.UnityEditor.HarnessEditorCommands.Request;
using Response = GameDevHarness.UnityEditor.HarnessEditorCommands.Response;

namespace GameDevHarness.UnityEditor
{
    internal static class HarnessEditorAssets
    {
        internal static string AssetImportAction(Request request, Func<string, Action, Response> store)
        {
            var action = (request.action ?? "info").Trim().ToLowerInvariant();
            switch (action)
            {
                case "info": return AssetInfo(request);
                case "set_texture": return JsonUtility.ToJson(PreviewSetTexture(request, store));
                case "set_model": return JsonUtility.ToJson(PreviewSetModel(request, store));
                case "move": return JsonUtility.ToJson(PreviewMoveAsset(request, store));
                default:
                    throw new ArgumentException("action must be info, set_texture, set_model, or move.");
            }
        }

        private static string AssetInfo(Request request)
        {
            var assetPath = HarnessEditorCommands.AssetPath(request.asset_path);
            var importer = AssetImporter.GetAtPath(assetPath);
            if (importer == null)
                throw new ArgumentException("Asset not found or has no AssetImporter: " + assetPath);
            var mainAsset = AssetDatabase.LoadMainAssetAtPath(assetPath);
            var allAssets = AssetDatabase.LoadAllAssetsAtPath(assetPath);
            var subNames = new List<string>();
            if (allAssets != null)
            {
                foreach (var obj in allAssets)
                {
                    if (obj == null || obj == mainAsset)
                        continue;
                    if (subNames.Count >= 32)
                        break;
                    subNames.Add(obj.GetType().Name + ":" + obj.name);
                }
            }

            var result = new AssetImportInfo
            {
                asset_path = assetPath,
                guid = AssetDatabase.AssetPathToGUID(assetPath),
                main_type = mainAsset != null ? mainAsset.GetType().Name : "",
                importer_type = importer.GetType().Name,
                sub_assets = subNames.ToArray(),
            };

            if (importer is TextureImporter tex)
            {
                result.kind = "texture";
                result.texture_type = tex.textureType.ToString();
                result.sprite_mode = tex.spriteImportMode.ToString();
                result.pixels_per_unit = tex.spritePixelsPerUnit;
                result.srgb = tex.sRGBTexture;
                result.alpha_is_transparency = tex.alphaIsTransparency;
                result.mipmap_enabled = tex.mipmapEnabled;
                result.is_readable = tex.isReadable;
                result.filter_mode = tex.filterMode.ToString();
                result.wrap_mode = tex.wrapMode.ToString();
                result.max_size = tex.maxTextureSize;
                result.compression = tex.textureCompression.ToString();
            }
            else if (importer is ModelImporter model)
            {
                result.kind = "model";
                result.global_scale = model.globalScale;
                result.use_file_scale = model.useFileScale;
                result.bake_axis_conversion = model.bakeAxisConversion;
                result.add_collider = model.addCollider;
                result.is_readable = model.isReadable;
                result.import_cameras = model.importCameras;
                result.import_lights = model.importLights;
                result.mesh_compression = model.meshCompression.ToString();
                result.animation_type = model.animationType.ToString();
                result.material_import_mode = model.materialImportMode.ToString();
                result.generate_secondary_uv = model.generateSecondaryUV;
            }
            else
            {
                result.kind = "other";
            }

            return JsonUtility.ToJson(result);
        }

        private static Response PreviewSetTexture(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var assetPath = HarnessEditorCommands.AssetPath(request.asset_path);
            var tex = AssetImporter.GetAtPath(assetPath) as TextureImporter;
            if (tex == null)
                throw new ArgumentException("Target is not a TextureImporter asset: " + assetPath);

            var hasType = !string.IsNullOrWhiteSpace(request.texture_type);
            var hasSpriteMode = !string.IsNullOrWhiteSpace(request.sprite_mode);
            var hasFilter = !string.IsNullOrWhiteSpace(request.filter_mode);
            var hasWrap = !string.IsNullOrWhiteSpace(request.wrap_mode);
            var hasAny = hasType || hasSpriteMode || request.has_pixels_per_unit ||
                request.has_alpha_is_transparency || request.has_srgb || request.has_mipmap_enabled ||
                request.has_is_readable || hasFilter || hasWrap || request.has_max_size;
            if (!hasAny)
                throw new ArgumentException("Provide at least one TextureImporter setting to modify.");

            var newType = hasType ? ParseTextureType(request.texture_type) : tex.textureType;
            var newSpriteMode = hasSpriteMode ? ParseEnum<SpriteImportMode>(request.sprite_mode, "sprite_mode") : tex.spriteImportMode;
            var newFilter = hasFilter ? ParseEnum<FilterMode>(request.filter_mode, "filter_mode") : tex.filterMode;
            var newWrap = hasWrap ? ParseEnum<TextureWrapMode>(request.wrap_mode, "wrap_mode") : tex.wrapMode;
            if (request.has_pixels_per_unit && (request.pixels_per_unit <= 0f || float.IsNaN(request.pixels_per_unit) || float.IsInfinity(request.pixels_per_unit)))
                throw new ArgumentException("pixels_per_unit must be a positive number.");
            if (request.has_max_size && (request.max_size < 32 || request.max_size > 8192))
                throw new ArgumentException("max_size must be between 32 and 8192.");

            var lines = new List<string>
            {
                "操作 修改贴图导入设置 (TextureImporter)",
                "资产 " + assetPath,
            };
            if (hasType)
                lines.Add("textureType: " + tex.textureType + " -> " + newType);
            if (hasSpriteMode)
                lines.Add("spriteImportMode: " + tex.spriteImportMode + " -> " + newSpriteMode);
            if (request.has_pixels_per_unit)
                lines.Add("spritePixelsPerUnit: " + tex.spritePixelsPerUnit.ToString("G", CultureInfo.InvariantCulture) + " -> " + request.pixels_per_unit.ToString("G", CultureInfo.InvariantCulture));
            if (request.has_alpha_is_transparency)
                lines.Add("alphaIsTransparency: " + tex.alphaIsTransparency + " -> " + request.alpha_is_transparency);
            if (request.has_srgb)
                lines.Add("sRGBTexture: " + tex.sRGBTexture + " -> " + request.srgb);
            if (request.has_mipmap_enabled)
                lines.Add("mipmapEnabled: " + tex.mipmapEnabled + " -> " + request.mipmap_enabled);
            if (request.has_is_readable)
                lines.Add("isReadable: " + tex.isReadable + " -> " + request.is_readable);
            if (hasFilter)
                lines.Add("filterMode: " + tex.filterMode + " -> " + newFilter);
            if (hasWrap)
                lines.Add("wrapMode: " + tex.wrapMode + " -> " + newWrap);
            if (request.has_max_size)
                lines.Add("maxTextureSize: " + tex.maxTextureSize + " -> " + request.max_size);

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                var current = AssetImporter.GetAtPath(assetPath) as TextureImporter;
                if (current == null)
                    throw new InvalidOperationException("TextureImporter is no longer available: " + assetPath);
                if (hasType) current.textureType = newType;
                if (hasSpriteMode) current.spriteImportMode = newSpriteMode;
                if (request.has_pixels_per_unit) current.spritePixelsPerUnit = request.pixels_per_unit;
                if (request.has_alpha_is_transparency) current.alphaIsTransparency = request.alpha_is_transparency;
                if (request.has_srgb) current.sRGBTexture = request.srgb;
                if (request.has_mipmap_enabled) current.mipmapEnabled = request.mipmap_enabled;
                if (request.has_is_readable) current.isReadable = request.is_readable;
                if (hasFilter) current.filterMode = newFilter;
                if (hasWrap) current.wrapMode = newWrap;
                if (request.has_max_size) current.maxTextureSize = request.max_size;
                current.SaveAndReimport();
            });
        }

        private static Response PreviewSetModel(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var assetPath = HarnessEditorCommands.AssetPath(request.asset_path);
            var model = AssetImporter.GetAtPath(assetPath) as ModelImporter;
            if (model == null)
                throw new ArgumentException("Target is not a ModelImporter asset (e.g. .fbx/.obj/.glb): " + assetPath);

            var hasCompression = !string.IsNullOrWhiteSpace(request.mesh_compression);
            var hasAnim = !string.IsNullOrWhiteSpace(request.animation_type);
            var hasMatMode = !string.IsNullOrWhiteSpace(request.material_import_mode);
            var hasAny = request.has_global_scale || request.has_use_file_scale || request.has_bake_axis_conversion ||
                request.has_add_collider || request.has_is_readable || request.has_import_cameras ||
                request.has_import_lights || hasCompression || hasAnim || hasMatMode;
            if (!hasAny)
                throw new ArgumentException("Provide at least one ModelImporter setting to modify.");

            if (request.has_global_scale && (request.global_scale <= 0f || float.IsNaN(request.global_scale) || float.IsInfinity(request.global_scale)))
                throw new ArgumentException("global_scale must be a positive number.");
            var newCompression = hasCompression ? ParseEnum<ModelImporterMeshCompression>(request.mesh_compression, "mesh_compression") : model.meshCompression;
            var newAnim = hasAnim ? ParseEnum<ModelImporterAnimationType>(request.animation_type, "animation_type") : model.animationType;
            var newMatMode = hasMatMode ? ParseEnum<ModelImporterMaterialImportMode>(request.material_import_mode, "material_import_mode") : model.materialImportMode;

            var lines = new List<string>
            {
                "操作 修改模型导入设置 (ModelImporter)",
                "资产 " + assetPath,
            };
            if (request.has_global_scale)
                lines.Add("globalScale: " + model.globalScale.ToString("G", CultureInfo.InvariantCulture) + " -> " + request.global_scale.ToString("G", CultureInfo.InvariantCulture));
            if (request.has_use_file_scale)
                lines.Add("useFileScale: " + model.useFileScale + " -> " + request.use_file_scale);
            if (request.has_bake_axis_conversion)
                lines.Add("bakeAxisConversion: " + model.bakeAxisConversion + " -> " + request.bake_axis_conversion);
            if (request.has_add_collider)
                lines.Add("addCollider: " + model.addCollider + " -> " + request.add_collider);
            if (request.has_is_readable)
                lines.Add("isReadable: " + model.isReadable + " -> " + request.is_readable);
            if (request.has_import_cameras)
                lines.Add("importCameras: " + model.importCameras + " -> " + request.import_cameras);
            if (request.has_import_lights)
                lines.Add("importLights: " + model.importLights + " -> " + request.import_lights);
            if (hasCompression)
                lines.Add("meshCompression: " + model.meshCompression + " -> " + newCompression);
            if (hasAnim)
                lines.Add("animationType: " + model.animationType + " -> " + newAnim);
            if (hasMatMode)
                lines.Add("materialImportMode: " + model.materialImportMode + " -> " + newMatMode);

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                var current = AssetImporter.GetAtPath(assetPath) as ModelImporter;
                if (current == null)
                    throw new InvalidOperationException("ModelImporter is no longer available: " + assetPath);
                if (request.has_global_scale) current.globalScale = request.global_scale;
                if (request.has_use_file_scale) current.useFileScale = request.use_file_scale;
                if (request.has_bake_axis_conversion) current.bakeAxisConversion = request.bake_axis_conversion;
                if (request.has_add_collider) current.addCollider = request.add_collider;
                if (request.has_is_readable) current.isReadable = request.is_readable;
                if (request.has_import_cameras) current.importCameras = request.import_cameras;
                if (request.has_import_lights) current.importLights = request.import_lights;
                if (hasCompression) current.meshCompression = newCompression;
                if (hasAnim) current.animationType = newAnim;
                if (hasMatMode) current.materialImportMode = newMatMode;
                current.SaveAndReimport();
            });
        }

        private static Response PreviewMoveAsset(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var srcPath = HarnessEditorCommands.AssetPath(request.asset_path);
            var dstPath = HarnessEditorCommands.AssetPath(request.destination_path);
            if (string.Equals(srcPath, dstPath, StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("destination_path must differ from asset_path.");
            if (string.IsNullOrEmpty(AssetDatabase.AssetPathToGUID(srcPath)))
                throw new ArgumentException("Source asset not found: " + srcPath);
            if (!string.IsNullOrEmpty(AssetDatabase.AssetPathToGUID(dstPath)))
                throw new ArgumentException("An asset already exists at destination_path: " + dstPath);

            var destDir = Path.GetDirectoryName(dstPath)?.Replace('\\', '/');
            if (!string.IsNullOrEmpty(destDir) && AssetDatabase.IsValidFolder(destDir))
            {
                var validation = AssetDatabase.ValidateMoveAsset(srcPath, dstPath);
                if (!string.IsNullOrEmpty(validation))
                    throw new ArgumentException("Cannot move asset: " + validation);
            }

            var preview = string.Join("\n", new[]
            {
                "操作 安全移动/重命名资产（自动保留 .meta 与 GUID 引用）",
                "源路径 " + srcPath,
                "目标路径 " + dstPath,
            });

            return store(preview, () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                if (string.IsNullOrEmpty(AssetDatabase.AssetPathToGUID(srcPath)))
                    throw new InvalidOperationException("Source asset no longer exists: " + srcPath);
                if (!string.IsNullOrEmpty(AssetDatabase.AssetPathToGUID(dstPath)))
                    throw new InvalidOperationException("Target asset already exists: " + dstPath);
                EnsureAssetFolderExists(destDir);
                var error = AssetDatabase.MoveAsset(srcPath, dstPath);
                if (!string.IsNullOrEmpty(error))
                    throw new InvalidOperationException("AssetDatabase.MoveAsset failed: " + error);
                AssetDatabase.SaveAssets();
            });
        }

        private static void EnsureAssetFolderExists(string folder)
        {
            if (string.IsNullOrEmpty(folder) || folder == "Assets" || AssetDatabase.IsValidFolder(folder))
                return;
            var parts = folder.Split('/');
            var current = parts[0];
            for (var i = 1; i < parts.Length; i++)
            {
                var next = current + "/" + parts[i];
                if (!AssetDatabase.IsValidFolder(next))
                    AssetDatabase.CreateFolder(current, parts[i]);
                current = next;
            }
        }

        private static TextureImporterType ParseTextureType(string raw)
        {
            var token = raw.Trim();
            if (string.Equals(token, "sprite", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(token, "sprite2d", StringComparison.OrdinalIgnoreCase))
                return TextureImporterType.Sprite;
            if (string.Equals(token, "normal", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(token, "normalmap", StringComparison.OrdinalIgnoreCase))
                return TextureImporterType.NormalMap;
            if (string.Equals(token, "gui", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(token, "editorgui", StringComparison.OrdinalIgnoreCase))
                return TextureImporterType.GUI;
            return ParseEnum<TextureImporterType>(token, "texture_type");
        }

        private static T ParseEnum<T>(string raw, string fieldName) where T : struct
        {
            if (Enum.TryParse<T>(raw.Trim(), ignoreCase: true, out var parsed) && Enum.IsDefined(typeof(T), parsed))
                return parsed;
            throw new ArgumentException("Invalid " + fieldName + ": \"" + raw + "\". Allowed: " + string.Join(", ", Enum.GetNames(typeof(T))));
        }

        [Serializable]
        private sealed class AssetImportInfo
        {
            public string asset_path;
            public string guid;
            public string kind;
            public string main_type;
            public string importer_type;
            public string[] sub_assets;
            public string texture_type;
            public string sprite_mode;
            public float pixels_per_unit;
            public bool srgb;
            public bool alpha_is_transparency;
            public bool mipmap_enabled;
            public bool is_readable;
            public string filter_mode;
            public string wrap_mode;
            public int max_size;
            public string compression;
            public float global_scale;
            public bool use_file_scale;
            public bool bake_axis_conversion;
            public bool add_collider;
            public bool import_cameras;
            public bool import_lights;
            public string mesh_compression;
            public string animation_type;
            public string material_import_mode;
            public bool generate_secondary_uv;
        }
    }
}
