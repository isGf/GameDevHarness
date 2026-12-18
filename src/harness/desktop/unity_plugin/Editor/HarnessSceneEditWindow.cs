using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

namespace GameDevHarness.UnityEditor
{
    internal sealed class HarnessSceneEditWindow : EditorWindow
    {
        private MonoScript script;
        private readonly string[] fields = { "", "" };
        private readonly UnityEngine.Object[] references = new UnityEngine.Object[2];
        private HarnessSceneEdit pending;
        private string message;
        private MessageType messageType;

        [MenuItem("Tools/GameDevHarness/Scene Edit Prototype")]
        private static void Open() => GetWindow<HarnessSceneEditWindow>("GameDevHarness Scene Edit");

        private void OnGUI()
        {
            EditorGUILayout.LabelField("Selected object", Selection.activeGameObject != null
                ? Selection.activeGameObject.name : "(none)");
            EditorGUI.BeginChangeCheck();
            script = (MonoScript)EditorGUILayout.ObjectField("Component script", script, typeof(MonoScript), false);
            for (var i = 0; i < fields.Length; i++)
            {
                fields[i] = EditorGUILayout.TextField("Field " + (i + 1), fields[i]);
                references[i] = EditorGUILayout.ObjectField("Reference " + (i + 1), references[i],
                    typeof(UnityEngine.Object), true);
            }
            if (EditorGUI.EndChangeCheck())
                pending = null;

            if (GUILayout.Button("Preview for selected object"))
            {
                pending = null;
                Execute(Preview);
            }
            if (pending != null)
            {
                EditorGUILayout.HelpBox(pending.Preview, MessageType.Info);
                if (GUILayout.Button("Apply preview"))
                {
                    var operation = pending;
                    pending = null;
                    Execute(() =>
                    {
                        operation.Apply();
                        message = "Component added. Use Edit > Undo to revert the operation.";
                        messageType = MessageType.Info;
                    });
                }
            }
            if (!string.IsNullOrEmpty(message))
                EditorGUILayout.HelpBox(message, messageType);
        }

        private void Preview()
        {
            var names = new List<string>();
            var values = new List<UnityEngine.Object>();
            for (var i = 0; i < fields.Length; i++)
            {
                if (string.IsNullOrWhiteSpace(fields[i]) && references[i] == null)
                    continue;
                if (string.IsNullOrWhiteSpace(fields[i]) || references[i] == null)
                    throw new ArgumentException("Enter both the field name and the reference.");
                names.Add(fields[i].Trim());
                values.Add(references[i]);
            }
            pending = new HarnessSceneEdit(System.IO.Path.Combine(Application.dataPath, ".."),
                Selection.activeGameObject, script, names.ToArray(), values.ToArray());
        }

        private void Execute(Action operation)
        {
            message = null;
            try
            {
                operation();
            }
            catch (Exception exception)
            {
                message = exception.Message;
                messageType = MessageType.Error;
            }
        }
    }
}
