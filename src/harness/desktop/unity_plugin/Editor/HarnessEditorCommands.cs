using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace GameDevHarness.UnityEditor
{
    internal static class HarnessEditorCommands
    {
        private const int MaxPending = 64;
        private static readonly Dictionary<string, GameObject> Selections = new Dictionary<string, GameObject>();
        private static readonly Dictionary<string, EditPreview> Previews = new Dictionary<string, EditPreview>();

        internal static string Execute(string root, string json)
        {
            try
            {
                var request = JsonUtility.FromJson<Request>(json);
                if (string.IsNullOrEmpty(request?.project) ||
                    !string.Equals(Path.GetFullPath(request.project), root, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("The editor is open on a different Unity project.");
                switch (request.operation)
                {
                    case "unity_selection": return JsonUtility.ToJson(Inspect(root));
                    case "unity_select_object": return HarnessEditorExtras.SelectObject(root, request);
                    case "unity_project_info": return HarnessEditorExtras.ProjectInfo();
                    case "unity_find_assets": return HarnessEditorExtras.FindAssets(request);
                    case "unity_scene": return HarnessEditorExtras.SceneAction(request);
                    case "unity_preview_rect_transform": return JsonUtility.ToJson(HarnessEditorExtras.PreviewRectTransform(request, StorePreview));
                    case "unity_preview_object_meta": return JsonUtility.ToJson(HarnessEditorExtras.PreviewObjectMeta(request, StorePreview));
                    case "unity_run_tests": return HarnessEditorExtras.RunTests(request);
                    case "unity_menu_item": return HarnessEditorExtras.ExecuteMenuItem(request);
                    case "unity_material": return HarnessEditorDomain.MaterialAction(request, StorePreview);
                    case "unity_prefab": return HarnessEditorDomain.PrefabAction(request, StorePreview);
                    case "unity_ui_compose": return HarnessEditorDomain.UiComposeAction(request, StorePreview);
                    case "unity_asset_import": return HarnessEditorAssets.AssetImportAction(request, StorePreview);
                    case "unity_preview_add_component": return JsonUtility.ToJson(Prepare(root, request));
                    case "unity_apply_edit": return JsonUtility.ToJson(Apply(request.preview_id));
                    case "unity_audit_missing": return HarnessEditorAudit.AuditMissing(request);
                    case "unity_capture_view": return HarnessEditorAudit.CaptureView(root, request);
                    case "unity_playmode": return HarnessEditorAudit.PlayMode(request);
                    default: return HarnessEditorOperations.Execute(request, StorePreview);
                }
            }
            catch (Exception error)
            {
                return JsonUtility.ToJson(new Response { error = error.Message });
            }
        }

        internal static string RegisterSelection(GameObject target)
        {
            if (Selections.Count >= MaxPending)
                Selections.Clear();
            var selection = Guid.NewGuid().ToString("N");
            Selections.Add(selection, target);
            return selection;
        }

        private static Response Inspect(string root)
        {
            const int maxItems = 64;
            var rawGameObjects = Selection.gameObjects;
            if (rawGameObjects != null && rawGameObjects.Length > 0)
            {
                var ordered = new List<GameObject>(Math.Min(rawGameObjects.Length, maxItems));
                var active = Selection.activeGameObject;
                if (active != null && Array.IndexOf(rawGameObjects, active) >= 0)
                    ordered.Add(active);
                foreach (var go in rawGameObjects)
                {
                    if (go == null || go == active)
                        continue;
                    if (ordered.Count >= maxItems)
                        break;
                    ordered.Add(go);
                }

                var items = new SelectedObject[ordered.Count];
                for (var i = 0; i < ordered.Count; i++)
                {
                    var go = ordered[i];
                    var isAsset = EditorUtility.IsPersistent(go);
                    var stage = isAsset ? null : PrefabStageUtility.GetPrefabStage(go);
                    var assetPath = isAsset ? AssetDatabase.GetAssetPath(go) : "";
                    var scope = (isAsset || stage != null) ? "prefab_asset" : "scene";
                    var scenePath = isAsset ? assetPath : (stage != null ? stage.assetPath : go.scene.path);
                    var hierarchyPath = isAsset ? go.name : HarnessSceneEdit.HierarchyPath(go);
                    items[i] = new SelectedObject
                    {
                        name = go.name,
                        object_id = go.GetInstanceID().ToString(CultureInfo.InvariantCulture),
                        hierarchy_path = hierarchyPath,
                        scene = scenePath,
                        scope = scope,
                        asset_path = assetPath,
                    };
                }

                var first = items[0];
                var selection = "";
                if (rawGameObjects.Length == 1 && !EditorUtility.IsPersistent(ordered[0]))
                    selection = RegisterSelection(ordered[0]);
                return new Response
                {
                    project = root,
                    scene = first.scene,
                    scope = first.scope,
                    object_id = first.object_id,
                    target = first.hierarchy_path,
                    selection = selection,
                    selected_count = rawGameObjects.Length,
                    objects = items,
                };
            }

            var rawObjects = Selection.objects;
            var assetItems = new List<SelectedObject>();
            if (rawObjects != null)
            {
                foreach (var obj in rawObjects)
                {
                    if (obj == null)
                        continue;
                    var assetPath = AssetDatabase.GetAssetPath(obj);
                    if (string.IsNullOrEmpty(assetPath))
                        continue;
                    assetItems.Add(new SelectedObject
                    {
                        name = obj.name,
                        object_id = obj.GetInstanceID().ToString(CultureInfo.InvariantCulture),
                        hierarchy_path = obj.name,
                        scene = assetPath,
                        scope = "asset",
                        asset_path = assetPath,
                    });
                    if (assetItems.Count >= maxItems)
                        break;
                }
            }

            if (assetItems.Count > 0)
            {
                var firstAsset = assetItems[0];
                return new Response
                {
                    project = root,
                    scene = firstAsset.asset_path,
                    scope = "asset",
                    object_id = firstAsset.object_id,
                    target = firstAsset.name,
                    selection = "",
                    selected_count = rawObjects.Length,
                    objects = assetItems.ToArray(),
                };
            }

            return new Response
            {
                project = root,
                scene = "",
                scope = "",
                object_id = "",
                target = "",
                selection = "",
                selected_count = 0,
                objects = Array.Empty<SelectedObject>(),
            };
        }

        private static Response Prepare(string root, Request request)
        {
            GameObject target;
            if (!string.IsNullOrEmpty(request.selection))
            {
                if (!Selections.TryGetValue(request.selection, out target)
                    || target == null || Selection.gameObjects.Length != 1 || Selection.activeGameObject != target)
                    throw new InvalidOperationException("The selection changed. Inspect the current selection again.");
                Selections.Remove(request.selection);
            }
            else if (!string.IsNullOrEmpty(request.object_id))
            {
                target = HarnessEditorOperations.ResolveTarget(request, write: true);
            }
            else
            {
                throw new ArgumentException("Provide selection (from unity_selection) or scope, path, and object_id (from unity_hierarchy).");
            }
            HarnessSceneEdit.ValidateTarget(target);
            MonoScript script = null;
            Type explicitType = null;
            if (!string.IsNullOrWhiteSpace(request.script))
            {
                script = AssetDatabase.LoadAssetAtPath<MonoScript>(AssetPath(request.script));
                if (script == null)
                    throw new ArgumentException("MonoBehaviour script not found: " + request.script);
            }
            else if (!string.IsNullOrWhiteSpace(request.component_type))
            {
                explicitType = HarnessEditorExtras.ResolveComponentType(request.component_type);
            }
            else
            {
                throw new ArgumentException("Provide either script (Assets/...cs) or component_type (e.g. BoxCollider, CanvasGroup).");
            }
            var bindings = request.bindings ?? Array.Empty<Binding>();
            if (bindings.Length > 16)
                throw new ArgumentException("Provide up to 16 field bindings.");
            var fields = new string[bindings.Length];
            var references = new Object[bindings.Length];
            var expectedTargetType = script != null ? script.GetClass() : explicitType;
            for (var i = 0; i < bindings.Length; i++)
            {
                var binding = bindings[i];
                if (string.IsNullOrWhiteSpace(binding?.field))
                    throw new ArgumentException("A serialized field name is required for each binding.");
                fields[i] = binding.field;
                Type expectedFieldType = null;
                if (expectedTargetType != null)
                {
                    var fi = HarnessSceneEdit.FindBindingFieldPublic(expectedTargetType, binding.field);
                    if (fi != null)
                        expectedFieldType = fi.FieldType;
                }
                references[i] = ResolveReference(target.scene, binding, expectedFieldType);
            }
            var edit = new HarnessSceneEdit(root, target, script, explicitType, fields, references);
            return StorePreview(edit.Preview, () => edit.Apply());
        }

        private static Response StorePreview(string preview, Action apply)
        {
            if (Previews.Count >= MaxPending)
                Previews.Clear();
            var id = Guid.NewGuid().ToString("N");
            Previews.Add(id, new EditPreview(preview, apply));
            return new Response { preview_id = id, preview = preview };
        }

        private static Response Apply(string id)
        {
            if (string.IsNullOrEmpty(id) || !Previews.TryGetValue(id, out var entry))
                throw new InvalidOperationException("This preview is unavailable. Generate a fresh preview.");
            Previews.Remove(id);
            if (DateTime.UtcNow >= entry.Expires)
                throw new InvalidOperationException("This preview expired. Generate a fresh preview.");
            entry.Apply();
            return new Response { applied = true, preview = entry.Preview };
        }

        internal static Object ResolveReference(Scene scene, Binding binding, Type expectedType = null)
        {
            if (!string.IsNullOrWhiteSpace(binding.asset_path))
            {
                if (!string.IsNullOrWhiteSpace(binding.scene_object) ||
                    !string.IsNullOrWhiteSpace(binding.object_id) ||
                    !string.IsNullOrWhiteSpace(binding.hierarchy_path) ||
                    !string.IsNullOrWhiteSpace(binding.component))
                    throw new ArgumentException("An asset binding accepts only asset_path.");
                var assetPath = AssetPath(binding.asset_path);
                var asset = AssetDatabase.LoadMainAssetAtPath(assetPath);
                if (asset == null)
                    throw new ArgumentException("Asset not found: " + binding.asset_path);
                if (expectedType != null && !expectedType.IsInstanceOfType(asset))
                {
                    foreach (var sub in AssetDatabase.LoadAllAssetsAtPath(assetPath))
                    {
                        if (sub != null && expectedType.IsInstanceOfType(sub))
                            return sub;
                    }
                }
                return asset;
            }

            GameObject match = null;
            if (!string.IsNullOrWhiteSpace(binding.object_id))
            {
                if (!int.TryParse(binding.object_id.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var id) ||
                    !(EditorUtility.InstanceIDToObject(id) is GameObject found) ||
                    EditorUtility.IsPersistent(found) ||
                    found.scene != scene)
                    throw new ArgumentException("Scene object not found in this scope for object_id: " + binding.object_id);
                match = found;
            }
            else if (!string.IsNullOrWhiteSpace(binding.hierarchy_path))
            {
                var targetPath = binding.hierarchy_path.Trim().Replace('\\', '/').Trim('/');
                var exactMatches = new List<GameObject>();
                var plainMatches = new List<GameObject>();
                foreach (var root in scene.GetRootGameObjects())
                {
                    foreach (var item in root.GetComponentsInChildren<Transform>(true))
                    {
                        var full = HarnessSceneEdit.HierarchyPath(item.gameObject);
                        if (string.Equals(full, targetPath, StringComparison.Ordinal))
                            exactMatches.Add(item.gameObject);
                        else if (string.Equals(StripSiblingIndices(full), targetPath, StringComparison.Ordinal))
                            plainMatches.Add(item.gameObject);
                    }
                }
                var chosen = exactMatches.Count > 0 ? exactMatches : plainMatches;
                if (chosen.Count == 0)
                    throw new ArgumentException("Scene object not found at hierarchy_path: " + binding.hierarchy_path);
                if (chosen.Count > 1)
                    throw new ArgumentException("Multiple scene objects matched hierarchy_path \"" + binding.hierarchy_path +
                        "\". Pass object_id instead: " + DescribeObjectChoices(chosen));
                match = chosen[0];
            }
            else if (!string.IsNullOrWhiteSpace(binding.scene_object))
            {
                var matches = new List<GameObject>();
                foreach (var root in scene.GetRootGameObjects())
                {
                    foreach (var item in root.GetComponentsInChildren<Transform>(true))
                    {
                        if (item.name == binding.scene_object)
                            matches.Add(item.gameObject);
                    }
                }
                if (matches.Count == 0)
                    throw new ArgumentException("Scene object not found: " + binding.scene_object);
                if (matches.Count > 1)
                    throw new ArgumentException("More than one scene object is named \"" + binding.scene_object +
                        "\". Specify object_id or hierarchy_path instead: " + DescribeObjectChoices(matches));
                match = matches[0];
            }
            else
            {
                throw new ArgumentException("Specify object_id, hierarchy_path, scene_object, or asset_path.");
            }

            if (string.IsNullOrWhiteSpace(binding.component))
            {
                if (expectedType != null && !expectedType.IsInstanceOfType(match) &&
                    typeof(Component).IsAssignableFrom(expectedType))
                {
                    var autoMatches = new List<Component>();
                    foreach (var comp in match.GetComponents<Component>())
                    {
                        if (comp != null && expectedType.IsInstanceOfType(comp))
                            autoMatches.Add(comp);
                    }
                    if (autoMatches.Count == 1)
                        return autoMatches[0];
                    if (autoMatches.Count > 1)
                        throw new ArgumentException("Multiple " + expectedType.Name + " components found on \"" +
                            match.name + "\". Specify component explicitly: " + DescribeComponentTypes(autoMatches));
                    throw new ArgumentException("Object \"" + match.name + "\" has no " + expectedType.Name +
                        " component for field \"" + (binding.field ?? "") + "\". Available components: " +
                        DescribeGameObjectComponents(match));
                }
                return match;
            }
            Component result = null;
            foreach (var component in match.GetComponents<Component>())
            {
                if (component == null)
                    continue;
                var type = component.GetType();
                if (type.Name != binding.component && type.FullName != binding.component)
                    continue;
                if (result != null)
                    throw new ArgumentException("More than one matching component on " + match.name);
                result = component;
            }
            if (result == null)
                throw new ArgumentException("Component \"" + binding.component + "\" not found on " + match.name);
            return result;
        }

        internal static Object AssignObjectReference(SerializedProperty property, Object resolvedRef, Binding binding)
        {
            property.objectReferenceValue = resolvedRef;
            if (resolvedRef == null || property.objectReferenceValue == resolvedRef)
                return resolvedRef;
            if (binding != null && !string.IsNullOrWhiteSpace(binding.asset_path))
            {
                var assetPath = AssetPath(binding.asset_path);
                foreach (var sub in AssetDatabase.LoadAllAssetsAtPath(assetPath))
                {
                    if (sub == null || sub == resolvedRef)
                        continue;
                    property.objectReferenceValue = sub;
                    if (property.objectReferenceValue == sub)
                        return sub;
                }
            }
            if (resolvedRef is GameObject go && (binding == null || string.IsNullOrWhiteSpace(binding.component)))
            {
                var matches = new List<Component>();
                foreach (var comp in go.GetComponents<Component>())
                {
                    if (comp == null)
                        continue;
                    property.objectReferenceValue = comp;
                    if (property.objectReferenceValue == comp)
                    {
                        matches.Add(comp);
                        property.objectReferenceValue = null;
                    }
                }
                if (matches.Count == 1)
                {
                    property.objectReferenceValue = matches[0];
                    if (property.objectReferenceValue == matches[0])
                        return matches[0];
                }
                if (matches.Count > 1)
                    throw new ArgumentException("Multiple compatible components on \"" + go.name + "\" for field \"" +
                        property.propertyPath + "\". Specify object_ref.component explicitly: " +
                        DescribeComponentTypes(matches));
            }
            return null;
        }

        internal static string DescribeComponentTypes(List<Component> components)
        {
            var names = new List<string>();
            for (var i = 0; i < Math.Min(8, components.Count); i++)
                if (components[i] != null)
                    names.Add(components[i].GetType().Name);
            return names.Count > 0 ? string.Join(", ", names) : "(none)";
        }

        internal static string DescribeGameObjectComponents(GameObject go)
        {
            if (go == null)
                return "(none)";
            var list = new List<Component>();
            foreach (var comp in go.GetComponents<Component>())
                if (comp != null)
                    list.Add(comp);
            return DescribeComponentTypes(list);
        }

        private static string StripSiblingIndices(string path)
        {
            var parts = path.Split('/');
            for (var i = 0; i < parts.Length; i++)
            {
                var seg = parts[i];
                var idx = seg.LastIndexOf(" [", StringComparison.Ordinal);
                if (idx > 0 && seg.EndsWith("]", StringComparison.Ordinal))
                    parts[i] = seg.Substring(0, idx);
            }
            return string.Join("/", parts);
        }

        private static string DescribeObjectChoices(List<GameObject> items)
        {
            var sample = new List<string>();
            for (var i = 0; i < Math.Min(6, items.Count); i++)
                sample.Add(HarnessSceneEdit.HierarchyPath(items[i]) + " (object_id=" +
                    items[i].GetInstanceID().ToString(CultureInfo.InvariantCulture) + ")");
            return string.Join("; ", sample);
        }

        internal static string AssetPath(string value)
        {
            if (string.IsNullOrWhiteSpace(value))
                throw new ArgumentException("Specify an Assets/ path.");
            var path = value.Replace('\\', '/');
            if (!path.StartsWith("Assets/", StringComparison.Ordinal) ||
                Array.Exists(path.Split('/'), part => part == ".." || part == "." || part.Length == 0))
                throw new ArgumentException("Specify a path inside Assets.");
            return path;
        }

        private sealed class EditPreview
        {
            internal readonly string Preview;
            internal readonly Action Apply;
            internal readonly DateTime Expires = DateTime.UtcNow.AddMinutes(10);
            internal EditPreview(string preview, Action apply) { Preview = preview; Apply = apply; }
        }

        [Serializable]
        internal sealed class Request
        {
            public string project = null;
            public string operation = null;
            public string selection = null;
            public string script = null;
            public string component_type = null;
            public Binding[] bindings = null;
            public string preview_id = null;
            public string scope = null;
            public string path = null;
            public string object_id = null;
            public string parent_id = null;
            public string name_contains = null;
            public bool direct_children = false;
            public string name = null;
            public bool has_name = false;
            public string tag = null;
            public bool has_tag = false;
            public string layer = null;
            public bool has_layer = false;
            public bool is_static = false;
            public bool has_is_static = false;
            public bool include_children = false;
            public int component_index = -1;
            public string field = null;
            public string value = null;
            public Binding object_ref = null;
            public bool has_object_ref = false;
            public FieldChange[] changes = null;
            public Position position = null;
            public bool has_position = false;
            public Position euler = null;
            public bool has_euler = false;
            public Position scale = null;
            public bool has_scale = false;
            public Vec2 anchored_position = null;
            public bool has_anchored_position = false;
            public Vec2 size_delta = null;
            public bool has_size_delta = false;
            public Vec2 anchor_min = null;
            public bool has_anchor_min = false;
            public Vec2 anchor_max = null;
            public bool has_anchor_max = false;
            public Vec2 pivot = null;
            public bool has_pivot = false;
            public Vec2 offset_min = null;
            public bool has_offset_min = false;
            public Vec2 offset_max = null;
            public bool has_offset_max = false;
            public bool active = false;
            public bool world_position_stays = true;
            public string asset_path = null;
            public string folder = null;
            public string filter = null;
            public int max_results = 0;
            public string view = null;
            public string window = null;
            public int width = 0;
            public int height = 0;
            public string action = null;
            public string mode = null;
            public bool save_current = false;
            public bool clear = false;
            public bool focus_scene_view = false;
            public bool ping = true;
            public string menu_path = null;
            public string shader = null;
            public MaterialProp[] properties = null;
            public int slot = 0;
            public bool overwrite = false;
            public bool connect = true;
            public bool completely = false;
            public string color = null;
            public string text = null;
            public string text_color = null;
            public float font_size = 0f;
            public bool use_tmp = true;
            public string font_path = null;
            public string text_alignment = null;
            public bool preserve_aspect = false;
            public string target_object_id = null;
            public string target_component = null;
            public string method_name = null;
            public string event_field = null;
            public string field_prefix = null;
            public string destination_path = null;
            public string texture_type = null;
            public string sprite_mode = null;
            public float pixels_per_unit = 0f;
            public bool has_pixels_per_unit = false;
            public bool alpha_is_transparency = false;
            public bool has_alpha_is_transparency = false;
            public bool srgb = true;
            public bool has_srgb = false;
            public bool mipmap_enabled = true;
            public bool has_mipmap_enabled = false;
            public bool is_readable = false;
            public bool has_is_readable = false;
            public string filter_mode = null;
            public string wrap_mode = null;
            public int max_size = 0;
            public bool has_max_size = false;
            public float global_scale = 1f;
            public bool has_global_scale = false;
            public bool use_file_scale = true;
            public bool has_use_file_scale = false;
            public bool bake_axis_conversion = false;
            public bool has_bake_axis_conversion = false;
            public bool add_collider = false;
            public bool has_add_collider = false;
            public bool import_cameras = false;
            public bool has_import_cameras = false;
            public bool import_lights = false;
            public bool has_import_lights = false;
            public string mesh_compression = null;
            public string animation_type = null;
            public string material_import_mode = null;
            public int offset = -1;
        }

        [Serializable]
        internal sealed class MaterialProp
        {
            public string name = null;
            public string type = null;
            public string value = null;
        }

        [Serializable]
        internal sealed class Vec2
        {
            public float x;
            public float y;
            internal Vector2 Vector => new Vector2(x, y);
        }

        [Serializable]
        internal sealed class Position
        {
            public float x;
            public float y;
            public float z;
            internal Vector3 Vector => new Vector3(x, y, z);
        }

        [Serializable]
        internal sealed class FieldChange
        {
            public string object_id = null;
            public int component_index = -1;
            public string field = null;
            public string value = null;
            public Binding object_ref = null;
            public bool has_object_ref = false;
        }

        [Serializable]
        internal sealed class Binding
        {
            public string field = null;
            public string scene_object = null;
            public string object_id = null;
            public string hierarchy_path = null;
            public string component = null;
            public string asset_path = null;
            public bool clear = false;
        }

        [Serializable]
        internal sealed class SelectedObject
        {
            public string name;
            public string object_id;
            public string hierarchy_path;
            public string scene;
            public string scope;
            public string asset_path;
        }

        [Serializable]
        internal sealed class Response
        {
            public string error;
            public string project;
            public string scene;
            public string scope;
            public string object_id;
            public string target;
            public string selection;
            public int selected_count;
            public SelectedObject[] objects;
            public string preview_id;
            public string preview;
            public bool applied;
        }
    }
}
