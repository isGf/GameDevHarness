using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Request = GameDevHarness.UnityEditor.HarnessEditorCommands.Request;
using Response = GameDevHarness.UnityEditor.HarnessEditorCommands.Response;
using Object = UnityEngine.Object;

namespace GameDevHarness.UnityEditor
{
    internal static class HarnessEditorOperations
    {
        private const string SceneScope = "scene";
        private const string PrefabScope = "prefab_asset";
        private const int PageSize = 30;
        private const int InspectorFieldPageSize = 24;
        private const int MaxEditableDepth = 3;
        private const int MaxArraySizeEdit = 256;
        private const string UndoLabel = "GameDevHarness Unity Edit";

        internal static string Execute(Request request, Func<string, Action, Response> store)
        {
            switch (request.operation)
            {
                case "unity_console": return HarnessEditorConsole.Read(request.offset, request.clear);
                case "unity_refresh": return Refresh();
                case "unity_hierarchy": return JsonUtility.ToJson(Hierarchy(request));
                case "unity_inspector": return JsonUtility.ToJson(Inspector(request));
                case "unity_preview_set_field": return JsonUtility.ToJson(SetField(request, store));
                case "unity_preview_transform": return JsonUtility.ToJson(TransformEdit(request, store));
                case "unity_preview_create_object": return JsonUtility.ToJson(Create(request, store));
                case "unity_preview_set_active": return JsonUtility.ToJson(SetActiveEdit(request, store));
                case "unity_preview_reparent": return JsonUtility.ToJson(ReparentEdit(request, store));
                case "unity_preview_instantiate_prefab": return JsonUtility.ToJson(InstantiatePrefabEdit(request, store));
                case "unity_preview_remove_component": return JsonUtility.ToJson(RemoveComponentEdit(request, store));
                case "unity_preview_delete_object": return JsonUtility.ToJson(DeleteObjectEdit(request, store));
                case "harness_unity_live_status": return HarnessEditorConsole.LiveStatus(SceneManager.GetActiveScene().name);
                case "harness_unity_status": return "{\"connected\":true}";
                default: throw new ArgumentException("Unknown Unity operation.");
            }
        }

        private static string Refresh()
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode)
                throw new InvalidOperationException("Exit Play Mode before refreshing assets.");
            AssetDatabase.Refresh(ImportAssetOptions.Default);
            return HarnessEditorConsole.LiveStatus(SceneManager.GetActiveScene().name);
        }

        internal static GameObject[] Roots(Request request, bool write = false)
        {
            switch (request.scope)
            {
                case SceneScope:
                    var scene = SceneManager.GetSceneByPath(request.path ?? "");
                    if (!scene.IsValid() || !scene.isLoaded || EditorSceneManager.IsPreviewScene(scene))
                        throw new ArgumentException("Specify the path of a loaded, saved scene in Assets.");
                    return scene.GetRootGameObjects();
                case PrefabScope:
                    var path = HarnessEditorCommands.AssetPath(request.path);
                    if (!path.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase))
                        throw new ArgumentException("Specify an Assets/*.prefab path.");
                    var stage = PrefabStageUtility.GetCurrentPrefabStage();
                    if (stage != null && stage.assetPath == path && stage.prefabContentsRoot != null)
                        return new[] { stage.prefabContentsRoot };
                    if (write)
                        throw new InvalidOperationException("Open this Prefab in Prefab Mode, then inspect it again before editing.");
                    var asset = AssetDatabase.LoadAssetAtPath<GameObject>(path);
                    if (asset != null)
                        return new[] { asset };
                    throw new ArgumentException("Prefab asset not found.");
                default: throw new ArgumentException("Use scene or prefab_asset scope.");
            }
        }

        private static bool InScope(Request request, GameObject target, GameObject[] roots)
        {
            if (target == null)
                return false;
            if (request.scope == SceneScope)
                return !EditorUtility.IsPersistent(target) && !EditorSceneManager.IsPreviewScene(target.scene)
                    && target.scene.isLoaded && target.scene.path == request.path;
            var root = roots[0];
            return root == target || target.transform.IsChildOf(root.transform);
        }

        internal static GameObject ResolveTarget(Request request, bool write = false)
        {
            return Target(request, write);
        }

        private static GameObject Target(Request request, bool write = false)
        {
            var roots = Roots(request, write);
            if (!int.TryParse(request.object_id, NumberStyles.Integer, CultureInfo.InvariantCulture, out var id) ||
                !(EditorUtility.InstanceIDToObject(id) is GameObject target) || !InScope(request, target, roots))
                throw new ArgumentException("Object is unavailable in this scope. Query the hierarchy again.");
            if (write && (target.hideFlags & (HideFlags.NotEditable | HideFlags.DontSaveInEditor)) != 0)
                throw new InvalidOperationException("This object is not editable.");
            return target;
        }

        internal static IEnumerable<GameObject> Walk(GameObject[] roots)
        {
            foreach (var root in roots)
            {
                var node = root.transform;
                while (node != null)
                {
                    yield return node.gameObject;
                    if (node.childCount > 0)
                    {
                        node = node.GetChild(0);
                        continue;
                    }
                    while (node != root.transform && node.GetSiblingIndex() + 1 >= node.parent.childCount)
                        node = node.parent;
                    node = node == root.transform ? null : node.parent.GetChild(node.GetSiblingIndex() + 1);
                }
            }
        }

        private static Page Hierarchy(Request request)
        {
            var page = new Page { scope = request.scope, path = request.path };
            if (string.IsNullOrEmpty(request.path) && request.scope == SceneScope)
            {
                var scenes = new List<string>();
                for (var i = 0; i < SceneManager.sceneCount; i++)
                {
                    var scene = SceneManager.GetSceneAt(i);
                    if (scene.isLoaded && !string.IsNullOrEmpty(scene.path) && !EditorSceneManager.IsPreviewScene(scene))
                        scenes.Add(scene.path);
                }
                page.scenes = scenes.ToArray();
                return page;
            }

            var roots = Roots(request);
            IEnumerable<GameObject> source;
            if (!string.IsNullOrEmpty(request.parent_id))
            {
                if (!int.TryParse(request.parent_id, NumberStyles.Integer, CultureInfo.InvariantCulture, out var parentId) ||
                    !(EditorUtility.InstanceIDToObject(parentId) is GameObject parentObj) || !InScope(request, parentObj, roots))
                    throw new ArgumentException("Parent object is unavailable in this scope. Query the hierarchy again.");
                var children = new List<GameObject>(parentObj.transform.childCount);
                for (var i = 0; i < parentObj.transform.childCount; i++)
                    children.Add(parentObj.transform.GetChild(i).gameObject);
                source = children;
            }
            else if (request.direct_children && string.IsNullOrEmpty(request.name_contains))
            {
                source = roots;
            }
            else
            {
                source = Walk(roots);
            }

            var filter = request.name_contains?.Trim();
            var hasFilter = !string.IsNullOrEmpty(filter);
            var items = new List<Node>();
            var offset = Math.Max(0, request.offset);
            var matched = 0;
            foreach (var obj in source)
            {
                if (hasFilter &&
                    obj.name.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0 &&
                    HarnessSceneEdit.HierarchyPath(obj).IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0)
                    continue;
                if (matched >= offset && items.Count < PageSize)
                {
                    var parent = obj.transform.parent;
                    items.Add(new Node
                    {
                        id = Id(obj), parent_id = parent == null ? "" : Id(parent.gameObject),
                        name = Clip(obj.name), hierarchy_path = Clip(HarnessSceneEdit.HierarchyPath(obj)),
                        active = obj.activeSelf, prefab_source = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(obj),
                        child_count = obj.transform.childCount,
                    });
                }
                matched++;
            }
            page.total_count = matched;
            page.next_offset = offset + items.Count < matched ? offset + items.Count : -1;
            page.objects = items.ToArray();
            return page;
        }

        private static Page Inspector(Request request)
        {
            var obj = Target(request);
            var transform = obj.transform;
            var parent = transform.parent;
            var page = new Page
            {
                scope = request.scope, path = request.path, object_id = Id(obj),
                hierarchy_path = Clip(HarnessSceneEdit.HierarchyPath(obj)),
                prefab_source = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(obj),
                local_position = transform.localPosition,
                local_euler = transform.localEulerAngles,
                local_scale = transform.localScale,
                world_position = transform.position,
                world_euler = transform.eulerAngles,
                lossy_scale = transform.lossyScale,
                active_self = obj.activeSelf,
                active_in_hierarchy = obj.activeInHierarchy,
                tag = obj.tag,
                layer = obj.layer,
                layer_name = LayerMask.LayerToName(obj.layer),
                is_static = obj.isStatic,
                parent_id = parent == null ? "" : Id(parent.gameObject),
                parent_name = parent == null ? "" : Clip(parent.name),
            };
            if (transform is RectTransform rt)
            {
                page.has_rect_transform = true;
                page.anchored_position = rt.anchoredPosition;
                page.size_delta = rt.sizeDelta;
                page.anchor_min = rt.anchorMin;
                page.anchor_max = rt.anchorMax;
                page.pivot = rt.pivot;
                page.offset_min = rt.offsetMin;
                page.offset_max = rt.offsetMax;
            }
            var renderers = obj.GetComponentsInChildren<Renderer>(false);
            if (renderers != null && renderers.Length > 0)
            {
                var combined = renderers[0].bounds;
                for (var i = 1; i < renderers.Length; i++)
                    combined.Encapsulate(renderers[i].bounds);
                page.has_bounds = true;
                page.bounds_center = combined.center;
                page.bounds_size = combined.size;
            }
            if (request.component_index < 0)
            {
                var components = obj.GetComponents<Component>();
                var offset = Math.Max(0, request.offset);
                var list = new List<ComponentInfo>();
                for (var index = offset; index < components.Length && list.Count < PageSize; index++)
                {
                    var component = components[index];
                    list.Add(new ComponentInfo { index = index, type = Clip(component == null ? "(missing script)" : component.GetType().FullName) });
                }
                page.next_offset = offset < components.Length - list.Count ? offset + list.Count : -1;
                page.components = list.ToArray();
                return page;
            }
            using (var data = new SerializedObject(ComponentAt(obj, request.component_index)))
            {
                var fields = new List<FieldInfo>();
                var offset = Math.Max(0, request.offset);
                var prefix = (request.field_prefix ?? "").Trim();
                var index = 0;
                if (!string.IsNullOrEmpty(prefix))
                {
                    var rootProp = data.FindProperty(prefix);
                    if (rootProp == null)
                        throw new ArgumentException("Serialized field not found for field_prefix: " + prefix);
                    var iter = rootProp.Copy();
                    var end = rootProp.GetEndProperty();
                    var enter = true;
                    while (iter.NextVisible(enter) && !SerializedProperty.EqualContents(iter, end))
                    {
                        enter = iter.depth < rootProp.depth + 2;
                        if (index++ < offset)
                            continue;
                        if (fields.Count == InspectorFieldPageSize)
                        {
                            page.next_offset = offset + fields.Count;
                            break;
                        }
                        fields.Add(new FieldInfo
                        {
                            path = Clip(iter.propertyPath), type = iter.propertyType.ToString(),
                            value = Clip(Value(iter)), editable = CanEdit(iter),
                        });
                    }
                    if (fields.Count == 0 && index == 0)
                    {
                        fields.Add(new FieldInfo
                        {
                            path = Clip(rootProp.propertyPath), type = rootProp.propertyType.ToString(),
                            value = Clip(Value(rootProp)), editable = CanEdit(rootProp),
                        });
                    }
                }
                else
                {
                    var iterator = data.GetIterator();
                    for (var found = iterator.NextVisible(true); found; found = iterator.NextVisible(false))
                    {
                        if (index++ < offset)
                            continue;
                        if (fields.Count == InspectorFieldPageSize)
                        {
                            page.next_offset = offset + fields.Count;
                            break;
                        }
                        fields.Add(new FieldInfo
                        {
                            path = Clip(iterator.propertyPath), type = iterator.propertyType.ToString(),
                            value = Clip(Value(iterator)), editable = CanEdit(iterator),
                        });
                    }
                }
                page.fields = fields.ToArray();
            }
            return page;
        }

        private static Component ComponentAt(GameObject obj, int index)
        {
            var components = obj.GetComponents<Component>();
            if (index < 0 || index >= components.Length || components[index] == null)
                throw new ArgumentException("Component is unavailable. Inspect the object again.");
            return components[index];
        }

        private static bool IsArraySizeProperty(SerializedProperty property)
        {
            return property != null &&
                property.propertyType == SerializedPropertyType.Integer &&
                property.propertyPath != null &&
                property.propertyPath.EndsWith(".Array.size", StringComparison.Ordinal);
        }

        private static bool CanEdit(SerializedProperty property)
        {
            if (property == null || !property.editable || property.depth > MaxEditableDepth ||
                (property.isArray && property.propertyType != SerializedPropertyType.String) ||
                property.propertyPath == "m_Script" || property.propertyPath == "m_GameObject" ||
                property.serializedObject.targetObject is Transform)
                return false;
            switch (property.propertyType)
            {
                case SerializedPropertyType.Integer:
                    return property.type == "int" || IsArraySizeProperty(property);
                case SerializedPropertyType.Boolean:
                case SerializedPropertyType.Float:
                case SerializedPropertyType.String:
                case SerializedPropertyType.Enum:
                case SerializedPropertyType.ObjectReference:
                case SerializedPropertyType.Vector2:
                case SerializedPropertyType.Vector3:
                case SerializedPropertyType.Vector4:
                case SerializedPropertyType.Color:
                case SerializedPropertyType.LayerMask:
                case SerializedPropertyType.Vector2Int:
                case SerializedPropertyType.Vector3Int:
                    return true;
                default:
                    return false;
            }
        }

        private static string FormatLayerMask(int mask)
        {
            if (mask == 0)
                return "0 (Nothing)";
            if (mask == -1)
                return "-1 (Everything)";
            var names = new List<string>();
            for (var i = 0; i < 32; i++)
            {
                if ((mask & (1 << i)) == 0)
                    continue;
                var layerName = LayerMask.LayerToName(i);
                names.Add(string.IsNullOrEmpty(layerName) ? ("Layer" + i) : layerName);
            }
            return mask.ToString(CultureInfo.InvariantCulture) + " (" + string.Join(", ", names) + ")";
        }

        private static string Value(SerializedProperty property)
        {
            switch (property.propertyType)
            {
                case SerializedPropertyType.Integer: return property.longValue.ToString(CultureInfo.InvariantCulture);
                case SerializedPropertyType.Boolean: return property.boolValue ? "true" : "false";
                case SerializedPropertyType.Float: return property.doubleValue.ToString("R", CultureInfo.InvariantCulture);
                case SerializedPropertyType.String: return property.stringValue;
                case SerializedPropertyType.Enum:
                    var index = property.enumValueIndex;
                    return index >= 0 && index < property.enumNames.Length ? property.enumNames[index] : property.intValue.ToString();
                case SerializedPropertyType.Vector2: return property.vector2Value.ToString("F4");
                case SerializedPropertyType.Vector3: return property.vector3Value.ToString("F4");
                case SerializedPropertyType.Vector4: return property.vector4Value.ToString("F4");
                case SerializedPropertyType.Vector2Int: return "(" + property.vector2IntValue.x + ", " + property.vector2IntValue.y + ")";
                case SerializedPropertyType.Vector3Int: return "(" + property.vector3IntValue.x + ", " + property.vector3IntValue.y + ", " + property.vector3IntValue.z + ")";
                case SerializedPropertyType.Color:
                    var c = property.colorValue;
                    return c.ToString("F3") + " #" + ColorUtility.ToHtmlStringRGBA(c);
                case SerializedPropertyType.LayerMask:
                    return FormatLayerMask(property.intValue);
                case SerializedPropertyType.ObjectReference:
                    var reference = property.objectReferenceValue;
                    if (reference == null)
                        return property.objectReferenceInstanceIDValue == 0 ? "(none)" : "(missing)";
                    if (EditorUtility.IsPersistent(reference))
                        return AssetDatabase.GetAssetPath(reference) + " (" + reference.name + ")";
                    var obj = reference is Component component ? component.gameObject : reference as GameObject;
                    return obj != null ? HarnessSceneEdit.HierarchyPath(obj) : reference.name;
                default:
                    if (property.isArray)
                        return "(" + property.arraySize + " items)";
                    return property.hasVisibleChildren ? "(" + property.type + ")" : "";
            }
        }

        private static float[] ParseFloatTuple(string raw, int minCount, int maxCount)
        {
            if (string.IsNullOrWhiteSpace(raw))
                return null;
            var s = raw.Trim();
            if (s.StartsWith("RGBA(", StringComparison.OrdinalIgnoreCase) && s.EndsWith(")", StringComparison.Ordinal))
                s = s.Substring(5, s.Length - 6).Trim();
            else if ((s.StartsWith("(") && s.EndsWith(")")) || (s.StartsWith("[") && s.EndsWith("]")))
                s = s.Substring(1, s.Length - 2).Trim();
            if (s.StartsWith("{") && s.EndsWith("}"))
            {
                var extracted = new List<float>();
                foreach (var key in new[] { "\"x\"", "\"y\"", "\"z\"", "\"w\"", "\"r\"", "\"g\"", "\"b\"", "\"a\"" })
                {
                    var kIdx = s.IndexOf(key, StringComparison.OrdinalIgnoreCase);
                    if (kIdx < 0) continue;
                    var colon = s.IndexOf(':', kIdx + key.Length);
                    if (colon < 0) continue;
                    var tail = s.Substring(colon + 1).TrimStart();
                    var end = 0;
                    while (end < tail.Length && (char.IsDigit(tail[end]) || tail[end] == '.' || tail[end] == '-' || tail[end] == '+' || tail[end] == 'e' || tail[end] == 'E'))
                        end++;
                    if (end > 0 && float.TryParse(tail.Substring(0, end), NumberStyles.Float, CultureInfo.InvariantCulture, out var num) && !float.IsNaN(num) && !float.IsInfinity(num))
                        extracted.Add(num);
                }
                if (extracted.Count >= minCount && extracted.Count <= maxCount)
                    return extracted.ToArray();
                return null;
            }
            var parts = s.Split(new[] { ',', ';', ' ' }, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length < minCount || parts.Length > maxCount)
                return null;
            var values = new float[parts.Length];
            for (var i = 0; i < parts.Length; i++)
            {
                if (!float.TryParse(parts[i], NumberStyles.Float, CultureInfo.InvariantCulture, out var num) ||
                    float.IsNaN(num) || float.IsInfinity(num))
                    return null;
                values[i] = num;
            }
            return values;
        }

        private static bool TryParseColorValue(string raw, out Color color)
        {
            color = Color.white;
            if (string.IsNullOrWhiteSpace(raw))
                return false;
            var s = raw.Trim();
            if (s.StartsWith("#", StringComparison.Ordinal))
                return ColorUtility.TryParseHtmlString(s, out color);
            if (ColorUtility.TryParseHtmlString(s, out color))
                return true;
            var nums = ParseFloatTuple(s, 3, 4);
            if (nums == null)
                return false;
            var maxVal = Mathf.Max(nums[0], Mathf.Max(nums[1], nums[2]));
            var scale = maxVal > 1.0001f ? (1f / 255f) : 1f;
            color = new Color(
                Mathf.Clamp01(nums[0] * scale),
                Mathf.Clamp01(nums[1] * scale),
                Mathf.Clamp01(nums[2] * scale),
                nums.Length >= 4 ? Mathf.Clamp01(nums[3] * (nums[3] > 1.0001f ? (1f / 255f) : 1f)) : 1f
            );
            return true;
        }

        private static bool TryParseLayerMaskValue(string raw, out int mask)
        {
            mask = 0;
            if (string.IsNullOrWhiteSpace(raw))
                return false;
            var s = raw.Trim();
            if (string.Equals(s, "Nothing", StringComparison.OrdinalIgnoreCase) || string.Equals(s, "None", StringComparison.OrdinalIgnoreCase))
            {
                mask = 0;
                return true;
            }
            if (string.Equals(s, "Everything", StringComparison.OrdinalIgnoreCase) || string.Equals(s, "All", StringComparison.OrdinalIgnoreCase))
            {
                mask = -1;
                return true;
            }
            if (int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out mask))
                return true;
            var parts = s.Split(new[] { ',', '|', ';' }, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length == 0)
                return false;
            var combined = 0;
            foreach (var part in parts)
            {
                var token = part.Trim();
                if (int.TryParse(token, NumberStyles.Integer, CultureInfo.InvariantCulture, out var layerIdx))
                {
                    if (layerIdx < 0 || layerIdx > 31)
                        return false;
                    combined |= 1 << layerIdx;
                }
                else
                {
                    var named = LayerMask.NameToLayer(token);
                    if (named < 0)
                        return false;
                    combined |= 1 << named;
                }
            }
            mask = combined;
            return true;
        }

        private static void WriteValue(SerializedProperty property, string value)
        {
            switch (property.propertyType)
            {
                case SerializedPropertyType.Integer:
                    if (IsArraySizeProperty(property))
                    {
                        if (int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out var arrSize) &&
                            arrSize >= 0 && arrSize <= MaxArraySizeEdit)
                        {
                            property.intValue = arrSize;
                            return;
                        }
                        throw new ArgumentException("Array size must be an integer between 0 and " + MaxArraySizeEdit + ".");
                    }
                    // Restrict integers to the common signed 32-bit representation.
                    if (property.type != "int") break;
                    if (int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out var integer))
                    {
                        property.intValue = integer;
                        return;
                    }
                    break;
                case SerializedPropertyType.Float:
                    if (double.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out var number) &&
                        !double.IsNaN(number) && !double.IsInfinity(number) &&
                        (property.type == "double" || Math.Abs(number) <= float.MaxValue))
                    {
                        property.doubleValue = number;
                        return;
                    }
                    break;
                case SerializedPropertyType.Boolean:
                    if (bool.TryParse(value, out var boolean))
                    {
                        property.boolValue = boolean;
                        return;
                    }
                    break;
                case SerializedPropertyType.String:
                    if (value != null && value.Length <= 4096)
                    {
                        property.stringValue = value;
                        return;
                    }
                    break;
                case SerializedPropertyType.Enum:
                    var index = Array.IndexOf(property.enumNames, value);
                    if (index < 0 && property.enumDisplayNames != null)
                        index = Array.IndexOf(property.enumDisplayNames, value);
                    if (index < 0 && int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out var enumIdx) &&
                        enumIdx >= 0 && enumIdx < property.enumNames.Length)
                        index = enumIdx;
                    if (index >= 0)
                    {
                        property.enumValueIndex = index;
                        return;
                    }
                    break;
                case SerializedPropertyType.Vector2:
                {
                    var v = ParseFloatTuple(value, 2, 2);
                    if (v != null)
                    {
                        property.vector2Value = new Vector2(v[0], v[1]);
                        return;
                    }
                    throw new ArgumentException("Vector2 expects \"x, y\" (e.g. \"10, 20\").");
                }
                case SerializedPropertyType.Vector3:
                {
                    var v = ParseFloatTuple(value, 3, 3);
                    if (v != null)
                    {
                        property.vector3Value = new Vector3(v[0], v[1], v[2]);
                        return;
                    }
                    throw new ArgumentException("Vector3 expects \"x, y, z\" (e.g. \"1, 2, 3\").");
                }
                case SerializedPropertyType.Vector4:
                {
                    var v = ParseFloatTuple(value, 4, 4);
                    if (v != null)
                    {
                        property.vector4Value = new Vector4(v[0], v[1], v[2], v[3]);
                        return;
                    }
                    throw new ArgumentException("Vector4 expects \"x, y, z, w\".");
                }
                case SerializedPropertyType.Vector2Int:
                {
                    var v = ParseFloatTuple(value, 2, 2);
                    if (v != null)
                    {
                        property.vector2IntValue = new Vector2Int(Mathf.RoundToInt(v[0]), Mathf.RoundToInt(v[1]));
                        return;
                    }
                    throw new ArgumentException("Vector2Int expects \"x, y\".");
                }
                case SerializedPropertyType.Vector3Int:
                {
                    var v = ParseFloatTuple(value, 3, 3);
                    if (v != null)
                    {
                        property.vector3IntValue = new Vector3Int(Mathf.RoundToInt(v[0]), Mathf.RoundToInt(v[1]), Mathf.RoundToInt(v[2]));
                        return;
                    }
                    throw new ArgumentException("Vector3Int expects \"x, y, z\".");
                }
                case SerializedPropertyType.Color:
                {
                    if (TryParseColorValue(value, out var parsedColor))
                    {
                        property.colorValue = parsedColor;
                        return;
                    }
                    throw new ArgumentException("Color expects \"#RRGGBB\", \"#RRGGBBAA\", or \"r, g, b[, a]\".");
                }
                case SerializedPropertyType.LayerMask:
                {
                    if (TryParseLayerMaskValue(value, out var parsedMask))
                    {
                        property.intValue = parsedMask;
                        return;
                    }
                    throw new ArgumentException("LayerMask expects an integer mask, \"Everything\", \"Nothing\", or comma-separated layer names.");
                }
            }
            throw new ArgumentException("Invalid value for this field (" + property.propertyType + ").");
        }

        private sealed class PreparedFieldChange
        {
            internal GameObject Target;
            internal string Location;
            internal string Scope;
            internal int ComponentIndex;
            internal Component Component;
            internal string FieldName;
            internal string PropertyPath;
            internal SerializedPropertyType PropertyType;
            internal string Before;
            internal string After;
            internal string Value;
            internal HarnessEditorCommands.Binding ObjectRef;
            internal bool HasObjectRef;
            internal Object ResolvedRef;
        }

        private static PreparedFieldChange PrepareOneFieldChange(
            Request request,
            GameObject[] roots,
            string objectId,
            int componentIndex,
            string fieldName,
            string value,
            HarnessEditorCommands.Binding objectRef,
            bool hasObjectRef)
        {
            if (!int.TryParse(objectId, NumberStyles.Integer, CultureInfo.InvariantCulture, out var id) ||
                !(EditorUtility.InstanceIDToObject(id) is GameObject obj) || !InScope(request, obj, roots))
                throw new ArgumentException("Object is unavailable in this scope. Query the hierarchy again.");
            if ((obj.hideFlags & (HideFlags.NotEditable | HideFlags.DontSaveInEditor)) != 0)
                throw new InvalidOperationException("This object is not editable.");
            var component = ComponentAt(obj, componentIndex);
            if ((component.hideFlags & HideFlags.NotEditable) != 0)
                throw new InvalidOperationException("This component is not editable.");
            var location = HarnessSceneEdit.HierarchyPath(obj);
            var scope = DescribeScope(request, obj);
            using (var data = new SerializedObject(component))
            {
                var field = data.FindProperty(fieldName ?? "");
                if (!CanEdit(field))
                    throw new ArgumentException("Choose an editable scalar, enum, or object reference field from the Inspector query: " + (fieldName ?? ""));
                var before = Value(field);
                var type = field.propertyType;
                Object resolvedRef = null;
                if (type == SerializedPropertyType.ObjectReference)
                {
                    if (!hasObjectRef || objectRef == null)
                        throw new ArgumentException("Specify object_ref (object_id, hierarchy_path, scene_object, asset_path, or clear=true) for an ObjectReference field.");
                    if (!objectRef.clear)
                    {
                        var initialRef = HarnessEditorCommands.ResolveReference(obj.scene, objectRef);
                        resolvedRef = HarnessEditorCommands.AssignObjectReference(field, initialRef, objectRef);
                        if (resolvedRef == null)
                        {
                            var hint = initialRef is GameObject refGo
                                ? " Available components on \"" + refGo.name + "\": " +
                                  HarnessEditorCommands.DescribeGameObjectComponents(refGo) + "."
                                : "";
                            throw new ArgumentException("The referenced object type (" +
                                (initialRef != null ? initialRef.GetType().Name : "null") +
                                ") is incompatible with field " + field.propertyPath +
                                " (expects " + field.type + ")." + hint);
                        }
                    }
                    else
                    {
                        field.objectReferenceValue = null;
                    }
                }
                else
                {
                    WriteValue(field, value);
                }
                var after = Value(field);
                return new PreparedFieldChange
                {
                    Target = obj,
                    Location = location,
                    Scope = scope,
                    ComponentIndex = componentIndex,
                    Component = component,
                    FieldName = fieldName,
                    PropertyPath = field.propertyPath,
                    PropertyType = type,
                    Before = before,
                    After = after,
                    Value = value,
                    ObjectRef = objectRef,
                    HasObjectRef = hasObjectRef,
                    ResolvedRef = resolvedRef,
                };
            }
        }

        private static Response SetField(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            var roots = Roots(request, write: true);
            if (request.changes != null && request.changes.Length > 0)
            {
                if (request.changes.Length > 32)
                    throw new ArgumentException("Provide up to 32 field changes per batch.");
                var prepared = new List<PreparedFieldChange>(request.changes.Length);
                var seen = new HashSet<string>(StringComparer.Ordinal);
                var lines = new List<string>(request.changes.Length + 2);
                for (var i = 0; i < request.changes.Length; i++)
                {
                    var item = request.changes[i];
                    if (item == null)
                        throw new ArgumentException("Each change entry must be an object.");
                    var objId = !string.IsNullOrEmpty(item.object_id) ? item.object_id : request.object_id;
                    var compIdx = item.component_index >= 0 ? item.component_index : request.component_index;
                    var entry = PrepareOneFieldChange(
                        request, roots, objId, compIdx, item.field, item.value, item.object_ref, item.has_object_ref);
                    var key = entry.Component.GetInstanceID().ToString(CultureInfo.InvariantCulture) + ":" + entry.PropertyPath;
                    if (!seen.Add(key))
                        throw new ArgumentException("Duplicate field edit in batch: " + entry.Location + " " + entry.PropertyPath);
                    prepared.Add(entry);
                }
                lines.Add(prepared[0].Scope);
                lines.Add("批量修改字段（" + prepared.Count + " 项）：");
                for (var i = 0; i < prepared.Count; i++)
                {
                    var item = prepared[i];
                    lines.Add((i + 1) + ". " + item.Location + " · #" + item.ComponentIndex + " " +
                        item.Component.GetType().Name + " · " + item.PropertyPath + ": " +
                        FormatValue(item.Before) + " -> " + FormatValue(item.After));
                }
                var preview = string.Join("\n", lines);
                return store(preview, () =>
                {
                    var currentRoots = Roots(request, write: true);
                    var verifiedRefs = new Object[prepared.Count];
                    for (var i = 0; i < prepared.Count; i++)
                    {
                        var item = prepared[i];
                        ValidateCurrentObject(request, currentRoots, item.Target, item.Location, item.Scope);
                        if (ComponentAt(item.Target, item.ComponentIndex) != item.Component ||
                            (item.Component.hideFlags & HideFlags.NotEditable) != 0)
                            throw Stale();
                        using (var check = new SerializedObject(item.Component))
                        {
                            var prop = check.FindProperty(item.FieldName);
                            if (!CanEdit(prop) || prop.propertyType != item.PropertyType || Value(prop) != item.Before)
                                throw Stale();
                            if (item.PropertyType == SerializedPropertyType.ObjectReference && !item.ObjectRef.clear)
                            {
                                var applyRef = HarnessEditorCommands.ResolveReference(item.Target.scene, item.ObjectRef);
                                applyRef = HarnessEditorCommands.AssignObjectReference(prop, applyRef, item.ObjectRef);
                                if (applyRef != item.ResolvedRef)
                                    throw Stale();
                                verifiedRefs[i] = applyRef;
                            }
                        }
                    }
                    Edit(() =>
                    {
                        var touched = new HashSet<Component>();
                        for (var i = 0; i < prepared.Count; i++)
                        {
                            var item = prepared[i];
                            using (var current = new SerializedObject(item.Component))
                            {
                                var property = current.FindProperty(item.FieldName);
                                if (item.PropertyType == SerializedPropertyType.ObjectReference)
                                {
                                    var applyRef = item.ObjectRef.clear ? null : verifiedRefs[i];
                                    property.objectReferenceValue = applyRef;
                                    if (applyRef != null && property.objectReferenceValue != applyRef)
                                        throw Stale();
                                }
                                else
                                {
                                    WriteValue(property, item.Value);
                                }
                                current.ApplyModifiedProperties();
                            }
                            touched.Add(item.Component);
                        }
                        foreach (var comp in touched)
                            RecordOverride(comp);
                    });
                });
            }

            var single = PrepareOneFieldChange(
                request, roots, request.object_id, request.component_index, request.field,
                request.value, request.object_ref, request.has_object_ref);
            var singlePreview = single.Scope + "\n对象 " + single.Location + "\n组件 #" + single.ComponentIndex +
                " " + single.Component.GetType().FullName + "\n字段 " + single.PropertyPath +
                "\n当前 " + FormatValue(single.Before) + "\n改为 " + FormatValue(single.After);
            return store(singlePreview, () =>
            {
                ValidateCurrent(request, single.Target, single.Location, single.Scope);
                if (ComponentAt(single.Target, single.ComponentIndex) != single.Component ||
                    (single.Component.hideFlags & HideFlags.NotEditable) != 0)
                    throw Stale();
                using (var current = new SerializedObject(single.Component))
                {
                    var property = current.FindProperty(single.FieldName);
                    if (!CanEdit(property) || property.propertyType != single.PropertyType || Value(property) != single.Before)
                        throw Stale();
                    if (single.PropertyType == SerializedPropertyType.ObjectReference)
                    {
                        Object applyRef = null;
                        if (!single.ObjectRef.clear)
                        {
                            applyRef = HarnessEditorCommands.ResolveReference(single.Target.scene, single.ObjectRef);
                            applyRef = HarnessEditorCommands.AssignObjectReference(property, applyRef, single.ObjectRef);
                            if (applyRef != single.ResolvedRef)
                                throw Stale();
                        }
                        else
                        {
                            property.objectReferenceValue = null;
                        }
                    }
                    else
                    {
                        WriteValue(property, single.Value);
                    }
                    Edit(() =>
                    {
                        current.ApplyModifiedProperties();
                        RecordOverride(single.Component);
                    });
                }
            });
        }

        private static Vector3 ValidVector(HarnessEditorCommands.Position raw, string label)
        {
            if (raw == null)
                throw new ArgumentException("Specify x, y and z for " + label + ".");
            var value = raw.Vector;
            if (float.IsNaN(value.x) || float.IsNaN(value.y) || float.IsNaN(value.z) ||
                float.IsInfinity(value.x) || float.IsInfinity(value.y) || float.IsInfinity(value.z))
                throw new ArgumentException(label + " must be finite.");
            return value;
        }

        private static Vector3 Position(Request request) => ValidVector(request.position, "Position");

        private static Response TransformEdit(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            if (!request.has_position && !request.has_euler && !request.has_scale)
                throw new ArgumentException("Specify at least one of position, euler, or scale.");
            var obj = Target(request, true);
            var transform = obj.transform;
            if (transform is RectTransform)
                throw new InvalidOperationException("Use Unity's RectTransform controls for UI objects.");
            if (request.scope == PrefabScope && transform.parent == null)
                throw new InvalidOperationException("Only child transforms are editable in Prefab Mode.");
            var beforePos = transform.localPosition;
            var beforeEuler = transform.localEulerAngles;
            var beforeScale = transform.localScale;
            var afterPos = request.has_position ? ValidVector(request.position, "Position") : beforePos;
            var afterEuler = request.has_euler ? ValidVector(request.euler, "Rotation") : beforeEuler;
            var afterScale = request.has_scale ? ValidVector(request.scale, "Scale") : beforeScale;
            var location = HarnessSceneEdit.HierarchyPath(obj);
            var scope = DescribeScope(request, obj);
            var lines = new List<string> { scope, "对象 " + location };
            if (request.has_position)
                lines.Add("局部位置 " + FormatPosition(beforePos) + " → " + FormatPosition(afterPos));
            if (request.has_euler)
                lines.Add("局部旋转 " + FormatPosition(beforeEuler) + " → " + FormatPosition(afterEuler));
            if (request.has_scale)
                lines.Add("局部缩放 " + FormatPosition(beforeScale) + " → " + FormatPosition(afterScale));
            return store(string.Join("\n", lines), () =>
            {
                ValidateCurrent(request, obj, location, scope);
                if ((request.has_position && !transform.localPosition.Equals(beforePos)) ||
                    (request.has_euler && !transform.localEulerAngles.Equals(beforeEuler)) ||
                    (request.has_scale && !transform.localScale.Equals(beforeScale)))
                    throw Stale();
                Edit(() =>
                {
                    Undo.RecordObject(transform, UndoLabel);
                    if (request.has_position) transform.localPosition = afterPos;
                    if (request.has_euler) transform.localEulerAngles = afterEuler;
                    if (request.has_scale) transform.localScale = afterScale;
                    RecordOverride(transform);
                });
            });
        }

        private static Response SetActiveEdit(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            var obj = Target(request, true);
            var before = obj.activeSelf;
            var after = request.active;
            var location = HarnessSceneEdit.HierarchyPath(obj);
            var scope = DescribeScope(request, obj);
            return store(scope + "\n对象 " + location + "\n激活状态 " + (before ? "true" : "false") + " → " + (after ? "true" : "false"), () =>
            {
                ValidateCurrent(request, obj, location, scope);
                if (obj.activeSelf != before)
                    throw Stale();
                Edit(() =>
                {
                    Undo.RecordObject(obj, UndoLabel);
                    obj.SetActive(after);
                    RecordOverride(obj);
                });
            });
        }

        private static Response ReparentEdit(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            var obj = Target(request, true);
            var roots = Roots(request, true);
            if (request.scope == PrefabScope && obj.transform.parent == null)
                throw new InvalidOperationException("Cannot reparent the Prefab Mode root object.");
            if (request.scope == SceneScope && PrefabUtility.IsPartOfPrefabInstance(obj) &&
                !PrefabUtility.IsAnyPrefabInstanceRoot(obj) && !PrefabUtility.IsAddedGameObjectOverride(obj))
                throw new InvalidOperationException("Cannot reparent a nested object inside a Prefab instance. Open Prefab Mode instead.");
            GameObject newParent = null;
            if (!string.IsNullOrEmpty(request.parent_id))
            {
                if (!int.TryParse(request.parent_id, NumberStyles.Integer, CultureInfo.InvariantCulture, out var parentId) ||
                    !(EditorUtility.InstanceIDToObject(parentId) is GameObject candidate) || !InScope(request, candidate, roots))
                    throw new ArgumentException("Target parent is unavailable in this scope. Query the hierarchy again.");
                if (candidate == obj || candidate.transform.IsChildOf(obj.transform))
                    throw new ArgumentException("Cannot parent an object to itself or its own descendant.");
                newParent = candidate;
            }
            else if (request.scope == PrefabScope)
            {
                throw new ArgumentException("Specify a parent_id inside the Prefab.");
            }
            var oldParent = obj.transform.parent != null ? obj.transform.parent.gameObject : null;
            var location = HarnessSceneEdit.HierarchyPath(obj);
            var oldParentPath = oldParent != null ? HarnessSceneEdit.HierarchyPath(oldParent) : "(场景根层级)";
            var newParentPath = newParent != null ? HarnessSceneEdit.HierarchyPath(newParent) : "(场景根层级)";
            var scope = DescribeScope(request, obj);
            var stay = request.world_position_stays;
            var preview = scope + "\n对象 " + location + "\n父级 " + oldParentPath + " → " + newParentPath +
                "\n保持世界坐标 " + (stay ? "true" : "false");
            return store(preview, () =>
            {
                ValidateCurrent(request, obj, location, scope);
                var currentParent = obj.transform.parent != null ? obj.transform.parent.gameObject : null;
                if (currentParent != oldParent)
                    throw Stale();
                if (newParent != null && (!InScope(request, newParent, Roots(request, true)) ||
                    HarnessSceneEdit.HierarchyPath(newParent) != newParentPath))
                    throw Stale();
                Edit(() =>
                {
                    Undo.SetTransformParent(obj.transform, newParent != null ? newParent.transform : null, stay, UndoLabel);
                    RecordOverride(obj.transform);
                });
            });
        }

        private static Response InstantiatePrefabEdit(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            Roots(request, true);
            var assetPath = HarnessEditorCommands.AssetPath(request.asset_path);
            if (!assetPath.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Specify an Assets/*.prefab asset_path.");
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
            if (prefab == null || !PrefabUtility.IsPartOfPrefabAsset(prefab))
                throw new ArgumentException("Prefab asset not found: " + assetPath);
            var parent = string.IsNullOrEmpty(request.object_id) ? null : Target(request, true);
            if (request.scope == PrefabScope && parent == null)
                throw new ArgumentException("Specify a parent object_id in the Prefab.");
            if (!string.IsNullOrEmpty(request.name) && (request.name.Length > 120 ||
                request.name.IndexOfAny(new[] { '\n', '\r', '/' }) >= 0))
                throw new ArgumentException("Specify a valid object name of at most 120 characters.");
            var scene = parent != null ? parent.scene : SceneManager.GetSceneByPath(request.path);
            var hasPos = request.has_position;
            var hasEuler = request.has_euler;
            var pos = hasPos ? ValidVector(request.position, "Position") : Vector3.zero;
            var euler = hasEuler ? ValidVector(request.euler, "Rotation") : Vector3.zero;
            var location = parent != null ? HarnessSceneEdit.HierarchyPath(parent) : "(场景根层级)";
            var scope = DescribeScope(request, parent);
            var lines = new List<string> { scope, "父级 " + location, "实例化 Prefab " + assetPath };
            if (!string.IsNullOrEmpty(request.name)) lines.Add("命名 " + request.name);
            if (hasPos) lines.Add("局部位置 " + FormatPosition(pos));
            if (hasEuler) lines.Add("局部旋转 " + FormatPosition(euler));
            return store(string.Join("\n", lines), () =>
            {
                ValidateEditMode();
                if (string.IsNullOrEmpty(request.object_id))
                {
                    Roots(request, true);
                    if (!SceneManager.GetSceneByPath(request.path).Equals(scene))
                        throw Stale();
                }
                else
                    ValidateCurrent(request, parent, location, scope);
                var currentPrefab = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
                if (currentPrefab == null || currentPrefab != prefab)
                    throw Stale();
                Edit(() =>
                {
                    var created = parent != null
                        ? PrefabUtility.InstantiatePrefab(currentPrefab, parent.transform) as GameObject
                        : PrefabUtility.InstantiatePrefab(currentPrefab, scene) as GameObject;
                    if (created == null)
                        throw new InvalidOperationException("Failed to instantiate Prefab.");
                    Undo.RegisterCreatedObjectUndo(created, UndoLabel);
                    if (!string.IsNullOrEmpty(request.name))
                        created.name = request.name;
                    if (hasPos || hasEuler)
                    {
                        Undo.RecordObject(created.transform, UndoLabel);
                        if (hasPos) created.transform.localPosition = pos;
                        if (hasEuler) created.transform.localEulerAngles = euler;
                    }
                    RecordOverride(created.transform);
                });
            });
        }

        private static Response RemoveComponentEdit(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            var obj = Target(request, true);
            var component = ComponentAt(obj, request.component_index);
            if (component is Transform)
                throw new InvalidOperationException("Cannot remove Transform or RectTransform.");
            if ((component.hideFlags & HideFlags.NotEditable) != 0)
                throw new InvalidOperationException("This component is not editable.");
            if (request.scope == SceneScope && PrefabUtility.IsPartOfPrefabInstance(component) &&
                !PrefabUtility.IsAddedComponentOverride(component))
                throw new InvalidOperationException("Cannot remove a component inherited from a Prefab asset in the scene. Open Prefab Mode instead.");
            var location = HarnessSceneEdit.HierarchyPath(obj);
            var scope = DescribeScope(request, obj);
            var typeName = component.GetType().FullName;
            var preview = scope + "\n对象 " + location + "\n移除组件 #" + request.component_index + " " + typeName;
            return store(preview, () =>
            {
                ValidateCurrent(request, obj, location, scope);
                if (ComponentAt(obj, request.component_index) != component)
                    throw Stale();
                Edit(() =>
                {
                    Undo.DestroyObjectImmediate(component);
                });
            });
        }

        private static Response DeleteObjectEdit(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            var obj = Target(request, true);
            if (request.scope == PrefabScope && obj.transform.parent == null)
                throw new InvalidOperationException("Cannot delete the Prefab Mode root object.");
            if (request.scope == SceneScope && PrefabUtility.IsPartOfPrefabInstance(obj) &&
                !PrefabUtility.IsAnyPrefabInstanceRoot(obj) && !PrefabUtility.IsAddedGameObjectOverride(obj))
                throw new InvalidOperationException("Cannot delete a nested child of a Prefab instance in the scene. Open Prefab Mode instead.");
            var location = HarnessSceneEdit.HierarchyPath(obj);
            var scope = DescribeScope(request, obj);
            var descendants = obj.GetComponentsInChildren<Transform>(true).Length - 1;
            var preview = scope + "\n删除对象 " + location + (descendants > 0 ? "\n同时删除子物体 " + descendants + " 个" : "");
            return store(preview, () =>
            {
                ValidateCurrent(request, obj, location, scope);
                Edit(() =>
                {
                    Undo.DestroyObjectImmediate(obj);
                });
            });
        }

        private static Response Create(Request request, Func<string, Action, Response> store)
        {
            ValidateEditMode();
            Roots(request, true);
            if (string.IsNullOrWhiteSpace(request.name) || request.name.Length > 120 ||
                request.name.IndexOfAny(new[] { '\n', '\r', '/' }) >= 0)
                throw new ArgumentException("Specify a valid object name of at most 120 characters.");
            var parent = string.IsNullOrEmpty(request.object_id) ? null : Target(request, true);
            if (request.scope == PrefabScope && parent == null)
                throw new ArgumentException("Specify a parent in the Prefab.");
            var scene = parent != null ? parent.scene : SceneManager.GetSceneByPath(request.path);
            var position = Position(request);
            var location = parent != null ? HarnessSceneEdit.HierarchyPath(parent) : "(场景根层级)";
            var scope = DescribeScope(request, parent);
            return store(scope + "\n父级 " + location + "\n新建空物体 " + request.name +
                "\n局部位置 " + FormatPosition(position), () =>
            {
                ValidateEditMode();
                if (string.IsNullOrEmpty(request.object_id))
                {
                    Roots(request, true);
                    if (!SceneManager.GetSceneByPath(request.path).Equals(scene))
                        throw Stale();
                }
                else
                    ValidateCurrent(request, parent, location, scope);
                Edit(() =>
                {
                    var obj = new GameObject(request.name);
                    Undo.RegisterCreatedObjectUndo(obj, UndoLabel);
                    if (request.scope == PrefabScope)
                        StageUtility.PlaceGameObjectInCurrentStage(obj);
                    if (obj.scene != scene)
                    {
                        if (EditorSceneManager.IsPreviewScene(obj.scene) || EditorSceneManager.IsPreviewScene(scene))
                            throw new InvalidOperationException("Make the destination stage active before creating this object.");
                        SceneManager.MoveGameObjectToScene(obj, scene);
                    }
                    if (parent != null)
                        Undo.SetTransformParent(obj.transform, parent.transform, UndoLabel);
                    Undo.RecordObject(obj.transform, UndoLabel);
                    obj.transform.localPosition = position;
                    RecordOverride(obj.transform);
                });
            });
        }

        internal static void ValidateEditMode()
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling || EditorApplication.isUpdating)
                throw new InvalidOperationException("Wait until Unity is ready in Edit Mode.");
        }

        internal static string DescribeScope(Request request, GameObject obj)
        {
            if (request.scope == PrefabScope)
                return "范围 Prefab 资源（保存后影响引用该资源的实例）\n保存遵循 Unity 的 Auto Save 设置\n资源 " + request.path;
            var source = obj == null ? null : PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(obj);
            return string.IsNullOrEmpty(source)
                ? "范围 场景\n场景 " + request.path
                : "范围 场景中的 Prefab 实例（仅覆盖当前实例）\n场景 " + request.path + "\n来源 " + source;
        }

        internal static void ValidateCurrent(Request request, GameObject obj, string location, string scope)
        {
            ValidateEditMode();
            if (Target(request, true) != obj || HarnessSceneEdit.HierarchyPath(obj) != location ||
                DescribeScope(request, obj) != scope)
                throw Stale();
        }

        internal static void ValidateCurrentObject(Request request, GameObject[] roots, GameObject obj, string location, string scope)
        {
            ValidateEditMode();
            if (obj == null || !InScope(request, obj, roots) ||
                (obj.hideFlags & (HideFlags.NotEditable | HideFlags.DontSaveInEditor)) != 0 ||
                HarnessSceneEdit.HierarchyPath(obj) != location ||
                DescribeScope(request, obj) != scope)
                throw Stale();
        }

        internal static InvalidOperationException Stale()
        {
            return new InvalidOperationException("The target or its inspected value changed. Generate a fresh preview.");
        }

        internal static void Edit(Action action)
        {
            Undo.IncrementCurrentGroup();
            var group = Undo.GetCurrentGroup();
            Undo.SetCurrentGroupName(UndoLabel);
            try
            {
                action();
                Undo.FlushUndoRecordObjects();
                Undo.CollapseUndoOperations(group);
            }
            catch
            {
                Undo.FlushUndoRecordObjects();
                Undo.RevertAllDownToGroup(group);
                throw;
            }
            finally
            {
                Undo.IncrementCurrentGroup();
            }
        }

        internal static void RecordOverride(Object obj)
        {
            if (PrefabUtility.IsPartOfPrefabInstance(obj))
                PrefabUtility.RecordPrefabInstancePropertyModifications(obj);
        }

        internal static string Id(GameObject obj) => obj.GetInstanceID().ToString(CultureInfo.InvariantCulture);
        internal static string Clip(string value) => value?.Length > 350 ? value.Substring(0, 350) + "…" : value;
        private static string FormatValue(string value)
        {
            var escaped = value.Replace("\\", "\\\\").Replace("\r", "\\r").Replace("\n", "\\n").Replace("\t", "\\t");
            return value.Length <= 512 ? escaped : escaped.Substring(0, 512) + "…";
        }
        internal static string FormatPosition(Vector3 value) => FormattableString.Invariant($"({value.x:R}, {value.y:R}, {value.z:R})");

        [Serializable]
        private sealed class Page
        {
            public string scope, path, object_id, hierarchy_path, prefab_source, parent_id, parent_name;
            public string tag, layer_name;
            public int layer;
            public bool is_static;
            public Vector3 local_position, local_euler, local_scale, world_position, world_euler, lossy_scale;
            public bool has_rect_transform;
            public Vector2 anchored_position, size_delta, anchor_min, anchor_max, pivot, offset_min, offset_max;
            public bool active_self, active_in_hierarchy, has_bounds;
            public Vector3 bounds_center, bounds_size;
            public string[] scenes;
            public Node[] objects;
            public ComponentInfo[] components;
            public FieldInfo[] fields;
            public int total_count = -1;
            public int next_offset = -1;
        }

        [Serializable]
        private sealed class Node
        {
            public string id, parent_id, name, hierarchy_path, prefab_source;
            public bool active;
            public int child_count;
        }

        [Serializable]
        private sealed class ComponentInfo
        {
            public int index;
            public string type;
        }

        [Serializable]
        private sealed class FieldInfo
        {
            public string path, type, value;
            public bool editable;
        }
    }
}
