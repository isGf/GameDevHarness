#if GAMEDEVHARNESS_TEST_RUNNER
using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEditor.TestTools.TestRunner.Api;
using UnityEngine;

namespace GameDevHarness.UnityEditor
{
    [InitializeOnLoad]
    internal static class HarnessTestRunnerBridge
    {
        private const string StateKey = "GameDevHarness.UnityEditor.TestRunState";

        static HarnessTestRunnerBridge()
        {
            HarnessTestRunnerHook.Handler = RunTests;
        }

        private static string RunTests(string rawAction, string rawMode, string rawFilter)
        {
            var action = (rawAction ?? "run").Trim().ToLowerInvariant();
            if (action == "status")
                return JsonUtility.ToJson(Snapshot());
            if (action != "run")
                throw new ArgumentException("action must be run or status.");

            if (Load().running)
                return JsonUtility.ToJson(Snapshot("Tests are already running."));

            if (EditorApplication.isCompiling || EditorApplication.isUpdating)
                throw new InvalidOperationException("Wait until Unity finishes compiling before running tests.");

            var modeName = (rawMode ?? "edit").Trim().ToLowerInvariant();
            if (modeName != "edit" && modeName != "play")
                throw new ArgumentException("mode must be edit or play.");

            var filterText = (rawFilter ?? "").Trim();
            Save(new TestRunResult
            {
                running = true,
                finished = false,
                mode = modeName,
                filter = filterText,
                failures = Array.Empty<TestFailureInfo>(),
            });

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
            return JsonUtility.ToJson(Snapshot("Tests started. Call unity_run_tests(action=\"status\") to check results."));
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

        private static TestRunResult Snapshot(string message = "")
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

        private static string ClipText(string value, int limit) =>
            string.IsNullOrEmpty(value) ? "" : (value.Length <= limit ? value : value.Substring(0, limit) + "…");

        [Serializable]
        private sealed class TestFailureInfo
        {
            public string full_name;
            public string message;
            public string stack_trace;
        }

        [Serializable]
        private sealed class TestRunResult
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

    internal sealed class HarnessTestCallbacks : ScriptableObject, ICallbacks
    {
        public void RunStarted(ITestAdaptor testsToRun) { }

        public void TestStarted(ITestAdaptor test) { }

        public void TestFinished(ITestResultAdaptor result)
        {
            if (result == null || result.HasChildren)
                return;
            HarnessTestRunnerBridge.RecordResult(result);
        }

        public void RunFinished(ITestResultAdaptor result)
        {
            HarnessTestRunnerBridge.Finish(result != null ? result.Duration : 0);
            DestroyImmediate(this);
        }
    }
}
#endif
