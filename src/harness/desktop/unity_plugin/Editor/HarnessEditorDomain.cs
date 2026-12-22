using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using UnityEditor;
using UnityEditor.Events;
using UnityEditor.SceneManagement;
using UnityEditorInternal;
using UnityEngine;
using UnityEngine.Events;
using UnityEngine.Rendering;
using UnityEngine.SceneManagement;
using Request = GameDevHarness.UnityEditor.HarnessEditorCommands.Request;
using Response = GameDevHarness.UnityEditor.HarnessEditorCommands.Response;
using MaterialProp = GameDevHarness.UnityEditor.HarnessEditorCommands.MaterialProp;
using Object = UnityEngine.Object;

namespace GameDevHarness.UnityEditor
{
    internal static class HarnessEditorDomain
    {
        // ==================== unity_material ====================

        internal static string MaterialAction(Request request, Func<string, Action, Response> store)
        {
            var action = (request.action ?? "info").Trim().ToLowerInvariant();
            switch (action)
            {
                case "find_shader": return FindShader(request);
                case "get_shader_properties": return GetShaderProperties(request);
                case "info": return MaterialInfo(request);
                case "create": return JsonUtility.ToJson(PreviewCreateMaterial(request, store));
                case "set_property": return JsonUtility.ToJson(PreviewSetMaterialProperties(request, store));
                case "assign": return JsonUtility.ToJson(PreviewAssignMaterial(request, store));
                default:
                    throw new ArgumentException("action must be find_shader, get_shader_properties, info, create, set_property, or assign.");
            }
        }

        private static string FindShader(Request request)
        {
            var filter = (request.filter ?? "").Trim();
            var limit = request.max_results > 0 ? Math.Min(request.max_results, 100) : 40;
            var all = ShaderUtil.GetAllShaderInfo();
            var items = new List<ShaderEntry>();
            foreach (var info in all)
            {
                if (string.IsNullOrEmpty(info.name) || info.name.StartsWith("Hidden/", StringComparison.OrdinalIgnoreCase))
                    continue;
                if (!string.IsNullOrEmpty(filter) &&
                    info.name.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0)
                    continue;
                items.Add(new ShaderEntry
                {
                    name = info.name,
                    supported = info.supported,
                    has_errors = info.hasErrors,
                });
            }
            items.Sort((a, b) => string.Compare(a.name, b.name, StringComparison.OrdinalIgnoreCase));
            var total = items.Count;
            if (items.Count > limit)
                items.RemoveRange(limit, items.Count - limit);
            return JsonUtility.ToJson(new ShaderListResult
            {
                filter = filter,
                default_lit_shader = DetectDefaultShader(unlit: false),
                default_unlit_shader = DetectDefaultShader(unlit: true),
                total_count = total,
                items = items.ToArray(),
            });
        }

        private static string GetShaderProperties(Request request)
        {
            Shader shader = null;
            if (!string.IsNullOrWhiteSpace(request.shader))
            {
                shader = Shader.Find(request.shader.Trim());
                if (shader == null)
                    throw new ArgumentException("Shader not found: " + request.shader);
            }
            else if (!string.IsNullOrWhiteSpace(request.asset_path))
            {
                var matPath = HarnessEditorCommands.AssetPath(request.asset_path);
                var mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
                if (mat == null)
                    throw new ArgumentException("Material not found: " + matPath);
                shader = mat.shader;
            }
            else
            {
                throw new ArgumentException("Provide shader name or material asset_path.");
            }

            return JsonUtility.ToJson(new ShaderPropsResult
            {
                shader = shader.name,
                properties = CollectShaderProperties(shader, null),
            });
        }

        private static string MaterialInfo(Request request)
        {
            var matPath = HarnessEditorCommands.AssetPath(request.asset_path);
            var mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
            if (mat == null)
                throw new ArgumentException("Material not found: " + matPath);
            return JsonUtility.ToJson(new MaterialInfoResult
            {
                asset_path = matPath,
                name = mat.name,
                shader = mat.shader != null ? mat.shader.name : "",
                render_queue = mat.renderQueue,
                keywords = mat.shaderKeywords ?? Array.Empty<string>(),
                properties = mat.shader != null ? CollectShaderProperties(mat.shader, mat) : Array.Empty<ShaderPropInfo>(),
            });
        }

        private static Response PreviewCreateMaterial(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var matPath = HarnessEditorCommands.AssetPath(request.asset_path);
            if (!matPath.EndsWith(".mat", StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Material asset_path must end with .mat.");
            if (AssetDatabase.LoadMainAssetAtPath(matPath) != null)
                throw new ArgumentException("Material already exists at " + matPath + ". Use set_property to modify it.");

            var shaderName = string.IsNullOrWhiteSpace(request.shader)
                ? DetectDefaultShader(unlit: false)
                : ResolveShaderNameShortcut(request.shader.Trim());
            var shader = Shader.Find(shaderName);
            if (shader == null)
                throw new ArgumentException("Shader not found: " + shaderName);

            var props = request.properties ?? Array.Empty<MaterialProp>();
            var lines = new List<string>
            {
                "操作 创建材质资产",
                "路径 " + matPath,
                "Shader " + shader.name,
            };
            ValidateMaterialPropsPreview(shader, props, lines);

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                if (AssetDatabase.LoadMainAssetAtPath(matPath) != null)
                    throw new InvalidOperationException("Material already exists at " + matPath);
                EnsureAssetFolderExists(Path.GetDirectoryName(matPath)?.Replace('\\', '/'));
                var mat = new Material(shader);
                ApplyMaterialProps(mat, props);
                AssetDatabase.CreateAsset(mat, matPath);
                AssetDatabase.SaveAssets();
                Selection.activeObject = mat;
                EditorGUIUtility.PingObject(mat);
            });
        }

        private static Response PreviewSetMaterialProperties(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var matPath = HarnessEditorCommands.AssetPath(request.asset_path);
            var mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
            if (mat == null)
                throw new ArgumentException("Material not found: " + matPath);

            Shader newShader = null;
            if (!string.IsNullOrWhiteSpace(request.shader))
            {
                var shaderName = ResolveShaderNameShortcut(request.shader.Trim());
                newShader = Shader.Find(shaderName);
                if (newShader == null)
                    throw new ArgumentException("Shader not found: " + shaderName);
            }

            var props = request.properties ?? Array.Empty<MaterialProp>();
            if (newShader == null && props.Length == 0)
                throw new ArgumentException("Provide shader and/or at least one property in properties.");

            var effectiveShader = newShader != null ? newShader : mat.shader;
            var lines = new List<string>
            {
                "操作 修改材质属性",
                "路径 " + matPath,
            };
            if (newShader != null)
                lines.Add("Shader " + (mat.shader != null ? mat.shader.name : "(none)") + " -> " + newShader.name);
            ValidateMaterialPropsPreview(effectiveShader, props, lines);

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                var current = AssetDatabase.LoadAssetAtPath<Material>(matPath);
                if (current == null)
                    throw new InvalidOperationException("Material no longer exists: " + matPath);
                HarnessEditorOperations.Edit(() =>
                {
                    Undo.RecordObject(current, "GameDevHarness Edit Material");
                    if (newShader != null)
                        current.shader = newShader;
                    ApplyMaterialProps(current, props);
                    EditorUtility.SetDirty(current);
                });
                AssetDatabase.SaveAssets();
                InternalEditorUtility.RepaintAllViews();
            });
        }

        private static Response PreviewAssignMaterial(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var matPath = HarnessEditorCommands.AssetPath(request.asset_path);
            var mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
            if (mat == null)
                throw new ArgumentException("Material not found: " + matPath);

            var target = HarnessEditorOperations.ResolveTarget(request, write: true);
            var renderer = target.GetComponent<Renderer>();
            Component uiGraphic = null;
            if (renderer == null)
            {
                var graphicType = FindType("UnityEngine.UI.Graphic");
                if (graphicType != null)
                    uiGraphic = target.GetComponent(graphicType);
            }
            if (renderer == null && uiGraphic == null)
                throw new ArgumentException("Target has neither a Renderer nor a UI Graphic component.");

            var slot = Math.Max(0, request.slot);
            var location = HarnessSceneEdit.HierarchyPath(target);
            var scope = HarnessEditorOperations.DescribeScope(request, target);
            string beforeMat;
            if (renderer != null)
            {
                var mats = renderer.sharedMaterials;
                if (slot >= mats.Length)
                    throw new ArgumentException("Material slot " + slot + " out of range (count=" + mats.Length + ").");
                beforeMat = mats[slot] != null ? AssetDatabase.GetAssetPath(mats[slot]) : "(none)";
            }
            else
            {
                var matProp = uiGraphic.GetType().GetProperty("material");
                var existing = matProp?.GetValue(uiGraphic) as Material;
                beforeMat = existing != null ? AssetDatabase.GetAssetPath(existing) : "(default)";
            }

            var lines = new List<string>
            {
                "操作 分配材质",
                scope,
                "对象 " + location,
                renderer != null
                    ? ("Renderer 材质槽[" + slot + "] " + beforeMat + " -> " + matPath)
                    : ("UI Graphic 材质 " + beforeMat + " -> " + matPath),
            };

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateCurrent(request, target, location, scope);
                var currentMat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
                if (currentMat == null)
                    throw new InvalidOperationException("Material no longer exists: " + matPath);
                HarnessEditorOperations.Edit(() =>
                {
                    if (renderer != null)
                    {
                        Undo.RecordObject(renderer, "GameDevHarness Assign Material");
                        var mats = renderer.sharedMaterials;
                        if (slot >= mats.Length)
                            throw new InvalidOperationException("Material slot out of range.");
                        mats[slot] = currentMat;
                        renderer.sharedMaterials = mats;
                        HarnessEditorOperations.RecordOverride(renderer);
                        EditorUtility.SetDirty(renderer);
                    }
                    else
                    {
                        Undo.RecordObject(uiGraphic, "GameDevHarness Assign UI Material");
                        var matProp = uiGraphic.GetType().GetProperty("material");
                        matProp?.SetValue(uiGraphic, currentMat);
                        HarnessEditorOperations.RecordOverride(uiGraphic);
                        EditorUtility.SetDirty(uiGraphic);
                    }
                });
                InternalEditorUtility.RepaintAllViews();
            });
        }

        private static string DetectDefaultShader(bool unlit)
        {
            var pipeline = QualitySettings.renderPipeline != null
                ? QualitySettings.renderPipeline
                : GraphicsSettings.defaultRenderPipeline;
            if (pipeline != null)
            {
                var typeName = pipeline.GetType().Name;
                if (typeName.IndexOf("Universal", StringComparison.OrdinalIgnoreCase) >= 0)
                    return unlit ? "Universal Render Pipeline/Unlit" : "Universal Render Pipeline/Lit";
                if (typeName.IndexOf("HD", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    typeName.IndexOf("HighDefinition", StringComparison.OrdinalIgnoreCase) >= 0)
                    return unlit ? "HDRP/Unlit" : "HDRP/Lit";
            }
            return unlit ? "Unlit/Texture" : "Standard";
        }

        private static string ResolveShaderNameShortcut(string raw)
        {
            if (string.Equals(raw, "unlit", StringComparison.OrdinalIgnoreCase))
                return DetectDefaultShader(unlit: true);
            if (string.Equals(raw, "lit", StringComparison.OrdinalIgnoreCase))
                return DetectDefaultShader(unlit: false);
            return raw;
        }

        private static ShaderPropInfo[] CollectShaderProperties(Shader shader, Material mat)
        {
            var count = ShaderUtil.GetPropertyCount(shader);
            var list = new List<ShaderPropInfo>(count);
            for (var i = 0; i < count; i++)
            {
                var propName = ShaderUtil.GetPropertyName(shader, i);
                var propType = ShaderUtil.GetPropertyType(shader, i);
                var val = "";
                if (mat != null && mat.HasProperty(propName))
                {
                    switch (propType)
                    {
                        case ShaderUtil.ShaderPropertyType.Color:
                            val = "#" + ColorUtility.ToHtmlStringRGBA(mat.GetColor(propName));
                            break;
                        case ShaderUtil.ShaderPropertyType.Float:
                        case ShaderUtil.ShaderPropertyType.Range:
                            val = mat.GetFloat(propName).ToString("R", CultureInfo.InvariantCulture);
                            break;
                        case ShaderUtil.ShaderPropertyType.Vector:
                            var v = mat.GetVector(propName);
                            val = FormattableString.Invariant($"({v.x:R}, {v.y:R}, {v.z:R}, {v.w:R})");
                            break;
                        case ShaderUtil.ShaderPropertyType.TexEnv:
                            var tex = mat.GetTexture(propName);
                            val = tex != null ? AssetDatabase.GetAssetPath(tex) : "(none)";
                            break;
                        default:
                            val = mat.GetInt(propName).ToString(CultureInfo.InvariantCulture);
                            break;
                    }
                }
                list.Add(new ShaderPropInfo
                {
                    name = propName,
                    type = propType.ToString(),
                    description = ShaderUtil.GetPropertyDescription(shader, i),
                    value = val,
                });
            }
            return list.ToArray();
        }

        private static void ValidateMaterialPropsPreview(Shader shader, MaterialProp[] props, List<string> lines)
        {
            foreach (var prop in props)
            {
                if (prop == null || string.IsNullOrWhiteSpace(prop.name))
                    throw new ArgumentException("Each material property requires a non-empty name.");
                var kind = (prop.type ?? "").Trim().ToLowerInvariant();
                switch (kind)
                {
                    case "texture":
                        if (!string.IsNullOrEmpty(prop.value))
                        {
                            var texPath = HarnessEditorCommands.AssetPath(prop.value);
                            if (AssetDatabase.LoadAssetAtPath<Texture>(texPath) == null)
                                throw new ArgumentException("Texture not found: " + texPath);
                        }
                        lines.Add(prop.name + " (Texture) = " + (string.IsNullOrEmpty(prop.value) ? "(null)" : prop.value));
                        break;
                    case "color":
                        ParseColor(prop.value);
                        lines.Add(prop.name + " (Color) = " + prop.value);
                        break;
                    case "float":
                        ParseFloat(prop.value, prop.name);
                        lines.Add(prop.name + " (Float) = " + prop.value);
                        break;
                    case "int":
                        ParseInt(prop.value, prop.name);
                        lines.Add(prop.name + " (Int) = " + prop.value);
                        break;
                    case "vector":
                        ParseVector4(prop.value, prop.name);
                        lines.Add(prop.name + " (Vector) = " + prop.value);
                        break;
                    default:
                        throw new ArgumentException("Property type must be texture, color, float, int, or vector (got " + prop.type + ").");
                }
            }
        }

        private static void ApplyMaterialProps(Material mat, MaterialProp[] props)
        {
            foreach (var prop in props)
            {
                var name = prop.name.Trim();
                var kind = (prop.type ?? "").Trim().ToLowerInvariant();
                if (!mat.HasProperty(name))
                    throw new ArgumentException("Material shader " + mat.shader.name + " does not have property: " + name);
                switch (kind)
                {
                    case "texture":
                        if (string.IsNullOrEmpty(prop.value))
                        {
                            mat.SetTexture(name, null);
                        }
                        else
                        {
                            var texPath = HarnessEditorCommands.AssetPath(prop.value);
                            var tex = AssetDatabase.LoadAssetAtPath<Texture>(texPath);
                            if (tex == null)
                                throw new ArgumentException("Texture not found: " + texPath);
                            mat.SetTexture(name, tex);
                        }
                        break;
                    case "color":
                        mat.SetColor(name, ParseColor(prop.value));
                        break;
                    case "float":
                        mat.SetFloat(name, ParseFloat(prop.value, name));
                        break;
                    case "int":
                        mat.SetInt(name, ParseInt(prop.value, name));
                        break;
                    case "vector":
                        mat.SetVector(name, ParseVector4(prop.value, name));
                        break;
                }
            }
        }

        // ==================== unity_prefab ====================

        internal static string PrefabAction(Request request, Func<string, Action, Response> store)
        {
            var action = (request.action ?? "").Trim().ToLowerInvariant();
            switch (action)
            {
                case "create": return JsonUtility.ToJson(PreviewCreatePrefab(request, store));
                case "apply": return JsonUtility.ToJson(PreviewApplyOrRevertPrefab(request, store, apply: true));
                case "revert": return JsonUtility.ToJson(PreviewApplyOrRevertPrefab(request, store, apply: false));
                case "unpack": return JsonUtility.ToJson(PreviewUnpackPrefab(request, store));
                default:
                    throw new ArgumentException("action must be create, apply, revert, or unpack.");
            }
        }

        private static Response PreviewCreatePrefab(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var target = HarnessEditorOperations.ResolveTarget(request, write: true);
            var assetPath = HarnessEditorCommands.AssetPath(request.asset_path);
            if (!assetPath.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Prefab asset_path must end with .prefab.");
            var exists = AssetDatabase.LoadMainAssetAtPath(assetPath) != null;
            if (exists && !request.overwrite)
                throw new ArgumentException("Prefab already exists at " + assetPath + ". Pass overwrite=true to replace it.");

            var location = HarnessSceneEdit.HierarchyPath(target);
            var scope = HarnessEditorOperations.DescribeScope(request, target);
            var connect = request.connect;
            var lines = new List<string>
            {
                "操作 保存对象为 Prefab 资产",
                scope,
                "源对象 " + location,
                "目标资产 " + assetPath + (exists ? "（覆盖已有 Prefab）" : ""),
                "连接实例 " + (connect ? "是（SaveAsPrefabAssetAndConnect）" : "否（仅保存副本）"),
            };

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateCurrent(request, target, location, scope);
                EnsureAssetFolderExists(Path.GetDirectoryName(assetPath)?.Replace('\\', '/'));
                bool ok;
                GameObject created;
                if (connect)
                    created = PrefabUtility.SaveAsPrefabAssetAndConnect(target, assetPath, InteractionMode.UserAction, out ok);
                else
                    created = PrefabUtility.SaveAsPrefabAsset(target, assetPath, out ok);
                if (!ok || created == null)
                    throw new InvalidOperationException("Unity failed to save Prefab at " + assetPath);
                AssetDatabase.SaveAssets();
                EditorGUIUtility.PingObject(created);
                InternalEditorUtility.RepaintAllViews();
            });
        }

        private static Response PreviewApplyOrRevertPrefab(Request request, Func<string, Action, Response> store, bool apply)
        {
            HarnessEditorOperations.ValidateEditMode();
            var target = HarnessEditorOperations.ResolveTarget(request, write: true);
            if (!PrefabUtility.IsPartOfPrefabInstance(target))
                throw new ArgumentException("Target is not part of a Prefab instance.");
            var root = PrefabUtility.GetNearestPrefabInstanceRoot(target);
            if (root == null)
                throw new ArgumentException("Unable to locate Prefab instance root for target.");
            var sourcePath = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(root);
            var location = HarnessSceneEdit.HierarchyPath(root);
            var scope = HarnessEditorOperations.DescribeScope(request, root);
            var lines = new List<string>
            {
                apply ? "操作 应用 Prefab 实例覆盖到源资产" : "操作 还原 Prefab 实例所有覆盖",
                scope,
                "实例根对象 " + location,
                "源 Prefab " + sourcePath,
            };

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                if (root == null || !PrefabUtility.IsPartOfPrefabInstance(root))
                    throw HarnessEditorOperations.Stale();
                if (apply)
                    PrefabUtility.ApplyPrefabInstance(root, InteractionMode.UserAction);
                else
                    PrefabUtility.RevertPrefabInstance(root, InteractionMode.UserAction);
                InternalEditorUtility.RepaintAllViews();
            });
        }

        private static Response PreviewUnpackPrefab(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var target = HarnessEditorOperations.ResolveTarget(request, write: true);
            if (!PrefabUtility.IsAnyPrefabInstanceRoot(target))
                throw new ArgumentException("Target must be a Prefab instance root to unpack.");
            var sourcePath = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(target);
            var location = HarnessSceneEdit.HierarchyPath(target);
            var scope = HarnessEditorOperations.DescribeScope(request, target);
            var completely = request.completely;
            var lines = new List<string>
            {
                "操作 解包 Prefab 实例",
                scope,
                "对象 " + location,
                "源 Prefab " + sourcePath,
                "解包模式 " + (completely ? "完全解包（Completely）" : "仅最外层（OutermostRoot）"),
            };

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateCurrent(request, target, location, scope);
                if (!PrefabUtility.IsAnyPrefabInstanceRoot(target))
                    throw HarnessEditorOperations.Stale();
                PrefabUtility.UnpackPrefabInstance(
                    target,
                    completely ? PrefabUnpackMode.Completely : PrefabUnpackMode.OutermostRoot,
                    InteractionMode.UserAction);
                InternalEditorUtility.RepaintAllViews();
            });
        }

        // ==================== unity_ui_compose ====================

        internal static string UiComposeAction(Request request, Func<string, Action, Response> store)
        {
            var action = (request.action ?? "").Trim().ToLowerInvariant();
            switch (action)
            {
                case "setup_canvas": return JsonUtility.ToJson(PreviewSetupCanvas(request, store));
                case "create_panel":
                case "create_image":
                case "create_text":
                case "create_button":
                    return JsonUtility.ToJson(PreviewCreateUiElement(request, action, store));
                case "bind_event": return JsonUtility.ToJson(PreviewBindEvent(request, store));
                default:
                    throw new ArgumentException("action must be setup_canvas, create_panel, create_image, create_text, create_button, or bind_event.");
            }
        }

        private static Response PreviewSetupCanvas(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var canvasType = FindType("UnityEngine.Canvas") ?? throw new InvalidOperationException("UnityEngine.Canvas not available.");
            var scalerType = FindType("UnityEngine.UI.CanvasScaler");
            var raycasterType = FindType("UnityEngine.UI.GraphicRaycaster");
            var eventSystemType = FindType("UnityEngine.EventSystems.EventSystem");
            var inputModuleType = FindType("UnityEngine.InputSystem.UI.InputSystemUIInputModule")
                ?? FindType("UnityEngine.EventSystems.StandaloneInputModule");

            var canvasName = string.IsNullOrWhiteSpace(request.name) ? "Canvas" : request.name.Trim();
            var refRes = request.has_size_delta ? request.size_delta.Vector : new Vector2(1920f, 1080f);
            var renderModeStr = (request.mode ?? "overlay").Trim().ToLowerInvariant();
            var renderMode = renderModeStr == "camera" ? RenderMode.ScreenSpaceCamera
                : (renderModeStr == "world" ? RenderMode.WorldSpace : RenderMode.ScreenSpaceOverlay);

            var roots = HarnessEditorOperations.Roots(request, write: true);
            var scene = roots.Length > 0 ? roots[0].scene : SceneManager.GetSceneByPath(request.path ?? "");
            var scopeDesc = HarnessEditorOperations.DescribeScope(request, null);

            var lines = new List<string>
            {
                "操作 创建 UI Canvas",
                scopeDesc,
                "名称 " + canvasName,
                "RenderMode " + renderMode,
                "参考分辨率 " + FormattableString.Invariant($"{refRes.x:0} x {refRes.y:0}"),
            };

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                HarnessEditorOperations.Edit(() =>
                {
                    var go = new GameObject(canvasName);
                    Undo.RegisterCreatedObjectUndo(go, "GameDevHarness Setup Canvas");
                    PlaceInScope(request, go, null, scene);
                    var uiLayer = LayerMask.NameToLayer("UI");
                    if (uiLayer >= 0) go.layer = uiLayer;

                    var canvas = go.AddComponent(canvasType) as Canvas;
                    if (canvas != null)
                        canvas.renderMode = renderMode;

                    if (scalerType != null)
                    {
                        var scaler = go.AddComponent(scalerType);
                        SetEnumProperty(scaler, "uiScaleMode", "ScaleWithScreenSize");
                        SetProperty(scaler, "referenceResolution", refRes);
                        SetProperty(scaler, "matchWidthOrHeight", 0.5f);
                    }
                    if (raycasterType != null)
                        go.AddComponent(raycasterType);

                    if (request.scope == "scene" && eventSystemType != null && Object.FindObjectOfType(eventSystemType) == null)
                    {
                        var es = new GameObject("EventSystem");
                        Undo.RegisterCreatedObjectUndo(es, "GameDevHarness Setup EventSystem");
                        PlaceInScope(request, es, null, scene);
                        es.AddComponent(eventSystemType);
                        if (inputModuleType != null)
                            es.AddComponent(inputModuleType);
                    }
                    Selection.activeGameObject = go;
                });
                InternalEditorUtility.RepaintAllViews();
            });
        }

        private static Response PreviewCreateUiElement(Request request, string action, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var imageType = FindType("UnityEngine.UI.Image");
            var buttonType = FindType("UnityEngine.UI.Button");
            var tmpType = FindType("TMPro.TextMeshProUGUI");
            var legacyTextType = FindType("UnityEngine.UI.Text");
            if (imageType == null && action != "create_text")
                throw new InvalidOperationException("UnityEngine.UI (com.unity.ugui) is not installed in this project.");

            GameObject parent = null;
            Scene scene;
            if (!string.IsNullOrEmpty(request.object_id))
            {
                parent = HarnessEditorOperations.ResolveTarget(request, write: true);
                scene = parent.scene;
            }
            else
            {
                var roots = HarnessEditorOperations.Roots(request, write: true);
                scene = roots.Length > 0 ? roots[0].scene : SceneManager.GetSceneByPath(request.path ?? "");
            }

            var defaultName = action == "create_panel" ? "Panel"
                : action == "create_image" ? "Image"
                : action == "create_button" ? "Button" : "Text";
            var objName = string.IsNullOrWhiteSpace(request.name) ? defaultName : request.name.Trim();
            Sprite sprite = null;
            if (!string.IsNullOrWhiteSpace(request.asset_path))
            {
                var spPath = HarnessEditorCommands.AssetPath(request.asset_path);
                sprite = AssetDatabase.LoadAssetAtPath<Sprite>(spPath);
                if (sprite == null)
                    throw new ArgumentException("Sprite not found at " + spPath + " (check Texture Type is Sprite (2D and UI)).");
            }

            Color? mainColor = !string.IsNullOrWhiteSpace(request.color) ? ParseColor(request.color) : (Color?)null;
            Color? textColor = !string.IsNullOrWhiteSpace(request.text_color) ? ParseColor(request.text_color) : (Color?)null;
            var useTmp = request.use_tmp && tmpType != null;
            var chosenTextType = useTmp ? tmpType : (legacyTextType ?? tmpType);
            if ((action == "create_text" || action == "create_button") && chosenTextType == null)
                throw new InvalidOperationException("Neither TextMeshPro nor UnityEngine.UI.Text is available.");
            UnityEngine.Object fontAsset = null;
            if ((action == "create_text" || action == "create_button") && !string.IsNullOrWhiteSpace(request.font_path))
            {
                var fontPath = HarnessEditorCommands.AssetPath(request.font_path);
                fontAsset = AssetDatabase.LoadMainAssetAtPath(fontPath);
                if (fontAsset == null)
                    throw new ArgumentException("Font asset not found: " + request.font_path);
            }

            var scopeDesc = HarnessEditorOperations.DescribeScope(request, parent);
            var lines = new List<string>
            {
                "操作 创建 UI 元素 (" + action + ")",
                scopeDesc,
                "父级 " + (parent != null ? HarnessSceneEdit.HierarchyPath(parent) : "(根级)"),
                "名称 " + objName,
            };
            if (!string.IsNullOrEmpty(request.text))
                lines.Add("文本 " + request.text);
            if (sprite != null)
                lines.Add("Sprite " + request.asset_path);
            if (request.has_size_delta)
                lines.Add("尺寸 " + FormattableString.Invariant($"({request.size_delta.x:R}, {request.size_delta.y:R})"));
            if (request.has_anchored_position)
                lines.Add("位置 " + FormattableString.Invariant($"({request.anchored_position.x:R}, {request.anchored_position.y:R})"));

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateEditMode();
                HarnessEditorOperations.Edit(() =>
                {
                    var go = new GameObject(objName, typeof(RectTransform));
                    Undo.RegisterCreatedObjectUndo(go, "GameDevHarness Create UI " + action);
                    PlaceInScope(request, go, parent, scene);
                    var uiLayer = LayerMask.NameToLayer("UI");
                    if (uiLayer >= 0) go.layer = uiLayer;

                    var rt = go.GetComponent<RectTransform>();
                    if (action == "create_panel")
                    {
                        rt.anchorMin = request.has_anchor_min ? request.anchor_min.Vector : Vector2.zero;
                        rt.anchorMax = request.has_anchor_max ? request.anchor_max.Vector : Vector2.one;
                        rt.pivot = request.has_pivot ? request.pivot.Vector : new Vector2(0.5f, 0.5f);
                        rt.anchoredPosition = request.has_anchored_position ? request.anchored_position.Vector : Vector2.zero;
                        rt.sizeDelta = request.has_size_delta ? request.size_delta.Vector : Vector2.zero;
                        var img = go.AddComponent(imageType);
                        SetProperty(img, "color", mainColor ?? new Color(0.12f, 0.14f, 0.18f, 0.85f));
                        if (sprite != null) SetProperty(img, "sprite", sprite);
                    }
                    else if (action == "create_image")
                    {
                        ApplyRectDefaults(rt, request, new Vector2(200f, 200f));
                        var img = go.AddComponent(imageType);
                        if (mainColor.HasValue) SetProperty(img, "color", mainColor.Value);
                        if (sprite != null) SetProperty(img, "sprite", sprite);
                        SetProperty(img, "preserveAspect", request.preserve_aspect);
                    }
                    else if (action == "create_text")
                    {
                        ApplyRectDefaults(rt, request, new Vector2(240f, 48f));
                        var txt = go.AddComponent(chosenTextType);
                        ConfigureTextComponent(
                            txt,
                            request.text ?? objName,
                            request.font_size > 0 ? request.font_size : 24f,
                            mainColor ?? Color.white,
                            centered: false,
                            fontAsset: fontAsset,
                            alignment: request.text_alignment);
                    }
                    else if (action == "create_button")
                    {
                        if (buttonType == null)
                            throw new InvalidOperationException("UnityEngine.UI.Button not available.");
                        ApplyRectDefaults(rt, request, new Vector2(180f, 44f));
                        var img = go.AddComponent(imageType);
                        SetProperty(img, "color", mainColor ?? new Color(0.22f, 0.45f, 0.82f, 1f));
                        if (sprite != null) SetProperty(img, "sprite", sprite);
                        var btn = go.AddComponent(buttonType);
                        SetProperty(btn, "targetGraphic", img);

                        var labelObj = new GameObject("Label", typeof(RectTransform));
                        Undo.RegisterCreatedObjectUndo(labelObj, "GameDevHarness Create Button Label");
                        labelObj.transform.SetParent(go.transform, false);
                        if (uiLayer >= 0) labelObj.layer = uiLayer;
                        var lrt = labelObj.GetComponent<RectTransform>();
                        lrt.anchorMin = Vector2.zero;
                        lrt.anchorMax = Vector2.one;
                        lrt.offsetMin = Vector2.zero;
                        lrt.offsetMax = Vector2.zero;
                        var labelComp = labelObj.AddComponent(chosenTextType);
                        ConfigureTextComponent(
                            labelComp,
                            string.IsNullOrEmpty(request.text) ? objName : request.text,
                            request.font_size > 0 ? request.font_size : 20f,
                            textColor ?? Color.white,
                            centered: true,
                            fontAsset: fontAsset,
                            alignment: request.text_alignment);
                    }
                    HarnessEditorOperations.RecordOverride(go);
                    Selection.activeGameObject = go;
                });
                InternalEditorUtility.RepaintAllViews();
            });
        }

        private static Response PreviewBindEvent(Request request, Func<string, Action, Response> store)
        {
            HarnessEditorOperations.ValidateEditMode();
            var sourceObj = HarnessEditorOperations.ResolveTarget(request, write: true);
            if (!int.TryParse(request.target_object_id, NumberStyles.Integer, CultureInfo.InvariantCulture, out var tid) ||
                !(EditorUtility.InstanceIDToObject(tid) is GameObject targetObj) ||
                EditorUtility.IsPersistent(targetObj))
                throw new ArgumentException("Target object not found for target_object_id: " + request.target_object_id);
            if (targetObj.scene != sourceObj.scene)
                throw new ArgumentException("Target object must be in the same scene/stage as the UI control.");

            var eventField = string.IsNullOrWhiteSpace(request.event_field) ? "onClick" : request.event_field.Trim();
            Component sourceComp = null;
            UnityEventBase unityEvent = null;
            foreach (var comp in sourceObj.GetComponents<Component>())
            {
                if (comp == null) continue;
                var prop = comp.GetType().GetProperty(eventField, BindingFlags.Public | BindingFlags.Instance);
                if (prop != null && typeof(UnityEventBase).IsAssignableFrom(prop.PropertyType))
                {
                    sourceComp = comp;
                    unityEvent = prop.GetValue(comp) as UnityEventBase;
                    break;
                }
                var fld = comp.GetType().GetField(eventField, BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance);
                if (fld != null && typeof(UnityEventBase).IsAssignableFrom(fld.FieldType))
                {
                    sourceComp = comp;
                    unityEvent = fld.GetValue(comp) as UnityEventBase;
                    break;
                }
            }
            if (sourceComp == null || unityEvent == null)
                throw new ArgumentException("Could not find UnityEvent \"" + eventField + "\" on " + sourceObj.name);

            Component targetComp = null;
            foreach (var comp in targetObj.GetComponents<Component>())
            {
                if (comp == null) continue;
                var t = comp.GetType();
                if (string.Equals(t.Name, request.target_component, StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(t.FullName, request.target_component, StringComparison.OrdinalIgnoreCase))
                {
                    targetComp = comp;
                    break;
                }
            }
            if (targetComp == null)
                throw new ArgumentException("Component \"" + request.target_component + "\" not found on " + targetObj.name);

            var methodName = (request.method_name ?? "").Trim();
            var method = targetComp.GetType().GetMethod(
                methodName,
                BindingFlags.Public | BindingFlags.Instance,
                null,
                Type.EmptyTypes,
                null);
            if (method == null || method.ReturnType != typeof(void))
                throw new ArgumentException("Public 0-argument void method \"" + methodName + "\" not found on " + targetComp.GetType().Name);

            var location = HarnessSceneEdit.HierarchyPath(sourceObj);
            var scope = HarnessEditorOperations.DescribeScope(request, sourceObj);
            var lines = new List<string>
            {
                "操作 绑定 UI 持久化事件",
                scope,
                "事件源 " + location + " (" + sourceComp.GetType().Name + "." + eventField + ")",
                "回调目标 " + HarnessSceneEdit.HierarchyPath(targetObj) + " -> " + targetComp.GetType().Name + "." + method.Name + "()",
            };

            return store(string.Join("\n", lines), () =>
            {
                HarnessEditorOperations.ValidateCurrent(request, sourceObj, location, scope);
                if (targetComp == null || sourceComp == null)
                    throw HarnessEditorOperations.Stale();
                HarnessEditorOperations.Edit(() =>
                {
                    Undo.RecordObject(sourceComp, "GameDevHarness Bind UI Event");
                    var actionDelegate = (UnityAction)Delegate.CreateDelegate(typeof(UnityAction), targetComp, method);
                    UnityEventTools.AddVoidPersistentListener(unityEvent, actionDelegate);
                    HarnessEditorOperations.RecordOverride(sourceComp);
                    EditorUtility.SetDirty(sourceComp);
                });
                InternalEditorUtility.RepaintAllViews();
            });
        }

        // ==================== Shared Helpers ====================

        private static void PlaceInScope(Request request, GameObject obj, GameObject parent, Scene scene)
        {
            if (request.scope == "prefab_asset")
                StageUtility.PlaceGameObjectInCurrentStage(obj);
            if (scene.IsValid() && obj.scene != scene && !EditorSceneManager.IsPreviewScene(scene))
                SceneManager.MoveGameObjectToScene(obj, scene);
            if (parent != null)
                Undo.SetTransformParent(obj.transform, parent.transform, "GameDevHarness UI Parent");
        }

        private static void ApplyRectDefaults(RectTransform rt, Request request, Vector2 defaultSize)
        {
            rt.anchorMin = request.has_anchor_min ? request.anchor_min.Vector : new Vector2(0.5f, 0.5f);
            rt.anchorMax = request.has_anchor_max ? request.anchor_max.Vector : new Vector2(0.5f, 0.5f);
            rt.pivot = request.has_pivot ? request.pivot.Vector : new Vector2(0.5f, 0.5f);
            rt.anchoredPosition = request.has_anchored_position ? request.anchored_position.Vector : Vector2.zero;
            rt.sizeDelta = request.has_size_delta ? request.size_delta.Vector : defaultSize;
        }

        private static void ConfigureTextComponent(
            Component comp,
            string text,
            float fontSize,
            Color color,
            bool centered = false,
            UnityEngine.Object fontAsset = null,
            string alignment = null)
        {
            SetProperty(comp, "text", text);
            SetProperty(comp, "fontSize", fontSize);
            SetProperty(comp, "color", color);
            if (fontAsset != null)
                SetProperty(comp, "font", fontAsset);
            var align = (alignment ?? "").Trim();
            if (!string.IsNullOrEmpty(align))
            {
                if (!SetEnumProperty(comp, "alignment", align))
                {
                    var lower = align.ToLowerInvariant();
                    if (lower == "center" || lower == "middlecenter")
                    {
                        if (!SetEnumProperty(comp, "alignment", "Center"))
                            SetEnumProperty(comp, "alignment", "MiddleCenter");
                    }
                    else if (lower == "left" || lower == "middleleft")
                    {
                        if (!SetEnumProperty(comp, "alignment", "Left"))
                            SetEnumProperty(comp, "alignment", "MiddleLeft");
                    }
                    else if (lower == "right" || lower == "middleright")
                    {
                        if (!SetEnumProperty(comp, "alignment", "Right"))
                            SetEnumProperty(comp, "alignment", "MiddleRight");
                    }
                }
            }
            else if (centered)
            {
                if (!SetEnumProperty(comp, "alignment", "Center"))
                    SetEnumProperty(comp, "alignment", "MiddleCenter");
            }
        }

        private static void SetProperty(object target, string propName, object value)
        {
            if (target == null) return;
            var prop = target.GetType().GetProperty(propName, BindingFlags.Public | BindingFlags.Instance);
            if (prop == null || !prop.CanWrite) return;
            if (value != null && !prop.PropertyType.IsInstanceOfType(value))
            {
                if (prop.PropertyType == typeof(int) && value is float f)
                    value = Mathf.RoundToInt(f);
                else if (prop.PropertyType == typeof(float) && value is int i)
                    value = (float)i;
                else
                    return;
            }
            prop.SetValue(target, value);
        }

        private static bool SetEnumProperty(object target, string propName, string enumName)
        {
            if (target == null) return false;
            var prop = target.GetType().GetProperty(propName, BindingFlags.Public | BindingFlags.Instance);
            if (prop == null || !prop.CanWrite || !prop.PropertyType.IsEnum) return false;
            try
            {
                var parsed = Enum.Parse(prop.PropertyType, enumName, ignoreCase: true);
                prop.SetValue(target, parsed);
                return true;
            }
            catch
            {
                return false;
            }
        }

        private static Type FindType(string fullName)
        {
            foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                var t = assembly.GetType(fullName, throwOnError: false);
                if (t != null)
                    return t;
            }
            return null;
        }

        private static void EnsureAssetFolderExists(string folderPath)
        {
            if (string.IsNullOrWhiteSpace(folderPath) || folderPath == "Assets")
                return;
            var normalized = folderPath.Replace('\\', '/').TrimEnd('/');
            if (AssetDatabase.IsValidFolder(normalized))
                return;
            var parts = normalized.Split('/');
            var current = parts[0];
            for (var i = 1; i < parts.Length; i++)
            {
                var next = current + "/" + parts[i];
                if (!AssetDatabase.IsValidFolder(next))
                    AssetDatabase.CreateFolder(current, parts[i]);
                current = next;
            }
        }

        private static Color ParseColor(string raw)
        {
            var text = (raw ?? "").Trim();
            if (ColorUtility.TryParseHtmlString(text, out var html))
                return html;
            var parts = text.Trim('(', ')').Split(',');
            if (parts.Length == 3 || parts.Length == 4)
            {
                var r = ParseFloat(parts[0], "color.r");
                var g = ParseFloat(parts[1], "color.g");
                var b = ParseFloat(parts[2], "color.b");
                var a = parts.Length == 4 ? ParseFloat(parts[3], "color.a") : 1f;
                return new Color(r, g, b, a);
            }
            throw new ArgumentException("Invalid color \"" + raw + "\". Use #RRGGBB, #RRGGBBAA, or r,g,b[,a].");
        }

        private static float ParseFloat(string raw, string label)
        {
            if (!float.TryParse((raw ?? "").Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var value) ||
                float.IsNaN(value) || float.IsInfinity(value))
                throw new ArgumentException("Invalid float for " + label + ": " + raw);
            return value;
        }

        private static int ParseInt(string raw, string label)
        {
            if (!int.TryParse((raw ?? "").Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var value))
                throw new ArgumentException("Invalid int for " + label + ": " + raw);
            return value;
        }

        private static Vector4 ParseVector4(string raw, string label)
        {
            var parts = (raw ?? "").Trim().Trim('(', ')').Split(',');
            if (parts.Length < 2 || parts.Length > 4)
                throw new ArgumentException("Invalid vector for " + label + ". Use \"x,y[,z[,w]]\".");
            var x = ParseFloat(parts[0], label + ".x");
            var y = ParseFloat(parts[1], label + ".y");
            var z = parts.Length >= 3 ? ParseFloat(parts[2], label + ".z") : 0f;
            var w = parts.Length >= 4 ? ParseFloat(parts[3], label + ".w") : 0f;
            return new Vector4(x, y, z, w);
        }

        [Serializable]
        private sealed class ShaderEntry
        {
            public string name;
            public bool supported;
            public bool has_errors;
        }

        [Serializable]
        private sealed class ShaderListResult
        {
            public string filter;
            public string default_lit_shader;
            public string default_unlit_shader;
            public int total_count;
            public ShaderEntry[] items;
        }

        [Serializable]
        private sealed class ShaderPropInfo
        {
            public string name;
            public string type;
            public string description;
            public string value;
        }

        [Serializable]
        private sealed class ShaderPropsResult
        {
            public string shader;
            public ShaderPropInfo[] properties;
        }

        [Serializable]
        private sealed class MaterialInfoResult
        {
            public string asset_path;
            public string name;
            public string shader;
            public int render_queue;
            public string[] keywords;
            public ShaderPropInfo[] properties;
        }
    }
}
