using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Request = GameDevHarness.UnityEditor.HarnessEditorCommands.Request;

namespace GameDevHarness.UnityEditor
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
            var view = string.IsNullOrEmpty(request.view) ? "scene" : request.view.Trim().ToLowerInvariant();
            if (view != "scene" && view != "game" && view != "editor" && view != "window" && view != "camera" && view != "multi_angle")
                throw new ArgumentException("view must be scene, game, editor, window, camera, or multi_angle.");

            var openWindowNames = ListOpenWindowNames();
            if (view == "window" && (string.IsNullOrWhiteSpace(request.window) ||
                string.Equals(request.window.Trim(), "list", StringComparison.OrdinalIgnoreCase)))
            {
                return JsonUtility.ToJson(new CaptureResult
                {
                    view = "window",
                    capture_mode = "list",
                    playing = EditorApplication.isPlaying,
                    open_windows = openWindowNames,
                    note = "Specify the window parameter using one of open_windows (e.g. Inspector, Hierarchy, Console, Project, Game, Scene).",
                });
            }

            var isUiHeavy = view == "editor" || view == "window";
            var maxWidth = request.width > 0 ? Mathf.Clamp(request.width, 320, 1920) : (isUiHeavy ? 1440 : 1280);
            var maxHeight = request.height > 0 ? Mathf.Clamp(request.height, 240, 1200) : (isUiHeavy ? 960 : 720);

            var capturesDir = Path.Combine(projectRoot, "Temp", "GameDevHarness_Captures");
            Directory.CreateDirectory(capturesDir);
            PruneOldCaptures(capturesDir);

            var filePrefix = view == "window" ? "win_" + SanitizeFileToken(request.window) : view;
            var fileName = filePrefix + "_" + DateTime.UtcNow.ToString("yyyyMMdd_HHmmss", CultureInfo.InvariantCulture) + "_" +
                Guid.NewGuid().ToString("N").Substring(0, 6) + ".jpg";
            var fullPath = Path.Combine(capturesDir, fileName);
            var relativePath = "Temp/GameDevHarness_Captures/" + fileName;

            if (view == "editor" || view == "window")
            {
                EditorWindow targetWin = null;
                var targetLabel = "Unity Editor";
                if (view == "window")
                {
                    targetWin = FindEditorWindow(request.window);
                    if (targetWin == null)
                        throw new InvalidOperationException(
                            "No open Unity window matches '" + request.window + "'. Open windows: " + string.Join(", ", openWindowNames));
                    targetLabel = WindowDisplayName(targetWin);
                    string covering;
                    if (!IsWindowTabVisible(targetWin, out covering))
                        throw new InvalidOperationException(
                            "Unity window '" + targetLabel + "' is currently hidden behind tab '" + covering +
                            "'. Switch to '" + targetLabel + "' in Unity (or capture view='editor') and retry.");
                }

                int outW, outH;
                string failReason;
                if (!TryCaptureEditorWindowToJpg(targetWin, maxWidth, maxHeight, fullPath, out outW, out outH, out failReason))
                    throw new InvalidOperationException(failReason);

                return JsonUtility.ToJson(new CaptureResult
                {
                    view = view,
                    window = targetLabel,
                    capture_mode = "window_capture",
                    path = relativePath,
                    width = outW,
                    height = outH,
                    playing = EditorApplication.isPlaying,
                    open_windows = openWindowNames,
                });
            }

            if (view == "multi_angle")
            {
                return CaptureMultiAngle(request, maxWidth, maxHeight, fullPath, relativePath);
            }

            // For scene / game: prefer capturing the actual EditorWindow so Overlay Canvas UI & Gizmos are visible;
            // fall back to offscreen camera.Render() if the window is closed, minimized, or returns a blank frame.
            Camera camera = FindViewCamera(view == "scene" ? "scene" : "game");
            string windowSkipReason = null;
            if (view == "scene" || view == "game")
            {
                var targetWin = FindEditorWindow(view == "scene" ? "Scene" : "Game");
                if (targetWin != null)
                {
                    string covering;
                    if (!IsWindowTabVisible(targetWin, out covering))
                    {
                        windowSkipReason = WindowDisplayName(targetWin) + " tab is hidden behind '" + covering + "'";
                    }
                    else
                    {
                        int outW, outH;
                        string failReason;
                        if (TryCaptureEditorWindowToJpg(targetWin, maxWidth, maxHeight, fullPath, out outW, out outH, out failReason))
                        {
                            return JsonUtility.ToJson(new CaptureResult
                            {
                                view = view,
                                window = WindowDisplayName(targetWin),
                                capture_mode = "window_capture",
                                path = relativePath,
                                width = outW,
                                height = outH,
                                camera = camera != null ? camera.name : "",
                                camera_position = camera != null ? camera.transform.position : Vector3.zero,
                                camera_euler = camera != null ? camera.transform.eulerAngles : Vector3.zero,
                                playing = EditorApplication.isPlaying,
                            });
                        }
                        windowSkipReason = failReason;
                    }
                }
            }

            if (camera == null)
            {
                throw new InvalidOperationException(view == "scene"
                    ? "No open Scene View camera is available in Unity."
                    : "No active Game Camera found in the loaded scenes.");
            }

            var camW = Mathf.Clamp(maxWidth, 320, 1280);
            var camH = Mathf.Clamp(maxHeight, 240, 720);
            CaptureCameraToJpg(camera, camW, camH, fullPath);

            var fallbackDetail = string.IsNullOrEmpty(windowSkipReason)
                ? "window was closed or minimized"
                : windowSkipReason;
            return JsonUtility.ToJson(new CaptureResult
            {
                view = view,
                capture_mode = view == "camera" ? "camera_render" : "camera_fallback",
                path = relativePath,
                width = camW,
                height = camH,
                camera = camera.name,
                camera_position = camera.transform.position,
                camera_euler = camera.transform.eulerAngles,
                playing = EditorApplication.isPlaying,
                note = view == "game"
                    ? "Captured via Camera.Render fallback (" + fallbackDetail + "); Screen Space Overlay Canvas UI is not included."
                    : (view == "scene" ? "Captured via Scene Camera fallback (" + fallbackDetail + "); editor Gizmos are not included." : ""),
            });
        }

        private static string CaptureMultiAngle(
            Request request, int totalWidth, int totalHeight, string fullPath, string relativePath)
        {
            GameObject target = null;
            if (!string.IsNullOrEmpty(request.object_id))
            {
                if (!string.IsNullOrEmpty(request.scope) && !string.IsNullOrEmpty(request.path))
                    target = HarnessEditorOperations.ResolveTarget(request, write: false);
                else if (int.TryParse(request.object_id, NumberStyles.Integer, CultureInfo.InvariantCulture, out var id))
                    target = EditorUtility.InstanceIDToObject(id) as GameObject;
            }
            if (target == null)
                target = Selection.activeGameObject;

            Bounds bounds;
            string targetLabel;
            if (target != null)
            {
                targetLabel = HarnessSceneEdit.HierarchyPath(target);
                bounds = ComputeObjectBounds(target);
            }
            else
            {
                targetLabel = SceneManager.GetActiveScene().name;
                bounds = ComputeSceneBounds(SceneManager.GetActiveScene());
            }

            var w = Math.Max(640, (totalWidth / 2) * 2);
            var h = Math.Max(480, (totalHeight / 2) * 2);
            var cellW = w / 2;
            var cellH = h / 2;

            var radius = Mathf.Max(0.4f, bounds.extents.magnitude);
            var fov = 38f;
            var dist = (radius / Mathf.Sin(fov * 0.5f * Mathf.Deg2Rad)) * 1.25f;
            var center = bounds.center;

            var dirs = new[]
            {
                new Vector3(0f, 0.12f, -1f).normalized,
                new Vector3(1f, 0.12f, 0f).normalized,
                new Vector3(0f, 0.12f, 1f).normalized,
                new Vector3(0.65f, 0.8f, -0.65f).normalized,
            };
            var offsets = new[]
            {
                new Vector2Int(0, cellH),
                new Vector2Int(cellW, cellH),
                new Vector2Int(0, 0),
                new Vector2Int(cellW, 0),
            };

            var camGo = new GameObject("__GameDevHarness_MultiAngleCam") { hideFlags = HideFlags.HideAndDontSave };
            var rt = new RenderTexture(cellW, cellH, 24, RenderTextureFormat.ARGB32);
            var cellTex = new Texture2D(cellW, cellH, TextureFormat.RGB24, false);
            var composite = new Texture2D(w, h, TextureFormat.RGB24, false);
            var prevActive = RenderTexture.active;
            try
            {
                var cam = camGo.AddComponent<Camera>();
                cam.enabled = false;
                cam.fieldOfView = fov;
                cam.nearClipPlane = Mathf.Max(0.02f, dist * 0.01f);
                cam.farClipPlane = Mathf.Max(200f, dist * 12f);
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = new Color(0.16f, 0.19f, 0.24f, 1f);
                cam.targetTexture = rt;

                for (var i = 0; i < 4; i++)
                {
                    cam.transform.position = center + dirs[i] * dist;
                    cam.transform.LookAt(center, Vector3.up);
                    cam.Render();
                    RenderTexture.active = rt;
                    cellTex.ReadPixels(new Rect(0, 0, cellW, cellH), 0, 0);
                    cellTex.Apply(false, false);
                    composite.SetPixels(offsets[i].x, offsets[i].y, cellW, cellH, cellTex.GetPixels());
                }

                var divider = new Color(0.75f, 0.8f, 0.88f, 1f);
                for (var y = 0; y < h; y++)
                {
                    composite.SetPixel(cellW - 1, y, divider);
                    composite.SetPixel(cellW, y, divider);
                }
                for (var x = 0; x < w; x++)
                {
                    composite.SetPixel(x, cellH - 1, divider);
                    composite.SetPixel(x, cellH, divider);
                }
                composite.Apply(false, false);
                File.WriteAllBytes(fullPath, composite.EncodeToJPG(86));
            }
            finally
            {
                RenderTexture.active = prevActive;
                UnityEngine.Object.DestroyImmediate(composite);
                UnityEngine.Object.DestroyImmediate(cellTex);
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
                UnityEngine.Object.DestroyImmediate(camGo);
            }

            return JsonUtility.ToJson(new CaptureResult
            {
                view = "multi_angle",
                capture_mode = "multi_angle_4up",
                path = relativePath,
                width = w,
                height = h,
                camera = "MultiAngleTempCamera",
                camera_position = center,
                playing = EditorApplication.isPlaying,
                note = "2x2 四视角视图（左上=正面，右上=右侧，左下=背面，右下=俯视等轴测），聚焦目标：" + targetLabel,
            });
        }

        private static Bounds ComputeObjectBounds(GameObject target)
        {
            var renderers = target.GetComponentsInChildren<Renderer>(false);
            if (renderers != null && renderers.Length > 0)
            {
                var b = renderers[0].bounds;
                for (var i = 1; i < renderers.Length; i++)
                    b.Encapsulate(renderers[i].bounds);
                return b;
            }
            var colliders = target.GetComponentsInChildren<Collider>(false);
            if (colliders != null && colliders.Length > 0)
            {
                var b = colliders[0].bounds;
                for (var i = 1; i < colliders.Length; i++)
                    b.Encapsulate(colliders[i].bounds);
                return b;
            }
            return new Bounds(target.transform.position, Vector3.one * 1.5f);
        }

        private static Bounds ComputeSceneBounds(Scene scene)
        {
            var hasAny = false;
            var combined = new Bounds(Vector3.zero, Vector3.one * 4f);
            if (scene.IsValid() && scene.isLoaded)
            {
                foreach (var root in scene.GetRootGameObjects())
                {
                    foreach (var r in root.GetComponentsInChildren<Renderer>(false))
                    {
                        if (!hasAny) { combined = r.bounds; hasAny = true; }
                        else combined.Encapsulate(r.bounds);
                    }
                }
            }
            return combined;
        }

        private static Camera FindViewCamera(string kind)
        {
            if (kind == "scene")
            {
                var sceneView = SceneView.lastActiveSceneView;
                if (sceneView == null && SceneView.sceneViews.Count > 0)
                    sceneView = SceneView.sceneViews[0] as SceneView;
                return sceneView != null ? sceneView.camera : null;
            }
            var cam = Camera.main;
            if (cam != null)
                return cam;
            foreach (var candidate in Camera.allCameras)
            {
                if (candidate != null && candidate.enabled && candidate.cameraType == CameraType.Game)
                    return candidate;
            }
            return null;
        }

        private static void CaptureCameraToJpg(Camera camera, int width, int height, string fullPath)
        {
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
                var bytes = tex.EncodeToJPG(84);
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
        }

        private static string WindowDisplayName(EditorWindow win)
        {
            var title = win.titleContent != null ? (win.titleContent.text ?? "").Trim() : "";
            return string.IsNullOrEmpty(title) ? win.GetType().Name : title;
        }

        private static string[] ListOpenWindowNames()
        {
            var result = new List<string>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var win in Resources.FindObjectsOfTypeAll<EditorWindow>())
            {
                if (win == null || win.position.width < 16f || win.position.height < 16f)
                    continue;
                var label = WindowDisplayName(win);
                if (seen.Add(label))
                    result.Add(label);
            }
            result.Sort(StringComparer.OrdinalIgnoreCase);
            return result.ToArray();
        }

        private static EditorWindow FindEditorWindow(string query)
        {
            if (string.IsNullOrWhiteSpace(query))
                return null;
            var needle = query.Trim();
            EditorWindow partial = null;
            foreach (var win in Resources.FindObjectsOfTypeAll<EditorWindow>())
            {
                if (win == null || win.position.width < 16f || win.position.height < 16f)
                    continue;
                var title = win.titleContent != null ? (win.titleContent.text ?? "").Trim() : "";
                var typeName = win.GetType().Name;
                if (string.Equals(title, needle, StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(typeName, needle, StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(typeName, needle + "Window", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(typeName, needle + "View", StringComparison.OrdinalIgnoreCase))
                {
                    if (EditorWindow.focusedWindow == win)
                        return win;
                    partial = win;
                    if (win.hasFocus)
                        return win;
                }
            }
            if (partial != null)
                return partial;
            foreach (var win in Resources.FindObjectsOfTypeAll<EditorWindow>())
            {
                if (win == null || win.position.width < 16f || win.position.height < 16f)
                    continue;
                var title = win.titleContent != null ? (win.titleContent.text ?? "").Trim() : "";
                var typeName = win.GetType().Name;
                if (title.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0 ||
                    typeName.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0)
                    return win;
            }
            return null;
        }

        private static bool IsWindowTabVisible(EditorWindow win, out string coveringTab)
        {
            coveringTab = "";
            if (win == null)
                return false;
            try
            {
                var parentField = typeof(EditorWindow).GetField("m_Parent", BindingFlags.Instance | BindingFlags.NonPublic);
                var hostView = parentField != null ? parentField.GetValue(win) : null;
                if (hostView == null)
                    return true;
                var actualProp = hostView.GetType().GetProperty("actualView", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (actualProp != null && actualProp.GetValue(hostView, null) is EditorWindow activeTab && activeTab != win)
                {
                    coveringTab = WindowDisplayName(activeTab);
                    return false;
                }
            }
            catch (Exception) { }
            return true;
        }

        private static bool TryGetContainerRect(EditorWindow win, out Rect containerRect)
        {
            containerRect = default(Rect);
            if (win == null)
                return false;
            try
            {
                var parentField = typeof(EditorWindow).GetField("m_Parent", BindingFlags.Instance | BindingFlags.NonPublic);
                var hostView = parentField != null ? parentField.GetValue(win) : null;
                if (hostView == null)
                    return false;
                var windowProp = hostView.GetType().GetProperty("window", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                var container = windowProp != null ? windowProp.GetValue(hostView, null) : null;
                if (container == null)
                    return false;
                var posProp = container.GetType().GetProperty("position", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (posProp == null)
                    return false;
                var posVal = posProp.GetValue(container, null);
                if (posVal is Rect rect && rect.width > 16f && rect.height > 16f)
                {
                    containerRect = rect;
                    return true;
                }
            }
            catch (Exception) { }
            return false;
        }

        private static string SanitizeFileToken(string value)
        {
            if (string.IsNullOrWhiteSpace(value))
                return "window";
            var chars = new List<char>(24);
            foreach (var ch in value.Trim())
            {
                if ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9') || ch == '_' || ch == '-')
                    chars.Add(char.ToLowerInvariant(ch));
                if (chars.Count >= 20)
                    break;
            }
            return chars.Count > 0 ? new string(chars.ToArray()) : "window";
        }

        private static bool IsMostlyBlack(Texture2D tex)
        {
            var w = tex.width;
            var h = tex.height;
            if (w <= 0 || h <= 0)
                return true;
            var stepX = Math.Max(1, w / 8);
            var stepY = Math.Max(1, h / 8);
            for (var y = stepY / 2; y < h; y += stepY)
            {
                for (var x = stepX / 2; x < w; x += stepX)
                {
                    var c = tex.GetPixel(x, y);
                    if (c.r > 0.01f || c.g > 0.01f || c.b > 0.01f)
                        return false;
                }
            }
            return true;
        }

        private static bool TryCaptureEditorWindowToJpg(
            EditorWindow targetWin,
            int maxWidth,
            int maxHeight,
            string fullPath,
            out int outW,
            out int outH,
            out string failReason)
        {
            outW = 0;
            outH = 0;
            failReason = "";
#if UNITY_EDITOR_WIN
            Rect containerRect;
            var hasContainer = TryGetContainerRect(targetWin, out containerRect);
            var ppp = EditorGUIUtility.pixelsPerPoint > 0f ? EditorGUIUtility.pixelsPerPoint : 1f;

            IntPtr hwnd;
            RECT winRect;
            if (!TryFindUnityHwnd(hasContainer, containerRect, ppp, out hwnd, out winRect, out failReason))
                return false;

            var physW = winRect.Right - winRect.Left;
            var physH = winRect.Bottom - winRect.Top;
            if (physW < 32 || physH < 32)
            {
                failReason = "Unity Editor window has an invalid capture size.";
                return false;
            }

            byte[] rawBgra;
            if (!TryPrintWindowBgra(hwnd, physW, physH, out rawBgra))
            {
                failReason = "Windows PrintWindow failed to capture the Unity Editor window.";
                return false;
            }

            var cropX = 0;
            var cropBottomY = 0;
            var cropW = physW;
            var cropH = physH;

            if (targetWin != null)
            {
                var wRect = targetWin.position;
                if (wRect.width >= 32f && wRect.height >= 32f)
                {
                    var scaleX = hasContainer && containerRect.width > 16f ? (physW / containerRect.width) : ppp;
                    var scaleY = hasContainer && containerRect.height > 16f ? (physH / containerRect.height) : ppp;
                    var originX = hasContainer ? containerRect.x : (winRect.Left / ppp);
                    var originY = hasContainer ? containerRect.y : (winRect.Top / ppp);

                    cropX = Mathf.Clamp(Mathf.RoundToInt((wRect.x - originX) * scaleX), 0, physW - 1);
                    var cropTop = Mathf.Clamp(Mathf.RoundToInt((wRect.y - originY) * scaleY), 0, physH - 1);
                    cropW = Mathf.Clamp(Mathf.RoundToInt(wRect.width * scaleX), 1, physW - cropX);
                    cropH = Mathf.Clamp(Mathf.RoundToInt(wRect.height * scaleY), 1, physH - cropTop);
                    cropBottomY = Mathf.Clamp(physH - cropTop - cropH, 0, physH - cropH);
                }
            }

            var fitScale = Math.Min(1.0, Math.Min((double)maxWidth / cropW, (double)maxHeight / cropH));
            outW = Math.Max(64, (int)Math.Round(cropW * fitScale));
            outH = Math.Max(64, (int)Math.Round(cropH * fitScale));

            var prevActive = RenderTexture.active;
            Texture2D fullTex = null;
            Texture2D croppedTex = null;
            RenderTexture rt = null;
            Texture2D outTex = null;
            try
            {
                fullTex = new Texture2D(physW, physH, TextureFormat.BGRA32, false);
                fullTex.LoadRawTextureData(rawBgra);
                fullTex.Apply(false, false);

                Texture2D sourceTex = fullTex;
                if (cropX != 0 || cropBottomY != 0 || cropW != physW || cropH != physH)
                {
                    croppedTex = new Texture2D(cropW, cropH, TextureFormat.RGBA32, false);
                    croppedTex.SetPixels(fullTex.GetPixels(cropX, cropBottomY, cropW, cropH));
                    croppedTex.Apply(false, false);
                    sourceTex = croppedTex;
                }

                rt = RenderTexture.GetTemporary(outW, outH, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
                Graphics.Blit(sourceTex, rt);
                RenderTexture.active = rt;
                outTex = new Texture2D(outW, outH, TextureFormat.RGB24, false);
                outTex.ReadPixels(new Rect(0, 0, outW, outH), 0, 0);
                outTex.Apply(false, false);

                if (IsMostlyBlack(outTex))
                {
                    failReason = "Captured window image was blank (Unity window may be minimized or occluded by hardware overlay).";
                    return false;
                }

                File.WriteAllBytes(fullPath, outTex.EncodeToJPG(84));
                return true;
            }
            finally
            {
                RenderTexture.active = prevActive;
                if (rt != null)
                    RenderTexture.ReleaseTemporary(rt);
                if (outTex != null)
                    UnityEngine.Object.DestroyImmediate(outTex);
                if (croppedTex != null)
                    UnityEngine.Object.DestroyImmediate(croppedTex);
                if (fullTex != null)
                    UnityEngine.Object.DestroyImmediate(fullTex);
            }
#else
            failReason = "Editor window capture is currently supported on Windows only.";
            return false;
#endif
        }

#if UNITY_EDITOR_WIN
        private const uint PW_RENDERFULLCONTENT = 0x00000002u;
        private const uint DIB_RGB_COLORS = 0u;
        private const uint BI_RGB = 0u;

        private delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);

        [StructLayout(LayoutKind.Sequential)]
        private struct RECT
        {
            public int Left, Top, Right, Bottom;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct BITMAPINFOHEADER
        {
            public uint biSize;
            public int biWidth;
            public int biHeight;
            public ushort biPlanes;
            public ushort biBitCount;
            public uint biCompression;
            public uint biSizeImage;
            public int biXPelsPerMeter;
            public int biYPelsPerMeter;
            public uint biClrUsed;
            public uint biClrImportant;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct BITMAPINFO
        {
            public BITMAPINFOHEADER bmiHeader;
            public uint bmiColors;
        }

        [DllImport("kernel32.dll")]
        private static extern uint GetCurrentProcessId();

        [DllImport("user32.dll")]
        private static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool IsIconic(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

        [DllImport("user32.dll")]
        private static extern IntPtr GetDC(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);

        [DllImport("user32.dll")]
        private static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);

        [DllImport("gdi32.dll")]
        private static extern IntPtr CreateCompatibleDC(IntPtr hdc);

        [DllImport("gdi32.dll")]
        private static extern bool DeleteDC(IntPtr hdc);

        [DllImport("gdi32.dll")]
        private static extern IntPtr SelectObject(IntPtr hdc, IntPtr hgdiobj);

        [DllImport("gdi32.dll")]
        private static extern bool DeleteObject(IntPtr hObject);

        [DllImport("gdi32.dll")]
        private static extern IntPtr CreateDIBSection(
            IntPtr hdc,
            ref BITMAPINFO pbmi,
            uint iUsage,
            out IntPtr ppvBits,
            IntPtr hSection,
            uint dwOffset);

        private static bool TryFindUnityHwnd(
            bool hasContainer,
            Rect containerRect,
            float ppp,
            out IntPtr bestHwnd,
            out RECT bestRect,
            out string failReason)
        {
            bestHwnd = IntPtr.Zero;
            bestRect = default(RECT);
            failReason = "";

            var pid = GetCurrentProcessId();
            var candidates = new List<KeyValuePair<IntPtr, RECT>>();
            var foundMinimized = false;

            EnumWindows((hwnd, _) =>
            {
                uint winPid;
                GetWindowThreadProcessId(hwnd, out winPid);
                if (winPid != pid || !IsWindowVisible(hwnd))
                    return true;
                if (IsIconic(hwnd))
                {
                    foundMinimized = true;
                    return true;
                }
                RECT rect;
                if (!GetWindowRect(hwnd, out rect))
                    return true;
                var w = rect.Right - rect.Left;
                var h = rect.Bottom - rect.Top;
                if (w >= 160 && h >= 120)
                    candidates.Add(new KeyValuePair<IntPtr, RECT>(hwnd, rect));
                return true;
            }, IntPtr.Zero);

            if (candidates.Count == 0)
            {
                failReason = foundMinimized
                    ? "Unity 编辑器窗口当前处于最小化状态，无法截取编辑器画面，请先取消最小化后再试。"
                    : "未找到可见的 Unity 编辑器窗口。";
                return false;
            }

            if (hasContainer)
            {
                var expectedLeft = containerRect.x * ppp;
                var expectedTop = containerRect.y * ppp;
                var expectedW = containerRect.width * ppp;
                var expectedH = containerRect.height * ppp;
                var bestScore = double.MaxValue;
                foreach (var item in candidates)
                {
                    var r = item.Value;
                    var score = Math.Abs(r.Left - expectedLeft) + Math.Abs(r.Top - expectedTop) +
                        Math.Abs((r.Right - r.Left) - expectedW) + Math.Abs((r.Bottom - r.Top) - expectedH);
                    if (score < bestScore)
                    {
                        bestScore = score;
                        bestHwnd = item.Key;
                        bestRect = r;
                    }
                }
                if (bestHwnd != IntPtr.Zero)
                    return true;
            }

            long maxArea = -1;
            foreach (var item in candidates)
            {
                var r = item.Value;
                long area = (long)(r.Right - r.Left) * (r.Bottom - r.Top);
                if (area > maxArea)
                {
                    maxArea = area;
                    bestHwnd = item.Key;
                    bestRect = r;
                }
            }
            return bestHwnd != IntPtr.Zero;
        }

        private static bool TryPrintWindowBgra(IntPtr hwnd, int width, int height, out byte[] bgra)
        {
            bgra = null;
            var screenDc = GetDC(IntPtr.Zero);
            if (screenDc == IntPtr.Zero)
                return false;
            var memDc = IntPtr.Zero;
            var dib = IntPtr.Zero;
            var oldObj = IntPtr.Zero;
            try
            {
                memDc = CreateCompatibleDC(screenDc);
                if (memDc == IntPtr.Zero)
                    return false;
                var bmi = new BITMAPINFO
                {
                    bmiHeader = new BITMAPINFOHEADER
                    {
                        biSize = (uint)Marshal.SizeOf(typeof(BITMAPINFOHEADER)),
                        biWidth = width,
                        biHeight = height, // positive = bottom-up, matches Unity Texture2D directly
                        biPlanes = 1,
                        biBitCount = 32,
                        biCompression = BI_RGB,
                    },
                };
                IntPtr bitsPtr;
                dib = CreateDIBSection(memDc, ref bmi, DIB_RGB_COLORS, out bitsPtr, IntPtr.Zero, 0u);
                if (dib == IntPtr.Zero || bitsPtr == IntPtr.Zero)
                    return false;
                oldObj = SelectObject(memDc, dib);
                var ok = PrintWindow(hwnd, memDc, PW_RENDERFULLCONTENT);
                if (!ok)
                    ok = PrintWindow(hwnd, memDc, 0u);
                if (!ok)
                    return false;
                bgra = new byte[width * height * 4];
                Marshal.Copy(bitsPtr, bgra, 0, bgra.Length);
                return true;
            }
            finally
            {
                if (oldObj != IntPtr.Zero && memDc != IntPtr.Zero)
                    SelectObject(memDc, oldObj);
                if (dib != IntPtr.Zero)
                    DeleteObject(dib);
                if (memDc != IntPtr.Zero)
                    DeleteDC(memDc);
                ReleaseDC(IntPtr.Zero, screenDc);
            }
        }
#endif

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
            public string view, window, capture_mode, path, camera, note;
            public int width, height;
            public Vector3 camera_position, camera_euler;
            public bool playing;
            public string[] open_windows;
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
