using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEditorInternal;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.SceneManagement;
#if UNITY_INCLUDE_TESTS
using UnityEditor.TestTools.TestRunner.Api;
#endif
using Request = HarnessWK.UnityEditor.HarnessEditorCommands.Request;
using Response = HarnessWK.UnityEditor.HarnessEditorCommands.Response;
using Object = UnityEngine.Object;

namespace HarnessWK.UnityEditor
{
    internal static class HarnessEditorExtras
    {
        private static readonly HashSet<string> BlockedMenuItems = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "File/Exit",
            "File/Quit",
            "File/New Project...",
            "File/Open Project...",
            "Assets/Delete",
            "Edit/Delete",
        };

        internal static string SelectObject(string root, Request request)
        {
            if (request.clear)
            {
                Selection.objects = Array.Empty<Object>();
                Selection.activeObject = null;
                ForceRefreshInspector();
                return JsonUtility.ToJson(new SelectResult
                {
                    selected = false,
                    kind = "cleared",
                    project = root,
                });
            }

            if (!string.IsNullOrEmpty(request.asset_path))
            {
                var assetPath = HarnessEditorCommands.AssetPath(request.asset_path);
                var asset = AssetDatabase.LoadMainAssetAtPath(assetPath);
                if (asset == null)
                    throw new ArgumentException("Asset not found: " + assetPath);
                Selection.objects = new[] { asset };
                Selection.activeObject = asset;
                if (request.ping)
                    EditorGUIUtility.PingObject(asset);
                ForceRefreshInspector();
                return JsonUtility.ToJson(new SelectResult
                {
                    selected = true,
                    kind = "asset",
                    project = root,
                    asset_path = assetPath,
                    target = asset.name,
                    pinged = request.ping,
                });
            }

            GameObject target = null;
            if (!string.IsNullOrEmpty(request.object_id))
            {
                if (!string.IsNullOrEmpty(request.scope) && !string.IsNullOrEmpty(request.path))
                {
                    target = HarnessEditorOperations.ResolveTarget(request, write: false);
                }
                else
                {
                    if (!int.TryParse(request.object_id, NumberStyles.Integer, CultureInfo.InvariantCulture, out var id) ||
                        !(EditorUtility.InstanceIDToObject(id) is GameObject found) ||
                        EditorUtility.IsPersistent(found))
                        throw new ArgumentException("GameObject not found for object_id: " + request.object_id);
                    target = found;
                }
            }
            else if (!string.IsNullOrWhiteSpace(request.name_contains))
            {
                target = FindUniqueGameObject(request);
            }
            else
            {
                throw new ArgumentException("Specify object_id, name_contains, asset_path, or clear=true.");
            }

            Selection.objects = new Object[] { target };
            Selection.activeGameObject = target;
            if (request.ping)
                EditorGUIUtility.PingObject(target);

            var focused = false;
            if (request.focus_scene_view)
            {
                var sv = SceneView.lastActiveSceneView;
                if (sv != null)
                {
                    sv.FrameSelected();
                    sv.Repaint();
                    focused = true;
                }
            }
            ForceRefreshInspector();

            var selectionToken = HarnessEditorCommands.RegisterSelection(target);
            var stage = PrefabStageUtility.GetPrefabStage(target);
            return JsonUtility.ToJson(new SelectResult
            {
                selected = true,
                kind = "game_object",
                project = root,
                scene = stage != null ? stage.assetPath : target.scene.path,
                object_id = HarnessEditorOperations.Id(target),
                target = HarnessSceneEdit.HierarchyPath(target),
                selection = selectionToken,
                focused_scene_view = focused,
                pinged = request.ping,
            });
        }

        private static GameObject FindUniqueGameObject(Request request)
        {
            var needle = request.name_contains.Trim();
            var candidates = new List<GameObject>();
            if (!string.IsNullOrEmpty(request.scope) && !string.IsNullOrEmpty(request.path))
            {
                candidates.AddRange(HarnessEditorOperations.Walk(HarnessEditorOperations.Roots(request, write: false)));
            }
            else
            {
                var stage = PrefabStageUtility.GetCurrentPrefabStage();
                if (stage != null && stage.prefabContentsRoot != null &&
                    (string.IsNullOrEmpty(request.scope) || request.scope == "prefab_asset"))
                {
                    candidates.AddRange(HarnessEditorOperations.Walk(new[] { stage.prefabContentsRoot }));
                }
                else
                {
                    for (var i = 0; i < SceneManager.sceneCount; i++)
                    {
                        var scene = SceneManager.GetSceneAt(i);
                        if (!scene.isLoaded || EditorSceneManager.IsPreviewScene(scene))
                            continue;
                        if (!string.IsNullOrEmpty(request.path) &&
                            !string.Equals(scene.path, request.path, StringComparison.OrdinalIgnoreCase))
                            continue;
                        candidates.AddRange(HarnessEditorOperations.Walk(scene.GetRootGameObjects()));
                    }
                }
            }

            var exact = new List<GameObject>();
            var partial = new List<GameObject>();
            foreach (var obj in candidates)
            {
                if (string.Equals(obj.name, needle, StringComparison.OrdinalIgnoreCase))
                    exact.Add(obj);
                if (obj.name.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0 ||
                    HarnessSceneEdit.HierarchyPath(obj).IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0)
                    partial.Add(obj);
            }

            var chosen = exact.Count > 0 ? exact : partial;
            if (chosen.Count == 0)
                throw new ArgumentException("No GameObject matched: " + needle);
            if (chosen.Count > 1)
            {
                var sample = new List<string>();
                for (var i = 0; i < Math.Min(8, chosen.Count); i++)
                    sample.Add(HarnessSceneEdit.HierarchyPath(chosen[i]) + " (id=" + HarnessEditorOperations.Id(chosen[i]) + ")");
                throw new ArgumentException(
                    "Multiple GameObjects matched \"" + needle + "\". Pass an exact object_id: " + string.Join("; ", sample));
            }
            return chosen[0];
        }

        private static void ForceRefreshInspector()
        {
            ActiveEditorTracker.sharedTracker.ForceRebuild();
            InternalEditorUtility.RepaintAllViews();
        }

        internal static string ProjectInfo()
        {
            var pipelineAsset = QualitySettings.renderPipeline != null
                ? QualitySettings.renderPipeline
                : GraphicsSettings.defaultRenderPipeline;
            string pipelineName;
            if (pipelineAsset == null)
            {
                pipelineName = "Built-in";
            }
            else
            {
                var typeName = pipelineAsset.GetType().Name;
                if (typeName.IndexOf("Universal", StringComparison.OrdinalIgnoreCase) >= 0)
                    pipelineName = "URP (" + typeName + ")";
                else if (typeName.IndexOf("HD", StringComparison.OrdinalIgnoreCase) >= 0 ||
                         typeName.IndexOf("HighDefinition", StringComparison.OrdinalIgnoreCase) >= 0)
                    pipelineName = "HDRP (" + typeName + ")";
                else
                    pipelineName = typeName;
            }

            var layers = new List<LayerInfo>();
            for (var i = 0; i < 32; i++)
            {
                var name = LayerMask.LayerToName(i);
                if (!string.IsNullOrEmpty(name))
                    layers.Add(new LayerInfo { index = i, name = name });
            }

            var info = new ProjectInfoResult
            {
                unity_version = Application.unityVersion,
                product_name = PlayerSettings.productName,
                active_build_target = EditorUserBuildSettings.activeBuildTarget.ToString(),
                render_pipeline = pipelineName,
                is_playing = EditorApplication.isPlayingOrWillChangePlaymode,
                is_compiling = EditorApplication.isCompiling,
                loaded_scenes = CollectLoadedScenes(),
                prefab_stage = CollectPrefabStage(),
                build_scenes = CollectBuildScenes(),
                tags = InternalEditorUtility.tags,
                layers = layers.ToArray(),
            };
            return JsonUtility.ToJson(info);
        }

        internal static string FindAssets(Request request)
        {
            var folder = string.IsNullOrWhiteSpace(request.folder)
                ? "Assets"
                : request.folder.Trim().Replace('\\', '/').TrimEnd('/');
            if (folder != "Assets")
                folder = HarnessEditorCommands.AssetPath(folder);
            if (!AssetDatabase.IsValidFolder(folder))
                throw new ArgumentException("Folder not found: " + folder);

            var filter = request.filter ?? "";
            var includeFolders = filter.IndexOf("t:Folder", StringComparison.OrdinalIgnoreCase) >= 0;
            var guids = AssetDatabase.FindAssets(filter, new[] { folder });
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var matched = new List<AssetEntry>();

            foreach (var guid in guids)
            {
                if (!seen.Add(guid))
                    continue;
                var assetPath = AssetDatabase.GUIDToAssetPath(guid);
                if (string.IsNullOrEmpty(assetPath) ||
                    assetPath.StartsWith("Assets/HarnessWK/", StringComparison.OrdinalIgnoreCase))
                    continue;
                if (!includeFolders && AssetDatabase.IsValidFolder(assetPath))
                    continue;
                var assetType = AssetDatabase.GetMainAssetTypeAtPath(assetPath);
                matched.Add(new AssetEntry
                {
                    asset_path = assetPath,
                    name = Path.GetFileNameWithoutExtension(assetPath),
                    guid = guid,
                    type = assetType != null ? assetType.Name : "Object",
                });
            }

            matched.Sort((a, b) => string.Compare(a.asset_path, b.asset_path, StringComparison.OrdinalIgnoreCase));
            var offset = Math.Max(0, request.offset);
            var limit = request.max_results > 0 ? Math.Min(request.max_results, 100) : 50;
            var page = new List<AssetEntry>();
            for (var i = offset; i < matched.Count && page.Count < limit; i++)
                page.Add(matched[i]);

            return JsonUtility.ToJson(new FindAssetsResult
            {
                folder = folder,
                filter = filter,
                total_count = matched.Count,
                next_offset = offset + page.Count < matched.Count ? offset + page.Count : -1,
                items = page.ToArray(),
            });
        }

        internal static string SceneAction(Request request)
        {
            var action = (request.action ?? "list").Trim().ToLowerInvariant();
            switch (action)
            {
                case "list":
                    return JsonUtility.ToJson(new SceneResult
                    {
                        action = "list",
                        loaded_scenes = CollectLoadedScenes(),
                        prefab_stage = CollectPrefabStage(),
                        build_scenes = CollectBuildScenes(),
                    });

                case "open":
                {
                    HarnessEditorOperations.ValidateEditMode();
                    var scenePath = HarnessEditorCommands.AssetPath(request.path);
                    if (!scenePath.EndsWith(".unity", StringComparison.OrdinalIgnoreCase) ||
                        AssetDatabase.LoadAssetAtPath<SceneAsset>(scenePath) == null)
                        throw new ArgumentException("Scene asset not found: " + scenePath);

                    var additive = string.Equals(request.mode, "additive", StringComparison.OrdinalIgnoreCase);
                    if (!additive)
                    {
                        EnsureCleanOrSaveBeforeSwitch(request.save_current);
                        if (PrefabStageUtility.GetCurrentPrefabStage() != null)
                            StageUtility.GoToMainStage();
                    }

                    var opened = EditorSceneManager.OpenScene(
                        scenePath,
                        additive ? OpenSceneMode.Additive : OpenSceneMode.Single);
                    return JsonUtility.ToJson(new SceneResult
                    {
                        action = "open",
                        path = opened.path,
                        mode = additive ? "additive" : "single",
                        loaded_scenes = CollectLoadedScenes(),
                        prefab_stage = CollectPrefabStage(),
                    });
                }

                case "save":
                {
                    HarnessEditorOperations.ValidateEditMode();
                    var stage = PrefabStageUtility.GetCurrentPrefabStage();
                    if (stage != null && (string.IsNullOrEmpty(request.path) ||
                        string.Equals(stage.assetPath, request.path, StringComparison.OrdinalIgnoreCase)))
                    {
                        SavePrefabStage(stage);
                        return JsonUtility.ToJson(new SceneResult
                        {
                            action = "save",
                            path = stage.assetPath,
                            saved = true,
                            loaded_scenes = CollectLoadedScenes(),
                            prefab_stage = CollectPrefabStage(),
                        });
                    }

                    if (!string.IsNullOrEmpty(request.path))
                    {
                        var scenePath = HarnessEditorCommands.AssetPath(request.path);
                        var scene = SceneManager.GetSceneByPath(scenePath);
                        if (!scene.IsValid() || !scene.isLoaded)
                            throw new ArgumentException("Loaded scene not found: " + scenePath);
                        if (!EditorSceneManager.SaveScene(scene))
                            throw new InvalidOperationException("Unity failed to save scene: " + scenePath);
                        return JsonUtility.ToJson(new SceneResult
                        {
                            action = "save",
                            path = scene.path,
                            saved = true,
                            loaded_scenes = CollectLoadedScenes(),
                            prefab_stage = CollectPrefabStage(),
                        });
                    }

                    var active = SceneManager.GetActiveScene();
                    if (!active.IsValid() || string.IsNullOrEmpty(active.path))
                        throw new InvalidOperationException("Active scene has not been saved to an Assets path yet.");
                    if (!EditorSceneManager.SaveOpenScenes())
                        throw new InvalidOperationException("Unity failed to save open scenes.");
                    return JsonUtility.ToJson(new SceneResult
                    {
                        action = "save",
                        path = active.path,
                        saved = true,
                        loaded_scenes = CollectLoadedScenes(),
                        prefab_stage = CollectPrefabStage(),
                    });
                }

                case "open_prefab":
                {
                    HarnessEditorOperations.ValidateEditMode();
                    var prefabPath = HarnessEditorCommands.AssetPath(request.path);
                    if (!prefabPath.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase))
                        throw new ArgumentException("Specify an Assets/*.prefab path.");
                    var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(prefabPath);
                    if (prefab == null)
                        throw new ArgumentException("Prefab asset not found: " + prefabPath);
                    if (!AssetDatabase.OpenAsset(prefab))
                        throw new InvalidOperationException("Unity could not open Prefab Mode for: " + prefabPath);
                    ForceRefreshInspector();
                    return JsonUtility.ToJson(new SceneResult
                    {
                        action = "open_prefab",
                        path = prefabPath,
                        loaded_scenes = CollectLoadedScenes(),
                        prefab_stage = CollectPrefabStage(),
                    });
                }

                case "close_prefab":
                {
                    HarnessEditorOperations.ValidateEditMode();
                    var stage = PrefabStageUtility.GetCurrentPrefabStage();
                    if (stage == null)
                    {
                        return JsonUtility.ToJson(new SceneResult
                        {
                            action = "close_prefab",
                            loaded_scenes = CollectLoadedScenes(),
                            prefab_stage = CollectPrefabStage(),
                        });
                    }
                    if (stage.scene.isDirty)
                    {
                        if (request.save_current)
                            SavePrefabStage(stage);
                        else
                            throw new InvalidOperationException(
                                "Prefab Mode has unsaved changes (" + stage.assetPath + "). Save first or pass save_current=true.");
                    }
                    StageUtility.GoToMainStage();
                    ForceRefreshInspector();
                    return JsonUtility.ToJson(new SceneResult
                    {
                        action = "close_prefab",
                        path = stage.assetPath,
                        loaded_scenes = CollectLoadedScenes(),
                        prefab_stage = CollectPrefabStage(),
                    });
                }

                default:
                    throw new ArgumentException("action must be list, open, save, open_prefab, or close_prefab.");
            }
        }

        private static void EnsureCleanOrSaveBeforeSwitch(bool saveCurrent)
        {
            var dirty = new List<string>();
            var stage = PrefabStageUtility.GetCurrentPrefabStage();
            if (stage != null && stage.scene.isDirty)
                dirty.Add("Prefab:" + stage.assetPath);
            for (var i = 0; i < SceneManager.sceneCount; i++)
            {
                var scene = SceneManager.GetSceneAt(i);
                if (scene.isLoaded && !EditorSceneManager.IsPreviewScene(scene) && scene.isDirty)
                    dirty.Add(string.IsNullOrEmpty(scene.path) ? scene.name : scene.path);
            }
            if (dirty.Count == 0)
                return;
            if (!saveCurrent)
                throw new InvalidOperationException(
                    "Unsaved changes exist in: " + string.Join(", ", dirty) +
                    ". Save first or pass save_current=true.");
            if (stage != null && stage.scene.isDirty)
                SavePrefabStage(stage);
            if (!EditorSceneManager.SaveOpenScenes())
                throw new InvalidOperationException("Unity failed to save current open scenes before switching.");
        }

        private static void SavePrefabStage(PrefabStage stage)
        {
            var saveMethod = typeof(PrefabStage).GetMethod(
                "SavePrefab",
                BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            if (saveMethod != null && saveMethod.GetParameters().Length == 0)
            {
                var result = saveMethod.Invoke(stage, null);
                if (result is bool ok && !ok)
                    throw new InvalidOperationException("Unity failed to save Prefab: " + stage.assetPath);
                return;
            }
            PrefabUtility.SaveAsPrefabAsset(stage.prefabContentsRoot, stage.assetPath, out var saved);
            if (!saved)
                throw new InvalidOperationException("Unity failed to save Prefab: " + stage.assetPath);
            var clearMethod = typeof(PrefabStage).GetMethod(
                "ClearDirtiness",
                BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            clearMethod?.Invoke(stage, null);
        }

        internal static Response PreviewRectTransform(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var hasAny = request.has_anchored_position || request.has_size_delta ||
                         request.has_anchor_min || request.has_anchor_max || request.has_pivot ||
                         request.has_offset_min || request.has_offset_max ||
                         request.has_euler || request.has_scale;
            if (!hasAny)
                throw new ArgumentException("Provide at least one RectTransform property to modify.");

            var target = HarnessEditorOperations.ResolveTarget(request, write: true);
            var rt = target.GetComponent<RectTransform>();
            if (rt == null)
                throw new ArgumentException("Target does not have a RectTransform. Use unity_preview_transform instead.");

            var location = HarnessSceneEdit.HierarchyPath(target);
            var scope = HarnessEditorOperations.DescribeScope(request, target);
            var beforeAnchored = rt.anchoredPosition;
            var beforeSize = rt.sizeDelta;
            var beforeAnchorMin = rt.anchorMin;
            var beforeAnchorMax = rt.anchorMax;
            var beforePivot = rt.pivot;
            var beforeOffsetMin = rt.offsetMin;
            var beforeOffsetMax = rt.offsetMax;
            var beforeEuler = rt.localEulerAngles;
            var beforeScale = rt.localScale;

            var lines = new List<string> { "操作 编辑 RectTransform", scope, "对象 " + location };
            if (request.has_anchor_min)
                lines.Add("anchorMin " + FormatVec2(beforeAnchorMin) + " -> " + FormatVec2(request.anchor_min.Vector));
            if (request.has_anchor_max)
                lines.Add("anchorMax " + FormatVec2(beforeAnchorMax) + " -> " + FormatVec2(request.anchor_max.Vector));
            if (request.has_pivot)
                lines.Add("pivot " + FormatVec2(beforePivot) + " -> " + FormatVec2(request.pivot.Vector));
            if (request.has_anchored_position)
                lines.Add("anchoredPosition " + FormatVec2(beforeAnchored) + " -> " + FormatVec2(request.anchored_position.Vector));
            if (request.has_size_delta)
                lines.Add("sizeDelta " + FormatVec2(beforeSize) + " -> " + FormatVec2(request.size_delta.Vector));
            if (request.has_offset_min)
                lines.Add("offsetMin " + FormatVec2(beforeOffsetMin) + " -> " + FormatVec2(request.offset_min.Vector));
            if (request.has_offset_max)
                lines.Add("offsetMax " + FormatVec2(beforeOffsetMax) + " -> " + FormatVec2(request.offset_max.Vector));
            if (request.has_euler)
                lines.Add("局部旋转 " + HarnessEditorOperations.FormatPosition(beforeEuler) + " -> " + HarnessEditorOperations.FormatPosition(request.euler.Vector));
            if (request.has_scale)
                lines.Add("局部缩放 " + HarnessEditorOperations.FormatPosition(beforeScale) + " -> " + HarnessEditorOperations.FormatPosition(request.scale.Vector));

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateCurrent(request, target, location, scope);
                if (request.has_anchored_position && rt.anchoredPosition != beforeAnchored) throw HarnessEditorOperations.Stale();
                if (request.has_size_delta && rt.sizeDelta != beforeSize) throw HarnessEditorOperations.Stale();
                if (request.has_anchor_min && rt.anchorMin != beforeAnchorMin) throw HarnessEditorOperations.Stale();
                if (request.has_anchor_max && rt.anchorMax != beforeAnchorMax) throw HarnessEditorOperations.Stale();
                if (request.has_pivot && rt.pivot != beforePivot) throw HarnessEditorOperations.Stale();
                if (request.has_offset_min && rt.offsetMin != beforeOffsetMin) throw HarnessEditorOperations.Stale();
                if (request.has_offset_max && rt.offsetMax != beforeOffsetMax) throw HarnessEditorOperations.Stale();
                if (request.has_euler && rt.localEulerAngles != beforeEuler) throw HarnessEditorOperations.Stale();
                if (request.has_scale && rt.localScale != beforeScale) throw HarnessEditorOperations.Stale();

                HarnessEditorOperations.Edit(() =>
                {
                    Undo.RecordObject(rt, "HarnessWK Edit RectTransform");
                    if (request.has_anchor_min) rt.anchorMin = request.anchor_min.Vector;
                    if (request.has_anchor_max) rt.anchorMax = request.anchor_max.Vector;
                    if (request.has_pivot) rt.pivot = request.pivot.Vector;
                    if (request.has_anchored_position) rt.anchoredPosition = request.anchored_position.Vector;
                    if (request.has_size_delta) rt.sizeDelta = request.size_delta.Vector;
                    if (request.has_offset_min) rt.offsetMin = request.offset_min.Vector;
                    if (request.has_offset_max) rt.offsetMax = request.offset_max.Vector;
                    if (request.has_euler) rt.localEulerAngles = request.euler.Vector;
                    if (request.has_scale) rt.localScale = request.scale.Vector;
                    HarnessEditorOperations.RecordOverride(rt);
                    EditorUtility.SetDirty(rt);
                });
                InternalEditorUtility.RepaintAllViews();
            });
        }

        internal static Response PreviewObjectMeta(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            if (!request.has_name && !request.has_tag && !request.has_layer && !request.has_is_static)
                throw new ArgumentException("Provide at least one of name, tag, layer, or is_static.");

            var target = HarnessEditorOperations.ResolveTarget(request, write: true);
            var location = HarnessSceneEdit.HierarchyPath(target);
            var scope = HarnessEditorOperations.DescribeScope(request, target);

            string newName = null;
            if (request.has_name)
            {
                newName = (request.name ?? "").Trim();
                if (newName.Length == 0 || newName.Length > 128 || newName.IndexOf('/') >= 0)
                    throw new ArgumentException("Provide a valid GameObject name (1-128 chars, without '/').");
            }

            string newTag = null;
            if (request.has_tag)
            {
                newTag = (request.tag ?? "").Trim();
                var tags = InternalEditorUtility.tags;
                if (Array.IndexOf(tags, newTag) < 0)
                    throw new ArgumentException("Unknown tag \"" + newTag + "\". Available tags: " + string.Join(", ", tags));
            }

            var newLayer = -1;
            string newLayerLabel = null;
            if (request.has_layer)
            {
                var rawLayer = (request.layer ?? "").Trim();
                if (int.TryParse(rawLayer, NumberStyles.Integer, CultureInfo.InvariantCulture, out var idx))
                {
                    if (idx < 0 || idx > 31)
                        throw new ArgumentException("Layer index must be between 0 and 31.");
                    newLayer = idx;
                }
                else
                {
                    newLayer = LayerMask.NameToLayer(rawLayer);
                    if (newLayer < 0)
                        throw new ArgumentException("Unknown layer \"" + rawLayer + "\". Query unity_project_info for available layers.");
                }
                var resolvedName = LayerMask.LayerToName(newLayer);
                newLayerLabel = string.IsNullOrEmpty(resolvedName) ? newLayer.ToString(CultureInfo.InvariantCulture) : (resolvedName + " (" + newLayer + ")");
            }

            var beforeName = target.name;
            var beforeTag = target.tag;
            var beforeLayer = target.layer;
            var beforeStatic = target.isStatic;
            var beforeLayerName = LayerMask.LayerToName(beforeLayer);
            var beforeLayerLabel = string.IsNullOrEmpty(beforeLayerName)
                ? beforeLayer.ToString(CultureInfo.InvariantCulture)
                : (beforeLayerName + " (" + beforeLayer + ")");

            var lines = new List<string> { "操作 修改对象属性", scope, "对象 " + location };
            if (request.has_name) lines.Add("名称 " + beforeName + " -> " + newName);
            if (request.has_tag) lines.Add("Tag " + beforeTag + " -> " + newTag);
            if (request.has_layer) lines.Add("Layer " + beforeLayerLabel + " -> " + newLayerLabel + (request.include_children ? "（含子物体）" : ""));
            if (request.has_is_static) lines.Add("Static " + beforeStatic + " -> " + request.is_static + (request.include_children ? "（含子物体）" : ""));

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateCurrent(request, target, location, scope);
                if (request.has_name && target.name != beforeName) throw HarnessEditorOperations.Stale();
                if (request.has_tag && target.tag != beforeTag) throw HarnessEditorOperations.Stale();
                if (request.has_layer && target.layer != beforeLayer) throw HarnessEditorOperations.Stale();
                if (request.has_is_static && target.isStatic != beforeStatic) throw HarnessEditorOperations.Stale();

                HarnessEditorOperations.Edit(() =>
                {
                    Undo.RecordObject(target, "HarnessWK Edit Object Metadata");
                    if (request.has_name) target.name = newName;
                    if (request.has_tag) target.tag = newTag;
                    if (request.has_layer) target.layer = newLayer;
                    if (request.has_is_static) target.isStatic = request.is_static;
                    HarnessEditorOperations.RecordOverride(target);
                    EditorUtility.SetDirty(target);

                    if (request.include_children && (request.has_layer || request.has_is_static))
                    {
                        foreach (var child in target.GetComponentsInChildren<Transform>(true))
                        {
                            if (child.gameObject == target) continue;
                            Undo.RecordObject(child.gameObject, "HarnessWK Edit Child Metadata");
                            if (request.has_layer) child.gameObject.layer = newLayer;
                            if (request.has_is_static) child.gameObject.isStatic = request.is_static;
                            HarnessEditorOperations.RecordOverride(child.gameObject);
                            EditorUtility.SetDirty(child.gameObject);
                        }
                    }
                });
                InternalEditorUtility.RepaintAllViews();
            });
        }

        internal static Type ResolveComponentType(string typeName)
        {
            var query = (typeName ?? "").Trim();
            if (query.Length == 0)
                throw new ArgumentException("Provide a non-empty component_type.");

            var exactFull = new List<Type>();
            var exactShort = new List<Type>();
            foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type[] types;
                try
                {
                    types = assembly.GetTypes();
                }
                catch (ReflectionTypeLoadException ex)
                {
                    types = ex.Types;
                }
                catch
                {
                    continue;
                }
                if (types == null) continue;
                foreach (var t in types)
                {
                    if (t == null || t.IsAbstract || t.ContainsGenericParameters || !typeof(Component).IsAssignableFrom(t))
                        continue;
                    if (t == typeof(Transform) || t == typeof(RectTransform) || t == typeof(Component) ||
                        t == typeof(Behaviour) || t == typeof(MonoBehaviour))
                        continue;
                    if (string.Equals(t.FullName, query, StringComparison.OrdinalIgnoreCase))
                        exactFull.Add(t);
                    else if (string.Equals(t.Name, query, StringComparison.OrdinalIgnoreCase))
                        exactShort.Add(t);
                }
            }

            if (exactFull.Count == 1)
                return exactFull[0];
            if (exactShort.Count == 1)
                return exactShort[0];
            if (exactShort.Count > 1)
            {
                var preferred = exactShort.FindAll(t =>
                    t.Namespace != null && (
                        t.Namespace == "UnityEngine" ||
                        t.Namespace == "UnityEngine.UI" ||
                        t.Namespace == "TMPro"));
                if (preferred.Count == 1)
                    return preferred[0];
                var names = new List<string>();
                for (var i = 0; i < Math.Min(8, exactShort.Count); i++)
                    names.Add(exactShort[i].FullName);
                throw new ArgumentException("Ambiguous component_type \"" + query + "\". Specify full type name: " + string.Join(", ", names));
            }
            throw new ArgumentException("Component type not found: " + query);
        }

        internal static string ExecuteMenuItem(Request request)
        {
            var menuPath = (request.menu_path ?? "").Trim();
            if (menuPath.Length == 0)
                throw new ArgumentException("Specify a non-empty menu_path (e.g. \"Tools/MyTool\").");
            if (BlockedMenuItems.Contains(menuPath))
                throw new InvalidOperationException("Menu item is blocked for safety: " + menuPath);

            var executed = EditorApplication.ExecuteMenuItem(menuPath);
            return JsonUtility.ToJson(new MenuResult
            {
                executed = executed,
                menu_path = menuPath,
                note = executed ? "" : "Menu item was not found or is currently disabled.",
            });
        }

        internal static string RunTests(Request request)
        {
#if UNITY_INCLUDE_TESTS
            var action = (request.action ?? "run").Trim().ToLowerInvariant();
            if (action == "status")
                return JsonUtility.ToJson(TestRunState.Snapshot());
            if (action != "run")
                throw new ArgumentException("action must be run or status.");

            if (TestRunState.Running)
                return JsonUtility.ToJson(TestRunState.Snapshot("Tests are already running."));

            if (EditorApplication.isCompiling || EditorApplication.isUpdating)
                throw new InvalidOperationException("Wait until Unity finishes compiling before running tests.");

            var modeName = (request.mode ?? "edit").Trim().ToLowerInvariant();
            if (modeName != "edit" && modeName != "play")
                throw new ArgumentException("mode must be edit or play.");

            var filterText = (request.filter ?? "").Trim();
            TestRunState.Start(modeName, filterText);

            var api = ScriptableObject.CreateInstance<TestRunnerApi>();
            var callback = ScriptableObject.CreateInstance<HarnessTestCallbacks>();
            callback.hideFlags = HideFlags.HideAndDontSave;
            api.hideFlags = HideFlags.HideAndDontSave;
            api.RegisterCallbacks(callback);

            var filter = new Filter
            {
                testMode = modeName == "play" ? TestMode.PlayMode : TestMode.EditMode,
            };
            if (!string.IsNullOrEmpty(filterText))
                filter.groupNames = new[] { Regex.Escape(filterText) };

            api.Execute(new ExecutionSettings(filter));
            return JsonUtility.ToJson(TestRunState.Snapshot("Tests started. Call unity_run_tests(action=\"status\") to check results."));
#else
            throw new InvalidOperationException("Unity Test Framework (com.unity.test-framework) is not installed in this project.");
#endif
        }

#if UNITY_INCLUDE_TESTS
        internal static class TestRunState
        {
            private const string StateKey = "HarnessWK.UnityEditor.TestRunState";
            internal static bool Running => Load().running;

            internal static void Start(string mode, string filter)
            {
                Save(new TestRunResult
                {
                    running = true,
                    finished = false,
                    mode = mode,
                    filter = filter,
                    failures = Array.Empty<TestFailureInfo>(),
                });
            }

            internal static void RecordResult(ITestResultAdaptor result)
            {
                var state = Load();
                switch (result.TestStatus)
                {
                    case TestStatus.Passed:
                        state.passed++;
                        break;
                    case TestStatus.Failed:
                        state.failed++;
                        var list = new List<TestFailureInfo>(state.failures ?? Array.Empty<TestFailureInfo>());
                        if (list.Count < 30)
                        {
                            list.Add(new TestFailureInfo
                            {
                                full_name = ClipText(result.FullName, 240),
                                message = ClipText(result.Message, 500),
                                stack_trace = ClipText(result.StackTrace, 800),
                            });
                            state.failures = list.ToArray();
                        }
                        break;
                    case TestStatus.Skipped:
                        state.skipped++;
                        break;
                    default:
                        state.inconclusive++;
                        break;
                }
                state.total = state.passed + state.failed + state.skipped + state.inconclusive;
                Save(state);
            }

            internal static void Finish(double durationSeconds)
            {
                var state = Load();
                state.running = false;
                state.finished = true;
                state.duration_seconds = Math.Round(durationSeconds, 3);
                state.total = state.passed + state.failed + state.skipped + state.inconclusive;
                Save(state);
            }

            internal static TestRunResult Snapshot(string message = "")
            {
                var state = Load();
                if (!string.IsNullOrEmpty(message))
                    state.message = message;
                if (state.failures == null)
                    state.failures = Array.Empty<TestFailureInfo>();
                return state;
            }

            private static TestRunResult Load()
            {
                var raw = SessionState.GetString(StateKey, "");
                if (!string.IsNullOrEmpty(raw))
                {
                    try
                    {
                        var parsed = JsonUtility.FromJson<TestRunResult>(raw);
                        if (parsed != null)
                            return parsed;
                    }
                    catch { }
                }
                return new TestRunResult { failures = Array.Empty<TestFailureInfo>() };
            }

            private static void Save(TestRunResult state)
            {
                SessionState.SetString(StateKey, JsonUtility.ToJson(state));
            }
        }
#endif

        private static LoadedSceneInfo[] CollectLoadedScenes()
        {
            var active = SceneManager.GetActiveScene();
            var list = new List<LoadedSceneInfo>();
            for (var i = 0; i < SceneManager.sceneCount; i++)
            {
                var scene = SceneManager.GetSceneAt(i);
                if (!scene.isLoaded || EditorSceneManager.IsPreviewScene(scene))
                    continue;
                list.Add(new LoadedSceneInfo
                {
                    path = scene.path,
                    name = scene.name,
                    is_dirty = scene.isDirty,
                    is_active = scene == active,
                    root_count = scene.rootCount,
                });
            }
            return list.ToArray();
        }

        private static PrefabStageInfo CollectPrefabStage()
        {
            var stage = PrefabStageUtility.GetCurrentPrefabStage();
            if (stage == null)
                return new PrefabStageInfo { open = false, asset_path = "", is_dirty = false };
            return new PrefabStageInfo
            {
                open = true,
                asset_path = stage.assetPath ?? "",
                is_dirty = stage.scene.isDirty,
            };
        }

        private static BuildSceneInfo[] CollectBuildScenes()
        {
            var raw = EditorBuildSettings.scenes;
            var list = new List<BuildSceneInfo>(raw.Length);
            var enabledIdx = 0;
            foreach (var entry in raw)
            {
                list.Add(new BuildSceneInfo
                {
                    path = entry.path,
                    enabled = entry.enabled,
                    build_index = entry.enabled ? enabledIdx++ : -1,
                });
            }
            return list.ToArray();
        }

        private static string FormatVec2(Vector2 v) => FormattableString.Invariant($"({v.x:R}, {v.y:R})");
        private static string ClipText(string value, int limit) =>
            string.IsNullOrEmpty(value) ? "" : (value.Length <= limit ? value : value.Substring(0, limit) + "…");

        [Serializable]
        private sealed class SelectResult
        {
            public bool selected;
            public string kind;
            public string project;
            public string scene;
            public string object_id;
            public string target;
            public string asset_path;
            public string selection;
            public bool focused_scene_view;
            public bool pinged;
        }

        [Serializable]
        private sealed class LayerInfo
        {
            public int index;
            public string name;
        }

        [Serializable]
        private sealed class LoadedSceneInfo
        {
            public string path;
            public string name;
            public bool is_dirty;
            public bool is_active;
            public int root_count;
        }

        [Serializable]
        private sealed class PrefabStageInfo
        {
            public bool open;
            public string asset_path;
            public bool is_dirty;
        }

        [Serializable]
        private sealed class BuildSceneInfo
        {
            public string path;
            public bool enabled;
            public int build_index;
        }

        [Serializable]
        private sealed class ProjectInfoResult
        {
            public string unity_version;
            public string product_name;
            public string active_build_target;
            public string render_pipeline;
            public bool is_playing;
            public bool is_compiling;
            public LoadedSceneInfo[] loaded_scenes;
            public PrefabStageInfo prefab_stage;
            public BuildSceneInfo[] build_scenes;
            public string[] tags;
            public LayerInfo[] layers;
        }

        [Serializable]
        private sealed class AssetEntry
        {
            public string asset_path;
            public string name;
            public string guid;
            public string type;
        }

        [Serializable]
        private sealed class FindAssetsResult
        {
            public string folder;
            public string filter;
            public int total_count;
            public int next_offset;
            public AssetEntry[] items;
        }

        [Serializable]
        private sealed class SceneResult
        {
            public string action;
            public string path;
            public string mode;
            public bool saved;
            public LoadedSceneInfo[] loaded_scenes;
            public PrefabStageInfo prefab_stage;
            public BuildSceneInfo[] build_scenes;
        }

        [Serializable]
        private sealed class MenuResult
        {
            public bool executed;
            public string menu_path;
            public string note;
        }

        [Serializable]
        internal sealed class TestFailureInfo
        {
            public string full_name;
            public string message;
            public string stack_trace;
        }

        [Serializable]
        internal sealed class TestRunResult
        {
            public bool running;
            public bool finished;
            public string mode;
            public string filter;
            public int passed;
            public int failed;
            public int skipped;
            public int inconclusive;
            public int total;
            public double duration_seconds;
            public string message;
            public TestFailureInfo[] failures;
        }
    }

#if UNITY_INCLUDE_TESTS
    internal sealed class HarnessTestCallbacks : ScriptableObject, ICallbacks
    {
        public void RunStarted(ITestAdaptor testsToRun) { }

        public void TestStarted(ITestAdaptor test) { }

        public void TestFinished(ITestResultAdaptor result)
        {
            if (result == null || result.HasChildren)
                return;
            HarnessEditorExtras.TestRunState.RecordResult(result);
        }

        public void RunFinished(ITestResultAdaptor result)
        {
            HarnessEditorExtras.TestRunState.Finish(result != null ? result.Duration : 0);
            DestroyImmediate(this);
        }
    }
#endif
}
