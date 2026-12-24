# GameDevHarness

[简体中文](README.md) | **English**

GameDevHarness (formerly *HarnessWK*) is a local AI Agent desktop workbench designed to run alongside the Unity Editor and Blender 4.2–5.2+ LTS. It focuses on game development, 3D modeling asset pipelines, role-based Agent isolation, and everyday software engineering.

The goal is straightforward: keep every model request, tool call, file edit, and token cost transparent. You can review diffs before code edits are written, inspect a live preview and approve changes before anything touches a Unity scene, and trace every turn afterward—including exact prompts, token usage, and prompt-cache hit rates. GameDevHarness focuses on desktop Agent orchestration and editor integration alongside your IDE (which continues to handle inline completion and breakpoint debugging). It is built for developers who already have API keys, team gateways, or local models and want direct control over context budgets, prompts, and tool permissions.

### Live Demo Video (Bilibili)

> Starting from an empty Unity project, controlling **Blender 5.2 + Unity** side by side to model, self-check from 4 angles, assemble scenes, and localize UI in 18 minutes (Chinese narration): [Watch on Bilibili](https://www.bilibili.com/video/BV15WSszqEof/)

[![Blender + Unity 18-Minute Live Demo on Bilibili](docs/images/demo-video-cover.jpg)](https://www.bilibili.com/video/BV15WSszqEof/)

![GameDevHarness Workbench, Inline Captures, and Token/Cache Board](docs/images/workbench-overview.png)

---

## Design Philosophy

Most project-centric AI workbenches (such as Codex, WorkBuddy, or Qoder) share installed Skills and MCP servers globally across workspaces. Because Skills rely on frontmatter descriptions for progressive loading, installing tools for different domains can cause cross-contamination between unrelated tasks.

A concrete example:
> Suppose you have two folders: **Writing** and **Development**. For writing tasks, you installed a "de-AI prose" skill whose description says *"produce clear, natural, human-friendly explanations"*. Later, while working inside the **Development** folder, you ask *"I don't understand this code—can you explain it in plain terms?"* The model can easily trigger the writing skill in the middle of a coding session.

Inspired by QwenPaw's **Agent-first** model, GameDevHarness separates the worker from the workspace:
- **An Agent is a role**: Each custom Agent represents a distinct role (for example, *Unity Developer*, *Blender Artist*, or *Technical Writer*) with its own system instructions, local copy of Skills, MCP tool grants, and long-term memory.
- **A folder is a job site**: The project directory holds source code, assets, and project work logs (such as `GameDevHarness_WorkLog.md`).

Working with GameDevHarness means assigning a specific Agent to a specific directory—when you point your Unity Agent at a codebase, it only brings development tools and skills with it.

![Per-Agent Unity (31) and Blender (11) MCP Tool Grants](docs/images/agent-mcp-config.png)

The same isolation principle applies to Unity integration. GameDevHarness's built-in Unity MCP uses a **STDIO relay + Windows Named Pipe bound to each Unity project path**, served natively inside Unity via .NET `NamedPipeServerStream`:
- **No port conflicts across multiple Unity projects**: Each open Unity Editor binds its own pipe automatically—no manual port numbers and no risk of sending Project A's edits to Project B.
- **Zero external runtime dependencies**: No Node.js, `uv`, or separate daemon is required for Unity communication. External shared services remain supported via Streamable HTTP MCP.

---

## Key Features

### Desktop Workbench & Agent Engine
- **Multi-provider model support**: Works with OpenAI-compatible endpoints (DeepSeek, Qwen, NewAPI, Ollama, etc.), Anthropic, and Gemini. Switch per-model reasoning effort directly inside the composer model card (with automatic fallback if an upstream gateway rejects a tier) and configure per-model context budgets (`4k` to `2M`).
- **Isolated custom Agents**: Each custom Agent has its own storage folder, default model, system instructions, local Skill copies (with update detection and one-click sync), long-term memory, and permission rules.
- **Granular permissions & Diff review**: Independent controls for file reads, file writes, and shell execution. Built-in `edit_file` supports multi-hunk edits in one call, UTF-8 / UTF-8 BOM / GB18030 (GBK) / UTF-16 encoding preservation, approval prompts before writing, and full diff history in the right-hand **File Changes** (`文件改动`) panel.
- **Long-session reliability**: Collapsible streaming reasoning traces, grouped consecutive read/edit steps, per-message timestamps, inline image rendering (`show_image` with merged multi-image gallery lightbox), direct saving of chat attachments (`save_attachment`), queued follow-up messages with **mid-run steering**, message recall back into the composer, conversation branching (`Fork`), manual and smart auto-compaction (capped at 200k tokens to prevent runaway token burn), live context window telemetry, checkpoint resume, retry on 429/502/stream drops, skill-read deduplication, and read-only loop circuit breaking.
- **Run logs & telemetry**: Inspect per-turn tool arguments and outputs in **Run Log** (`运行记录`), and monitor context usage, cache hit rates, TTFT, and output TPS in **Session Details** (`对话详情`).
- **General MCP client**: Supports both STDIO and Streamable HTTP MCP servers with per-Agent tool allowlists.

### Unity Editor Integration (Windows, 31 Built-in MCP Tools)
When the session workspace is set to a Unity project root, a **Unity status pill** appears in the top bar (click to toggle the right-hand **Unity Tools** panel):
- **Embedded UPM package with isolated `.asmdef`**: Installs into `Packages/com.gamedevharness.unity/` without cluttering `Assets/`. Because the plugin compiles in its own assembly separate from `Assembly-CSharp`, it stays connected and can still inspect Console errors even when project scripts fail to compile. Legacy `Packages/com.harnesswk.unity/` and `Assets/HarnessWK/Editor/` installs are migrated and cleaned up automatically when clicking **Update Unity MCP** (`更新 Unity MCP`).
- **Live status & asset refresh**: Displays Unity version, active scene, compilation/play state, and one-click `AssetDatabase.Refresh()`. Survives Domain Reloads with automatic pipe retry.
- **Zero-token local diagnostics**: Scan scenes and prefabs for Missing Scripts and broken `ObjectReference` links, or reverse-lookup `.meta` GUID references across the entire project directly from the UI without spending model tokens.
- **Preview-then-approve editor workflow**: Inspect project settings (Tags/Layers/Render Pipeline/Build Settings), search assets via `AssetDatabase`, read/clear Console, browse hierarchy and Inspector (including `RectTransform` and render bounds), programmatically select objects and focus Scene View, switch/save scenes and enter/exit Prefab Mode, attach custom scripts or built-in components, manage materials/shaders/prefabs, compose uGUI/TMP layouts with persistent event bindings, run EditMode/PlayMode tests, execute `[MenuItem]` commands, and capture Scene / Game / Editor / sub-window / 3D multi-angle views. Every scene-mutating tool generates a preview first, requires explicit approval, and supports single-step Unity `Ctrl+Z` undo.
- **Automatic work log**: Appends concise change summaries to `GameDevHarness_WorkLog.md` in the project root after code or scene updates.

#### Built-in 31 Unity MCP Tools

| Category | Tool | Approval | Description |
| --- | --- | --- | --- |
| Inspect & Locate | `unity_selection` | Auto | Read current Unity Editor selection (single, multi-select, and Project assets) with hierarchy paths and object IDs |
| Inspect & Locate | `unity_select_object` | Auto | Select a scene object or Project asset by ID, name, or path; refreshes Inspector with optional Scene View focus (`F`) and Ping |
| Inspect & Locate | `unity_project_info` | Auto | Read Unity version, Build Target, render pipeline (Built-in/URP/HDRP), loaded scenes, Build Settings, Tags, and Layers |
| Inspect & Locate | `unity_find_assets` | Auto | Search project assets via `AssetDatabase` syntax (`t:Prefab`, `t:Material`, `t:Scene`, keywords, folder filter) |
| Inspect & Locate | `unity_console` | Auto | Read Unity Console logs and compilation status (supports incremental cursor polling and `clear=true`) |
| Inspect & Locate | `unity_hierarchy` | Auto | Query loaded scenes or Prefab hierarchies with parent expansion and name/path search |
| Inspect & Locate | `unity_inspector` | Auto | Inspect components, local/world Transform, UI `RectTransform`, Tag/Layer/Static, active state, render bounds, and serialized fields |
| Inspect & Locate | `unity_audit_missing` | Auto | Scan loaded scenes and/or Prefabs for Missing Scripts and broken `ObjectReference` links |
| Inspect & Locate | `unity_find_references` | Auto | Reverse-search a `.meta` GUID across scenes, prefabs, materials, controllers, and ScriptableObjects |
| Inspect & Locate | `unity_capture_view` | Auto | Capture Scene View, Game View (with Overlay UI), full Editor window, any open sub-window, offscreen camera, or 2×2 3D `multi_angle` sheet |
| Build & Runtime | `unity_refresh` | Auto | Trigger `AssetDatabase.Refresh()`, wait for compilation/Domain Reload locally, and return fresh compiler errors in one call |
| Build & Runtime | `unity_scene` | Per-call approval | List, open, or save scenes (blocks unsaved dirty scenes by default), or enter/exit Prefab Mode |
| Build & Runtime | `unity_playmode` | Per-call approval | Check, enter, or exit Play Mode to verify runtime behavior and catch runtime exceptions |
| Build & Runtime | `unity_run_tests` | Per-call approval | Run or poll Unity Test Runner EditMode / PlayMode tests with keyword filtering and failure stacks |
| Build & Runtime | `unity_menu_item` | Per-call approval | Execute Unity Editor menu items (including custom `[MenuItem]` commands; blocks destructive/quit menus) |
| Domain Composite | `unity_material` | Read auto / Write preview | Search shaders & inspect material properties (`find_shader`/`get_shader_properties`/`info`), or preview creating, editing, and assigning `.mat` assets (`create`/`set_property`/`assign`) |
| Domain Composite | `unity_prefab` | Preview only | Preview saving a scene object as a Prefab (`create`), or applying, reverting, or unpacking a Prefab instance (`apply`/`revert`/`unpack`) |
| Domain Composite | `unity_ui_compose` | Preview only | Preview creating Canvas / Panel / Image / Text(TMP) / Button elements and binding persistent UI events (`bind_event`) |
| Domain Composite | `unity_asset_import` | Read auto / Write preview | Inspect asset GUID/sub-assets/importer settings (`info`), or preview updating `TextureImporter` (`set_texture`), `ModelImporter` (`set_model`), and safe `.meta`-preserving asset moves (`move`) |
| Scene Edit Preview | `unity_preview_add_component` | Preview only | Preview attaching a custom `MonoBehaviour` script or built-in component (`BoxCollider`, `CanvasGroup`, `AudioSource`, etc.) with serialized bindings |
| Scene Edit Preview | `unity_preview_set_field` | Preview only | Preview editing scalar, enum, `Color`, `Vector2/3/4`, `LayerMask`, nested struct/array elements, or `ObjectReference` fields (`object_id`/`hierarchy_path` refs, Sprite sub-asset auto-match, and batch `changes` up to 32 edits) |
| Scene Edit Preview | `unity_preview_transform` | Preview only | Preview updating local position, Euler rotation, and/or scale |
| Scene Edit Preview | `unity_preview_rect_transform` | Preview only | Preview updating UI `RectTransform` anchors, position, size, pivot, offsets, rotation, and scale |
| Scene Edit Preview | `unity_preview_object_meta` | Preview only | Preview editing GameObject name, Tag, Layer (optionally including children), and Static flags |
| Scene Edit Preview | `unity_preview_create_object` | Preview only | Preview creating an empty GameObject at root or under a specified parent |
| Scene Edit Preview | `unity_preview_instantiate_prefab` | Preview only | Preview instantiating an `Assets/...prefab` into the active scene or Prefab Mode |
| Scene Edit Preview | `unity_preview_set_active` | Preview only | Preview toggling `GameObject.SetActive` |
| Scene Edit Preview | `unity_preview_reparent` | Preview only | Preview changing an object's parent (with configurable `world_position_stays`) |
| Scene Edit Preview | `unity_preview_remove_component` | Preview only | Preview removing a component by index (protects `Transform` / `RectTransform`) |
| Scene Edit Preview | `unity_preview_delete_object` | Preview only | Preview deleting an object and its children in a scene or Prefab Mode |
| Scene Edit Apply | `unity_apply_edit` | Per-call approval | Submit a generated `preview_id` for user approval and apply the edit (supports `Ctrl+Z` undo) |

### Blender 3D Modeling Integration (Blender 4.2–5.2+ LTS, 11 Built-in MCP Tools)
Create a dedicated **Blender Modeling Assistant** (`Blender 建模助手`) Agent, or authorize **both Unity MCP and Blender MCP** on the same Agent for end-to-end modeling-to-Unity pipelines:
- **Auto-discovery, one-click install & launch**: Automatically detects local Blender installs, copies and enables the bundled Add-on in background mode, and provides one-click **Launch Blender** plus zero-token mesh health audits from the right-hand panel.
- **2×2 multi-angle visual self-check**: `blender_capture_view(view="multi_angle")` renders four labeled studio angles (`Front`, `Right`, `Back`, `Top`) via Eevee, stitches them into a single 2×2 JPEG contact sheet, displays it inline, and attaches it to vision-enabled models.
- **11 high-cohesion tools**: `blender_scene_info`, `blender_inspect_object`, `blender_audit_mesh`, `blender_run_python` (with `Ctrl+Z` Undo snapshots), `blender_fix_mesh` (apply transforms, recalculate normals, bottom-center origin, Smart UV, decimate, triangulate), `blender_material` (Principled PBR + texture nodes), `blender_capture_view`, `blender_import_asset`, `blender_export_unity` (Unity-axis FBX/GLB), `blender_select_object`, and `blender_file`.

### Screenshots

**Built-in Role Templates (Blank / Unity Development Assistant / Blender Modeling Assistant)**

![Create Agent Role Templates](docs/images/new-agent-templates.png)

**Unity Viewport Capture Lightbox Inspection**

![Unity Game View Fullscreen Lightbox](docs/images/unity-capture-lightbox.png)

---

## Quick Start

> Note: The desktop UI labels are currently in Chinese; English translations are shown alongside the UI labels below.

### Option 1: Windows Standalone Package (No Python Required)
1. Download the latest `GameDevHarness-v*-win64.zip` from [GitHub Releases](https://github.com/isGf/GameDevHarness/releases) and extract it to a local folder.
2. Launch `GameDevHarness.exe` (if Windows SmartScreen prompts on first run, choose **More info** → **Run anyway**).
3. Open **Settings → Models** (`设置 → 模型`) in the bottom-left corner:
   - Choose a provider, enter the API base URL and API key (or an environment variable name);
   - Click **Fetch Models** (`获取模型列表`) to select models (or manually enter a model ID and click **Add**);
   - Click **Test Connection** (`测试连通性`), and if you plan to send images or inspect Unity viewport captures, also click **Test Vision** (`测试识图`);
   - Adjust context budget as needed, then click **Save & Apply** (`保存并应用`). Reasoning effort can be switched anytime per model inside the composer model card.
4. Future releases can be downloaded and applied in one click from **Settings → About** (`设置 → 关于`). Fresh installs store user data under `%LOCALAPPDATA%\GameDevHarness\.gamedevharness`; existing HarnessWK installs (`%LOCALAPPDATA%\HarnessWK\.harnesswk`) are automatically migrated on startup without losing sessions, Agents, or keys (for portable mode, create an empty `.gamedevharness` folder next to `GameDevHarness.exe`).

### Option 2: Run from Source (Python 3.11+)
```bash
# Create and activate a virtual environment (conda or venv)
pip install -e ".[dev]"

# Launch the native desktop window
harness-ui

# Or open in your browser
harness-ui --browser

# Or run the terminal CLI
harness
```

---

## Setting Up Unity Integration (Windows)

1. **Configure a model**
   Set up your model provider in **Settings → Models** (`设置 → 模型`). If you want the model to inspect Unity viewport screenshots (`unity_capture_view`), run **Test Vision** (`测试识图`) on that model and save.

2. **Create and switch to a Unity Agent**
   Click **+ New** (`+ 新建`) at the top-left, choose the **Unity Development Assistant** (`Unity 开发助手`) template, confirm the name and storage folder, and click **Create** (`创建`).
   This automatically installs the `unity-development` skill and pre-authorizes all 31 built-in `Unity Editor（本机）` MCP tools (all scene writes still require preview + approval).
   > The built-in **Default Agent** (`默认 Agent`) is intended for general chat and ordinary file work and does not attach MCP servers. Always use a custom Agent for Unity MCP.

3. **Tune instructions and permissions (Optional)**
   Click the gear icon next to the Agent selector to open **Agent Configuration** (`Agent 配置`):
   - **Default Instructions** (`默认提示词`): add project conventions, script folders, or comment style;
   - **MCP**: restrict or customize the authorized Unity tool list;
   - **Runtime Permissions** (`运行权限`): configure file read/write and shell approval modes (Unity scene writes and Play Mode always ask per call).

4. **Select the Unity project root**
   Click **Select Working Directory** (`选择工作目录`) at the top of the conversation and pick the Unity project root folder (containing `Assets`, `Packages`, and `ProjectSettings`). Once recognized, the **Unity** tab appears in the top-right bar.

5. **Install the Unity Editor plugin**
   Open the **Unity** tab and click **Install Unity MCP** (`安装 Unity MCP`). This installs the embedded UPM package into `Packages/com.gamedevharness.unity/` without touching `Assets/`.

6. **Compile in Unity and verify the connection**
   Open the same project in the Unity Editor and wait for script compilation to finish. Return to GameDevHarness and click **Test Connection** (`检测连接`) in the **Unity** tab—the header badge will switch to **Unity Connected** (`Unity 已连接`).

7. **Plugin updates & `.gitignore`**
   After upgrading GameDevHarness, if a newer editor plugin is bundled, click **Update Unity MCP** (`更新 Unity MCP`) in the **Unity** tab (legacy `Packages/com.harnesswk.unity/` and `Assets/HarnessWK/Editor/` installs are migrated and cleaned automatically). For team repositories, add the embedded plugin and local work log to `.gitignore`:
   ```gitignore
   Packages/com.gamedevharness.unity/
   GameDevHarness_WorkLog.md
   ```

---

## Project Structure

```text
src/harness/
├── core/           # Agent loop, context manager, multi-provider adapters, message & event protocol
├── tools/          # Workspace filesystem tools (multi-hunk edit_file, GBK/UTF-8) and controlled shell
├── safety/         # Workspace path confinement and read/write/exec permission policy
├── mcp/            # STDIO / Streamable HTTP MCP client and Unity Named Pipe relay
├── observability/  # JSONL trace logger
└── desktop/        # FastAPI + WebSocket backend, pywebview launcher, frontend UI, and Unity Editor plugin
packaging/          # Windows PyInstaller build script, offline Unity C# compile check, icon, and smoke tests
tests/              # Unit, desktop, and MCP integration tests
```

---

## License

Licensed under the [Apache License 2.0](LICENSE).
