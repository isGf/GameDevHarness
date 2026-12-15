using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace HarnessWK.UnityEditor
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

        private static Response Inspect(string root)
        {
            if (Selection.gameObjects.Length != 1)
                throw new InvalidOperationException("Select one GameObject in Unity.");
            var target = Selection.activeGameObject;
            if (target == null)
                throw new InvalidOperationException("Select one GameObject in Unity.");
            if (Selections.Count >= MaxPending)
                Selections.Clear();
            var selection = Guid.NewGuid().ToString("N");
            Selections.Add(selection, target);
            return new Response
            {
                project = root, scene = target.scene.path, target = HarnessSceneEdit.HierarchyPath(target),
                selection = selection,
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
            var script = AssetDatabase.LoadAssetAtPath<MonoScript>(AssetPath(request.script));
            var bindings = request.bindings ?? Array.Empty<Binding>();
            if (bindings.Length > 16)
                throw new ArgumentException("Provide up to 16 field bindings.");
            var fields = new string[bindings.Length];
            var references = new Object[bindings.Length];
            for (var i = 0; i < bindings.Length; i++)
            {
                var binding = bindings[i];
                if (string.IsNullOrWhiteSpace(binding?.field))
                    throw new ArgumentException("A serialized field name is required for each binding.");
                fields[i] = binding.field;
                references[i] = ResolveReference(target.scene, binding);
            }
            var edit = new HarnessSceneEdit(root, target, script, fields, references);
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

        internal static Object ResolveReference(Scene scene, Binding binding)
        {
            if (!string.IsNullOrWhiteSpace(binding.asset_path))
            {
                if (!string.IsNullOrWhiteSpace(binding.scene_object) || !string.IsNullOrWhiteSpace(binding.component))
                    throw new ArgumentException("An asset binding accepts only an asset path.");
                var asset = AssetDatabase.LoadMainAssetAtPath(AssetPath(binding.asset_path));
                if (asset == null)
                    throw new ArgumentException("Asset not found: " + binding.asset_path);
                return asset;
            }
            if (string.IsNullOrWhiteSpace(binding.scene_object))
                throw new ArgumentException("Specify a unique scene object or an asset path.");
            GameObject match = null;
            foreach (var root in scene.GetRootGameObjects())
            {
                foreach (var item in root.GetComponentsInChildren<Transform>(true))
                {
                    if (item.name != binding.scene_object)
                        continue;
                    if (match != null)
                        throw new ArgumentException("More than one scene object is named " + binding.scene_object);
                    match = item.gameObject;
                }
            }
            if (match == null)
                throw new ArgumentException("Scene object not found: " + binding.scene_object);
            if (string.IsNullOrWhiteSpace(binding.component))
                return match;
            Component result = null;
            foreach (var component in match.GetComponents<Component>())
            {
                if (component == null)
                    continue;
                var type = component.GetType();
                if (type.Name != binding.component && type.FullName != binding.component)
                    continue;
                if (result != null)
                    throw new ArgumentException("More than one matching component on " + binding.scene_object);
                result = component;
            }
            if (result == null)
                throw new ArgumentException("Component not found on " + binding.scene_object);
            return result;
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
            public Binding[] bindings = null;
            public string preview_id = null;
            public string scope = null;
            public string path = null;
            public string object_id = null;
            public string parent_id = null;
            public string name_contains = null;
            public bool direct_children = false;
            public string name = null;
            public int component_index = -1;
            public string field = null;
            public string value = null;
            public Binding object_ref = null;
            public bool has_object_ref = false;
            public Position position = null;
            public bool has_position = false;
            public Position euler = null;
            public bool has_euler = false;
            public Position scale = null;
            public bool has_scale = false;
            public bool active = false;
            public bool world_position_stays = true;
            public string asset_path = null;
            public string folder = null;
            public int max_results = 0;
            public string view = null;
            public string window = null;
            public int width = 0;
            public int height = 0;
            public string action = null;
            public int offset = -1;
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
        internal sealed class Binding
        {
            public string field = null;
            public string scene_object = null;
            public string component = null;
            public string asset_path = null;
            public bool clear = false;
        }

        [Serializable]
        internal sealed class Response
        {
            public string error;
            public string project;
            public string scene;
            public string target;
            public string selection;
            public string preview_id;
            public string preview;
            public bool applied;
        }
    }
}
