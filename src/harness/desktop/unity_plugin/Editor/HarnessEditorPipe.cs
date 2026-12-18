#if UNITY_EDITOR_WIN
using System;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;
using UnityEditor;
using UnityEngine;

namespace GameDevHarness.UnityEditor
{
    [InitializeOnLoad]
    internal static class HarnessEditorPipe
    {
        private const int MaxFrame = 64 * 1024;
        private const int RequestTimeoutMs = 5000;
        private static readonly ConcurrentQueue<PendingRequest> Queue = new ConcurrentQueue<PendingRequest>();
        private static readonly string Root = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
        private static readonly string Descriptor = Path.Combine(Root, "Library", "GameDevHarness.UnityEditor.pipe");
        private static readonly string PipeName = "GameDevHarness-Unity-" + Guid.NewGuid().ToString("N");
        private static NamedPipeServerStream listener;

        static HarnessEditorPipe()
        {
            // Import workers run editor initializers too, but cannot serve the interactive editor.
            if (AssetDatabase.IsAssetImportWorkerProcess())
                return;

            try
            {
                listener = OpenPipe();
                File.WriteAllText(Descriptor, PipeName, new UTF8Encoding(false));
                EditorApplication.update += Dispatch;
                AssemblyReloadEvents.beforeAssemblyReload += StopForReload;
                EditorApplication.quitting += StopOnQuit;
                var pipe = listener;
                _ = Task.Run(() => Listen(pipe));
            }
            catch (Exception error)
            {
                StopOnQuit();
                UnityEngine.Debug.LogWarning("GameDevHarness Unity MCP could not start: " + error);
            }
        }

        private static NamedPipeServerStream OpenPipe()
        {
            // Unity's Mono runtime does not implement the managed PipeSecurity constructor.
            // The kernel checks owner access and rejects remote clients on the pipe itself.
            const string ownerOnly = "D:P(A;;GA;;;OW)";
            if (!ConvertStringSecurityDescriptorToSecurityDescriptor(ownerOnly, 1, out var descriptor, IntPtr.Zero))
                throw new Win32Exception();
            try
            {
                var security = new SecurityAttributes
                {
                    Size = Marshal.SizeOf<SecurityAttributes>(),
                    Descriptor = descriptor,
                };
                const uint duplexOverlappedFirstInstance = 0x40080003;
                const uint rejectRemoteClients = 0x8;
                var handle = CreateNamedPipe(@"\\.\pipe\" + PipeName, duplexOverlappedFirstInstance,
                    rejectRemoteClients, 1, 4096, 4096, 0, ref security);
                try
                {
                    if (handle.IsInvalid)
                        throw new Win32Exception();
                    return new NamedPipeServerStream(PipeDirection.InOut, true, false, handle);
                }
                catch
                {
                    handle.Dispose();
                    throw;
                }
            }
            finally
            {
                LocalFree(descriptor);
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct SecurityAttributes
        {
            internal int Size;
            internal IntPtr Descriptor;
            internal int InheritHandle;
        }

        [DllImport("advapi32", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool ConvertStringSecurityDescriptorToSecurityDescriptor(
            string text, uint revision, out IntPtr descriptor, IntPtr size);

        [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern SafePipeHandle CreateNamedPipe(string name, uint mode, uint pipeMode,
            uint instances, uint outputSize, uint inputSize, uint timeout, ref SecurityAttributes security);

        [DllImport("kernel32")]
        private static extern IntPtr LocalFree(IntPtr memory);

        private static void StopForReload()
        {
            Shutdown(reloading: true);
        }

        private static void StopOnQuit()
        {
            Shutdown(reloading: false);
        }

        private static void Shutdown(bool reloading)
        {
            EditorApplication.update -= Dispatch;
            AssemblyReloadEvents.beforeAssemblyReload -= StopForReload;
            EditorApplication.quitting -= StopOnQuit;
            listener?.Dispose();
            listener = null;
            try
            {
                if (File.Exists(Descriptor) && File.ReadAllText(Descriptor).Trim() == PipeName)
                {
                    if (reloading)
                    {
                        var marker = "RELOADING:" + DateTimeOffset.UtcNow.ToUnixTimeSeconds();
                        File.WriteAllText(Descriptor, marker, new UTF8Encoding(false));
                    }
                    else
                    {
                        File.Delete(Descriptor);
                    }
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        private static async Task Listen(NamedPipeServerStream pipe)
        {
            try
            {
                while (true)
                {
                    await pipe.WaitForConnectionAsync().ConfigureAwait(false);
                    try
                    {
                        using (var deadline = new System.Threading.CancellationTokenSource(RequestTimeoutMs))
                        {
                            var header = await ReadExact(pipe, 4, deadline.Token).ConfigureAwait(false);
                            var length = BitConverter.ToInt32(header, 0);
                            if (length < 1 || length > MaxFrame)
                                continue;
                            var bytes = await ReadExact(pipe, length, deadline.Token).ConfigureAwait(false);
                            var request = new PendingRequest(new UTF8Encoding(false, true).GetString(bytes));
                            Queue.Enqueue(request);
                            var timeout = Task.Delay(RequestTimeoutMs);
                            if (await Task.WhenAny(request.Response.Task, timeout).ConfigureAwait(false) == timeout)
                                continue;
                            var body = Encoding.UTF8.GetBytes(await request.Response.Task.ConfigureAwait(false));
                            if (body.Length > MaxFrame)
                                body = Encoding.UTF8.GetBytes("{\"error\":\"Unity response exceeds the size limit.\"}");
                            var frame = new byte[4 + body.Length];
                            BitConverter.GetBytes(body.Length).CopyTo(frame, 0);
                            body.CopyTo(frame, 4);
                            await pipe.WriteAsync(frame, 0, frame.Length, deadline.Token).ConfigureAwait(false);
                            // Disconnect discards unread bytes. Wait for the client to consume the frame.
                            await ReadExact(pipe, 1, deadline.Token).ConfigureAwait(false);
                        }
                    }
                    catch (IOException) { }
                    catch (OperationCanceledException) { }
                    catch (DecoderFallbackException) { }
                    finally
                    {
                        pipe.Disconnect();
                    }
                }
            }
            catch (ObjectDisposedException) { }
            catch (IOException) { }
        }

        private static async Task<byte[]> ReadExact(Stream pipe, int size, System.Threading.CancellationToken cancellation)
        {
            var buffer = new byte[size];
            var offset = 0;
            while (offset < size)
            {
                var count = await pipe.ReadAsync(buffer, offset, size - offset, cancellation).ConfigureAwait(false);
                if (count == 0)
                    throw new EndOfStreamException();
                offset += count;
            }
            return buffer;
        }

        private static void Dispatch()
        {
            while (Queue.TryDequeue(out var request))
            {
                if (request.Age.ElapsedMilliseconds < RequestTimeoutMs)
                    request.Response.TrySetResult(HarnessEditorCommands.Execute(Root, request.Json));
            }
        }

        private sealed class PendingRequest
        {
            internal readonly Stopwatch Age = Stopwatch.StartNew();
            internal readonly TaskCompletionSource<string> Response =
                new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
            internal readonly string Json;

            internal PendingRequest(string json)
            {
                Json = json;
            }
        }
    }
}
#endif
