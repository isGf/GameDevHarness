using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace HarnessWK.UnityEditor
{
    internal sealed class HarnessSceneEdit
    {
        private readonly GameObject target;
        private readonly int sceneHandle;
        private readonly string targetPath;
        private readonly string scenePath;
        private readonly Type componentType;
        private readonly MonoScript script;
        private readonly string scriptPath;
        private readonly string[] fields;
        private readonly UnityEngine.Object[] references;
        private readonly string[] referenceLabels;
        private readonly Component[] originalComponents;

        internal string Preview { get; }

        internal HarnessSceneEdit(string projectRoot, GameObject target, MonoScript script,
            string[] fields, UnityEngine.Object[] references)
        {
            var actualRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
            if (!string.Equals(Path.GetFullPath(projectRoot).TrimEnd(Path.DirectorySeparatorChar),
                    actualRoot, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("The editor is open on a different Unity project.");

            ValidateTarget(target);
            componentType = script != null ? script.GetClass() : null;
            if (componentType == null || componentType.IsAbstract || componentType.ContainsGenericParameters ||
                !typeof(MonoBehaviour).IsAssignableFrom(componentType))
                throw new ArgumentException("Select a compiled MonoBehaviour script.");

            if (fields.Length != references.Length || fields.Length > 16 ||
                new HashSet<string>(fields, StringComparer.Ordinal).Count != fields.Length)
                throw new ArgumentException("Provide up to 16 distinct field bindings.");

            this.target = target;
            sceneHandle = target.scene.handle;
            scenePath = target.scene.path;
            targetPath = HierarchyPath(target);
            originalComponents = target.GetComponents<Component>();
            this.script = script;
            scriptPath = AssetDatabase.GetAssetPath(script);
            this.fields = (string[])fields.Clone();
            this.references = (UnityEngine.Object[])references.Clone();
            referenceLabels = new string[references.Length];

            var lines = new List<string>
            {
                "Project: " + actualRoot, "Scene: " + scenePath, "Target: " + targetPath,
                "Add " + componentType.FullName + " (" + scriptPath + ")",
            };
            if (PrefabUtility.IsPartOfPrefabInstance(target))
            {
                var prefabSource = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(target);
                lines.Add("Scope: Scene Prefab Instance (override on this instance only)");
                if (!string.IsNullOrEmpty(prefabSource))
                    lines.Add("Prefab Source: " + prefabSource);
            }
            for (var i = 0; i < fields.Length; i++)
            {
                ValidateReference(references[i]);
                var field = FindBindingField(componentType, fields[i]);
                if (field == null || field.IsStatic || field.IsInitOnly || field.IsNotSerialized ||
                    (!field.IsPublic && !field.IsDefined(typeof(SerializeField), false)) ||
                    !field.FieldType.IsInstanceOfType(references[i]))
                    throw new ArgumentException("Invalid serialized reference field: " + fields[i]);
                referenceLabels[i] = ReferenceLabel(references[i]);
                lines.Add(fields[i] + " → " + referenceLabels[i]);
            }
            Preview = string.Join("\n", lines);
        }

        internal Component Apply()
        {
            ValidateTarget(target);
            var components = target.GetComponents<Component>();
            if (target.scene.handle != sceneHandle || target.scene.path != scenePath ||
                HierarchyPath(target) != targetPath || components.Length != originalComponents.Length)
                throw new InvalidOperationException("The target changed after preview.");
            for (var i = 0; i < components.Length; i++)
                if (components[i] != originalComponents[i])
                    throw new InvalidOperationException("The target's components changed after preview.");
            if (script == null || script.GetClass() != componentType || AssetDatabase.GetAssetPath(script) != scriptPath)
                throw new InvalidOperationException("The script changed after preview.");
            for (var i = 0; i < references.Length; i++)
            {
                ValidateReference(references[i]);
                if (ReferenceLabel(references[i]) != referenceLabels[i])
                    throw new InvalidOperationException("A reference target changed after preview.");
            }

            const string label = "HarnessWK: Add component and bind references";
            Undo.IncrementCurrentGroup();
            var group = Undo.GetCurrentGroup();
            Undo.SetCurrentGroupName(label);
            try
            {
                var component = Undo.AddComponent(target, componentType);
                if (component == null || Array.IndexOf(components, component) >= 0)
                    throw new InvalidOperationException("Unity could not add a new component.");

                using (var serialized = new SerializedObject(component))
                {
                    for (var i = 0; i < fields.Length; i++)
                    {
                        var field = serialized.FindProperty(fields[i]);
                        if (field == null || field.propertyType != SerializedPropertyType.ObjectReference ||
                            fields[i].Contains(".") || fields[i] == "m_Script" || fields[i] == "m_GameObject")
                            throw new InvalidOperationException("Invalid reference field: " + fields[i]);
                        field.objectReferenceValue = references[i];
                    }
                    serialized.ApplyModifiedProperties();
                    serialized.Update();
                    for (var i = 0; i < fields.Length; i++)
                        if (serialized.FindProperty(fields[i]).objectReferenceValue != references[i])
                            throw new InvalidOperationException("Unity rejected the reference: " + fields[i]);
                }
                if (PrefabUtility.IsPartOfPrefabInstance(target))
                    PrefabUtility.RecordPrefabInstancePropertyModifications(component);
                Undo.CollapseUndoOperations(group);
                return component;
            }
            catch
            {
                Undo.RevertAllDownToGroup(group);
                throw;
            }
            finally
            {
                Undo.IncrementCurrentGroup();
            }
        }

        private void ValidateReference(UnityEngine.Object reference)
        {
            if (reference == null)
                throw new InvalidOperationException("A reference target no longer exists.");
            if (EditorUtility.IsPersistent(reference))
                return;

            var gameObject = reference as GameObject;
            if (reference is Component component)
                gameObject = component.gameObject;
            if (gameObject == null || gameObject.scene.handle != sceneHandle)
                throw new InvalidOperationException("Scene references must belong to the target scene.");
        }

        private static string ReferenceLabel(UnityEngine.Object reference)
        {
            if (EditorUtility.IsPersistent(reference))
                return AssetDatabase.GetAssetPath(reference) + " (" + reference.name + ")";
            if (reference is Component component)
                return HierarchyPath(component.gameObject) + " (" + component.GetType().FullName + ")";
            return HierarchyPath((GameObject)reference) + " (GameObject)";
        }

        internal static void ValidateTarget(GameObject target)
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling)
                throw new InvalidOperationException("Wait until Unity returns to Edit Mode and finishes compiling.");
            if (target == null || EditorUtility.IsPersistent(target) || !target.scene.isLoaded ||
                string.IsNullOrEmpty(target.scene.path) || PrefabStageUtility.GetPrefabStage(target) != null ||
                (target.hideFlags & (HideFlags.NotEditable | HideFlags.DontSaveInEditor)) != 0)
                throw new InvalidOperationException("Select an editable GameObject in a loaded, saved scene.");
        }

        private static FieldInfo FindBindingField(Type type, string name)
        {
            const BindingFlags flags = BindingFlags.Public | BindingFlags.NonPublic |
                BindingFlags.Instance | BindingFlags.DeclaredOnly;
            for (; type != typeof(MonoBehaviour); type = type.BaseType)
            {
                var field = type.GetField(name, flags);
                if (field != null)
                    return field;
            }
            return null;
        }

        internal static string HierarchyPath(GameObject gameObject)
        {
            var names = new Stack<string>();
            for (var node = gameObject.transform; node != null; node = node.parent)
                names.Push(node.name + " [" + node.GetSiblingIndex() + "]");
            return string.Join("/", names);
        }
    }
}
