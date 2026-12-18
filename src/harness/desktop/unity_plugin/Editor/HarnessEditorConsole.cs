using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEditor.Compilation;
using UnityEngine;

namespace GameDevHarness.UnityEditor
{
    [InitializeOnLoad]
    internal static class HarnessEditorConsole
    {
        private const string StateKey = "GameDevHarness.EditorConsole";
        private const int Capacity = 100;
        private const int PageSize = 8;
        private static readonly Journal State;

        static HarnessEditorConsole()
        {
            if (AssetDatabase.IsAssetImportWorkerProcess())
                return;
            var json = SessionState.GetString(StateKey, "");
            State = string.IsNullOrEmpty(json) ? new Journal() : JsonUtility.FromJson<Journal>(json);
            Application.logMessageReceived += OnLog;
            CompilationPipeline.compilationStarted += OnCompilationStarted;
            CompilationPipeline.assemblyCompilationFinished += OnAssemblyFinished;
            CompilationPipeline.compilationFinished += OnCompilationFinished;
            AssemblyReloadEvents.beforeAssemblyReload += Save;
        }

        internal static string LiveStatus(string activeScene)
        {
            var status = new LiveSnapshot
            {
                connected = true,
                compiling = EditorApplication.isCompiling || State.compilation == "compiling",
                updating = EditorApplication.isUpdating,
                playing = EditorApplication.isPlaying,
                compilation_errors = State.errors,
                compilation_warnings = State.warnings,
                last_compilation = State.compilation,
                latest_cursor = State.cursor,
                scene = activeScene ?? "",
            };
            return JsonUtility.ToJson(status);
        }

        internal static string Read(int after, bool clear = false)
        {
            if (clear)
                Clear();
            var status = new Snapshot
            {
                compiling = EditorApplication.isCompiling || State.compilation == "compiling",
                updating = EditorApplication.isUpdating,
                playing = EditorApplication.isPlaying,
                last_compilation = State.compilation,
                compilation_errors = State.errors,
                compilation_warnings = State.warnings,
                latest_cursor = State.cursor,
            };
            var messages = new List<Entry>();
            status.truncated = State.entries.Count > 0 && after >= 0 && after < State.entries[0].cursor - 1;
            if (after > State.cursor)
            {
                after = -1;
                status.truncated = true;
            }
            status.next_cursor = Math.Max(0, after);
            var start = after < 0 ? Math.Max(0, State.entries.Count - PageSize) : 0;
            for (var i = start; i < State.entries.Count; i++)
            {
                var entry = State.entries[i];
                if (entry.cursor <= after)
                    continue;
                if (messages.Count == PageSize)
                {
                    status.has_more = true;
                    break;
                }
                messages.Add(entry);
                status.next_cursor = entry.cursor;
            }
            status.entries = messages.ToArray();
            return JsonUtility.ToJson(status);
        }

        internal static void Clear()
        {
            State.entries.Clear();
            Save();
            try
            {
                var logEntries = typeof(Editor).Assembly.GetType("UnityEditor.LogEntries")
                    ?? typeof(Editor).Assembly.GetType("UnityEditorInternal.LogEntries");
                logEntries?.GetMethod("Clear", System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static)
                    ?.Invoke(null, null);
            }
            catch { }
        }

        private static void OnLog(string message, string stack, LogType type)
        {
            Add(type.ToString(), message, stack, "");
        }

        private static void OnCompilationStarted(object context)
        {
            State.compilation = "compiling";
            State.errors = State.warnings = 0;
        }

        private static void OnAssemblyFinished(string assembly, CompilerMessage[] messages)
        {
            foreach (var message in messages)
            {
                if (message.type == CompilerMessageType.Error)
                    State.errors++;
                else
                    State.warnings++;
                Add(message.type.ToString(), message.message, "",
                    message.file + ":" + message.line + ":" + message.column);
            }
        }

        private static void OnCompilationFinished(object context)
        {
            State.compilation = State.errors == 0 ? "succeeded" : "failed";
            Save();
        }

        private static void Add(string severity, string message, string stack, string location)
        {
            if (State.entries.Count >= Capacity)
                State.entries.RemoveAt(0);
            State.entries.Add(new Entry
            {
                cursor = ++State.cursor, severity = severity, message = Clip(message, 650),
                stack = Clip(stack, 450), location = Clip(location, 300), utc = DateTime.UtcNow.ToString("O"),
            });
        }

        private static string Clip(string value, int limit) => value?.Length > limit ? value.Substring(0, limit) + "…" : value;
        private static void Save() => SessionState.SetString(StateKey, JsonUtility.ToJson(State));

        [Serializable]
        private sealed class Journal
        {
            public List<Entry> entries = new List<Entry>();
            public int cursor, errors, warnings;
            public string compilation = "unknown";
        }

        [Serializable]
        private sealed class Entry
        {
            public int cursor;
            public string severity, message, stack, location, utc;
        }

        [Serializable]
        private sealed class Snapshot
        {
            public bool compiling, updating, playing, has_more, truncated;
            public int compilation_errors, compilation_warnings, latest_cursor, next_cursor;
            public string last_compilation;
            public Entry[] entries;
        }

        [Serializable]
        private sealed class LiveSnapshot
        {
            public bool connected, compiling, updating, playing;
            public int compilation_errors, compilation_warnings, latest_cursor;
            public string last_compilation, scene;
        }
    }
}
