using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Request = HarnessWK.UnityEditor.HarnessEditorCommands.Request;

namespace HarnessWK.UnityEditor
{
    internal static class HarnessEditorAudit
    {
        private const int DefaultMaxIssues = 50;
        private const int HardMaxIssues = 100;
        private const int MaxStoredCaptures = 10;

        internal static string AuditMissing(Request request)
        {
            var scope = string.IsNullOrEmpty(request.scope) ? "scene" : request.scope;
            if (scope != "scene" && scope != "prefabs" && scope != "all")
                throw new ArgumentException("scope must be scene, prefabs, or all.");
            var folder = string.IsNullOrWhiteSpace(request.folder) ? "Assets" : NormalizeFolder(request.folder);
            var limit = request.max_results > 0 ? Math.Min(request.max_results, HardMaxIssues) : DefaultMaxIssues;

            var report = new AuditReport();
            var issues = new List<AuditIssue>();

            if (scope == "scene" || scope == "all")
            {
                if (!string.IsNullOrEmpty(request.path))
                {
                    var scene = SceneManager.GetSceneByPath(request.path);
                    if (!scene.IsValid() || !scene.isLoaded || EditorSceneManager.IsPreviewScene(scene))
                        throw new ArgumentException("Specify the path of a loaded, saved scene in Assets.");
                    ScanScene(scene, report, issues, limit);
                }
                else
                {
                    for (var i = 0; i < SceneManager.sceneCount; i++)
                    {
                        var scene = SceneManager.GetSceneAt(i);
                        if (!scene.isLoaded || string.IsNullOrEmpty(scene.path) || EditorSceneManager.IsPreviewScene(scene))
                            continue;
                        ScanScene(scene, report, issues, limit);
                    }
                }
            }

            if (scope == "prefabs" || scope == "all")
            {
                var guids = AssetDatabase.FindAssets("t:Prefab", new[] { folder });
                foreach (var guid in guids)
                {
                    var assetPath = AssetDatabase.GUIDToAssetPath(guid);
                    if (string.IsNullOrEmpty(assetPath) || assetPath.StartsWith("Assets/HarnessWK/", StringComparison.OrdinalIgnoreCase))
                        continue;
                    var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
                    if (prefab == null)
                        continue;
                    report.scanned_prefabs++;
                    ScanTree("prefab_asset", assetPath, new[] { prefab }, report, issues, limit);
                }
            }

            report.issues = issues.ToArray();
            return JsonUtility.ToJson(report);
        }

        private static void ScanScene(Scene scene, AuditReport report, List<AuditIssue> issues, int limit)
        {
            report.scanned_scenes++;
            ScanTree("scene", scene.path, scene.GetRootGameObjects(), report, issues, limit);
        }

        private static void ScanTree(
            string scope, string assetPath, GameObject[] roots,
            AuditReport report, List<AuditIssue> issues, int limit)
        {
            foreach (var root in roots)
            {
                if (root == null)
                    continue;
                foreach (var transform in root.GetComponentsInChildren<Transform>(true))
                {
                    var obj = transform.gameObject;
                    report.scanned_objects++;
                    var components = obj.GetComponents<Component>();
                    var hierarchyPath = HarnessSceneEdit.HierarchyPath(obj);
                    var objectId = obj.GetInstanceID().ToString(CultureInfo.InvariantCulture);

                    for (var i = 0; i < components.Length; i++)
                    {
                        var component = components[i];
                        if (component == null)
                        {
                            report.missing_script_count++;
                            AddIssue(issues, limit, report, new AuditIssue
                            {
                                kind = "missing_script",
                                scope = scope,
                                asset_path = assetPath,
                                hierarchy_path = Clip(hierarchyPath, 300),
                                object_id = objectId,
                                component = "#" + i,
                                field = "",
                                detail = "Missing MonoBehaviour script at component index " + i,
                            });
                            continue;
                        }

                        if (component is Transform)
                            continue;

                        using (var serialized = new SerializedObject(component))
                        {
                            var iterator = serialized.GetIterator();
                            var enterChildren = true;
                            while (iterator.NextVisible(enterChildren))
                            {
                                enterChildren = true;
                                if (iterator.propertyType == SerializedPropertyType.ObjectReference)
                                {
                                    if (iterator.objectReferenceValue == null && iterator.objectReferenceInstanceIDValue != 0)
                                    {
                                        report.missing_reference_count++;
                                        AddIssue(issues, limit, report, new AuditIssue
                                        {
                                            kind = "missing_reference",
                                            scope = scope,
                                            asset_path = assetPath,
                                            hierarchy_path = Clip(hierarchyPath, 300),
                                            object_id = objectId,
                                            component = Clip(component.GetType().Name, 120),
                                            field = Clip(iterator.propertyPath, 160),
                                            detail = "Broken object reference (missing target)",
                                        });
                                    }
                                    enterChildren = false;
                                }
                                else if (iterator.propertyType == SerializedPropertyType.String)
                                {
                                    enterChildren = false;
                                }
                            }
                        }
                    }
                }
            }
        }

        private static void AddIssue(List<AuditIssue> issues, int limit, AuditReport report, AuditIssue issue)
        {
            if (issues.Count < limit)
                issues.Add(issue);
            else
                report.truncated = true;
        }

        internal static string CaptureView(string projectRoot, Request request)
        {
            var view = string.IsNullOrEmpty(request.view) ? "scene" : request.view;
            if (view != "scene" && view != "game")
                throw new ArgumentException("view must be scene or game.");

            var width = request.width > 0 ? Mathf.Clamp(request.width, 320, 1280) : 960;
            var height = request.height > 0 ? Mathf.Clamp(request.height, 240, 720) : 540;

            Camera camera = null;
            if (view == "scene")
            {
                var sceneView = SceneView.lastActiveSceneView;
                if (sceneView == null && SceneView.sceneViews.Count > 0)
                    sceneView = SceneView.sceneViews[0] as SceneView;
                if (sceneView == null || sceneView.camera == null)
                    throw new InvalidOperationException("No open Scene View camera is available in Unity.");
                camera = sceneView.camera;
            }
            else
            {
                camera = Camera.main;
                if (camera == null)
                {
                    foreach (var candidate in Camera.allCameras)
                    {
                        if (candidate != null && candidate.enabled && candidate.cameraType == CameraType.Game)
                        {
                            camera = candidate;
                            break;
                        }
                    }
                }
                if (camera == null)
                    throw new InvalidOperationException("No active Game Camera found in the loaded scenes.");
            }

            var capturesDir = Path.Combine(projectRoot, "Temp", "HarnessWK_Captures");
            Directory.CreateDirectory(capturesDir);
            PruneOldCaptures(capturesDir);

            var fileName = view + "_" + DateTime.UtcNow.ToString("yyyyMMdd_HHmmss", CultureInfo.InvariantCulture) + "_" +
                Guid.NewGuid().ToString("N").Substring(0, 6) + ".jpg";
            var fullPath = Path.Combine(capturesDir, fileName);
            var relativePath = "Temp/HarnessWK_Captures/" + fileName;

            var prevTarget = camera.targetTexture;
            var prevActive = RenderTexture.active;
            RenderTexture rt = null;
            Texture2D tex = null;
            try
            {
                rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32);
                tex = new Texture2D(width, height, TextureFormat.RGB24, false);
                camera.targetTexture = rt;
                camera.Render();
                RenderTexture.active = rt;
                tex.ReadPixels(new Rect(0, 0, width, height), 0, 0);
                tex.Apply();
                var bytes = tex.EncodeToJPG(82);
                File.WriteAllBytes(fullPath, bytes);
            }
            finally
            {
                camera.targetTexture = prevTarget;
                RenderTexture.active = prevActive;
                if (rt != null)
                {
                    rt.Release();
                    UnityEngine.Object.DestroyImmediate(rt);
                }
                if (tex != null)
                    UnityEngine.Object.DestroyImmediate(tex);
            }

            return JsonUtility.ToJson(new CaptureResult
            {
                view = view,
                path = relativePath,
                width = width,
                height = height,
                camera = camera.name,
                camera_position = camera.transform.position,
                camera_euler = camera.transform.eulerAngles,
                playing = EditorApplication.isPlaying,
            });
        }

        internal static string PlayMode(Request request)
        {
            var action = string.IsNullOrEmpty(request.action) ? "status" : request.action;
            if (action != "status" && action != "enter" && action != "exit")
                throw new ArgumentException("action must be status, enter, or exit.");

            var consoleJson = HarnessEditorConsole.LiveStatus(SceneManager.GetActiveScene().name);
            var snapshot = JsonUtility.FromJson<ConsoleCursor>(consoleJson);

            if (action == "enter")
            {
                if (EditorApplication.isCompiling || EditorApplication.isUpdating)
                    throw new InvalidOperationException("Wait until Unity finishes compiling before entering Play Mode.");
                if (snapshot.compilation_errors > 0)
                    throw new InvalidOperationException("Fix compilation errors before entering Play Mode.");
                if (!EditorApplication.isPlaying)
                    EditorApplication.isPlaying = true;
                return JsonUtility.ToJson(new PlayModeResult
                {
                    action = "enter",
                    playing = true,
                    compiling = EditorApplication.isCompiling,
                    cursor_before = snapshot.latest_cursor,
                    scene = SceneManager.GetActiveScene().name,
                    note = "Unity is entering Play Mode. Wait briefly then call unity_console(offset=cursor_before) to inspect runtime logs/errors, and exit Play Mode when done.",
                });
            }

            if (action == "exit")
            {
                if (EditorApplication.isPlaying)
                    EditorApplication.isPlaying = false;
                return JsonUtility.ToJson(new PlayModeResult
                {
                    action = "exit",
                    playing = false,
                    compiling = EditorApplication.isCompiling,
                    cursor_before = snapshot.latest_cursor,
                    scene = SceneManager.GetActiveScene().name,
                    note = "Unity is exiting Play Mode back to Edit Mode.",
                });
            }

            return JsonUtility.ToJson(new PlayModeResult
            {
                action = "status",
                playing = EditorApplication.isPlaying,
                compiling = EditorApplication.isCompiling,
                cursor_before = snapshot.latest_cursor,
                scene = SceneManager.GetActiveScene().name,
                note = EditorApplication.isPlaying ? "Unity is currently in Play Mode." : "Unity is currently in Edit Mode.",
            });
        }

        private static string NormalizeFolder(string value)
        {
            var path = value.Replace('\\', '/').TrimEnd('/');
            if (path == "Assets")
                return "Assets";
            return HarnessEditorCommands.AssetPath(path);
        }

        private static void PruneOldCaptures(string folder)
        {
            try
            {
                var files = new DirectoryInfo(folder).GetFiles("*.jpg");
                if (files.Length < MaxStoredCaptures)
                    return;
                Array.Sort(files, (a, b) => a.CreationTimeUtc.CompareTo(b.CreationTimeUtc));
                var removeCount = files.Length - MaxStoredCaptures + 1;
                for (var i = 0; i < removeCount; i++)
                {
                    try { files[i].Delete(); } catch (IOException) { }
                }
            }
            catch (IOException) { }
        }

        private static string Clip(string value, int limit) =>
            value != null && value.Length > limit ? value.Substring(0, limit) + "…" : (value ?? "");

        [Serializable]
        private sealed class ConsoleCursor
        {
            public int latest_cursor;
            public int compilation_errors;
        }

        [Serializable]
        private sealed class AuditReport
        {
            public int scanned_scenes;
            public int scanned_prefabs;
            public int scanned_objects;
            public int missing_script_count;
            public int missing_reference_count;
            public bool truncated;
            public AuditIssue[] issues;
        }

        [Serializable]
        private sealed class AuditIssue
        {
            public string kind, scope, asset_path, hierarchy_path, object_id, component, field, detail;
        }

        [Serializable]
        private sealed class CaptureResult
        {
            public string view, path, camera;
            public int width, height;
            public Vector3 camera_position, camera_euler;
            public bool playing;
        }

        [Serializable]
        private sealed class PlayModeResult
        {
            public string action, scene, note;
            public bool playing, compiling;
            public int cursor_before;
        }
    }
}
