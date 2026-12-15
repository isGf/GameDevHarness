---
name: unity-development
description: Unity 项目开发与编辑器操作。用于修改 C# 脚本、定位编译错误、处理场景和 Prefab，并通过已授权的 Unity MCP 验证结果。
---

# Unity 开发

## 确认项目和工具

- 以会话工作目录为准。项目根目录通常包含 `Assets/`、`Packages/` 和 `ProjectSettings/`。从 `ProjectSettings/ProjectVersion.txt` 核对版本，按任务需要查 `Packages/manifest.json`、`.asmdef` 和相关脚本。若工作目录里有多个项目，请用户指定目标。
- 查看当前会话实际提供的 Unity MCP 工具。操作编辑器前，先用已授权的查询工具核对编辑器打开的是该项目，以及当前场景、选中对象、播放模式或 Console 状态。编辑器对应项目无法确认时，先澄清再修改。
- 优先定向搜索 `Assets` 及相关本地包，跳过生成目录 `Library`、`Temp`、`Logs`、`Obj`。

## 查询编辑器

- `unity_console` 提供编译状态、错误位置和最近日志。改 C# 前记录 `latest_cursor`，改完后可调用 `unity_refresh` 主动触发 `AssetDatabase.Refresh()`，再轮询 `unity_console` 直到编译和导入结束并读取新日志。`last_compilation=unknown` 表示插件还未观察到本次编辑器会话中的编译结果。
- `unity_hierarchy` 用 `scope=scene` 和空 `path` 列出已加载的已保存场景。指定场景路径或 `scope=prefab_asset` 与 `Assets/...prefab` 路径时，默认只返回根级对象（`direct_children=true`）并附带 `child_count`；展开某个父对象传 `parent_id`，按名称或路径关键词全树查找传 `name_contains`。避免在大型场景中盲目用 `offset` 逐页扫描。将返回的对象 ID 传给 `unity_inspector` 读取组件、完整局部/世界 Transform（位置/旋转/缩放）、激活状态和渲染包围盒（`bounds_center`/`bounds_size`），再按返回的组件索引读取可见字段。用 `next_offset` 翻页。
- **体检与依赖反查**：排查场景或 Prefab 的丢失脚本与断链引用时调用只读工具 `unity_audit_missing`（`scope` 可选 `scene` / `prefabs` / `all`）；修改或删除脚本、Prefab、材质等资产前先调用 `unity_find_references(asset_path=...)` 核对项目内引用范围。
- **画面验证与运行检查**：需要确认物体位置、朝向、遮挡、UI 排版或编辑器面板状态时，调用 `unity_capture_view`：
  - `view="scene"`：截取 Scene View（含 Gizmos、线框、选框）；
  - `view="game"`：截取 Game View（含 Screen Space - Overlay Canvas UI 叠加层）；
  - `view="editor"`：截取整个 Unity 编辑器主窗口（同时看到 Hierarchy、Scene/Game、Inspector、Project、Console）；
  - `view="window", window="Inspector"|"Hierarchy"|"Console"|"Project"|"Animator"|...`：截取任意已打开的 Unity 面板（`window` 传空或 `"list"` 可列出所有已打开窗口）；
  - `view="camera"`：强制离屏 3D 相机渲染（Unity 窗口最小化时也可用）。
  - 截图会自动展示在用户对话流中（开启识图时也会自动附带给模型核对）；若需给用户看项目里的其他贴图/图片文件，可调用 `show_image(path=..., caption=...)`。
  - 需要验证运行时行为或抓取 `NullReferenceException` 等运行报错时，调用 `unity_playmode(action="enter")`（需用户审批），稍后用 `unity_console(offset=cursor_before)` 读取新增日志，验证结束后调用 `unity_playmode(action="exit")` 退回 Edit Mode。

## 执行改动

- 先说明要修改的脚本、场景、对象或组件。脚本修改用内置文件工具，让实际写入进入「文件改动」审阅。保留现有程序集边界、序列化字段及资产引用。
- 场景、Prefab、材质和其他序列化资产必须优先通过 Unity 编辑器 MCP 工具操作；**禁止**在 Unity 打开的情况下用 `edit_file` / `write_file` 直接手改 `.unity` 场景或 `.prefab` YAML 文件，以免导致磁盘与编辑器内存不同步或损坏引用。实验性或可能破坏原资产的变更先在副本验证。删除资产、应用 Prefab Override、批量移动资产或修改项目设置前，明确说明目标和影响并取得用户确认。移动资产时保留对应的 `.meta`。
- 使用 HarnessWK 内置的 Unity MCP 挂载已编译的 MonoBehaviour 时：
  - 若用户指明操作“当前选中对象”，依次调用 `unity_selection`、`unity_preview_add_component(selection=...)`、`unity_apply_edit`；
  - 若用户指明场景中的对象名称且无需手动点选，先用 `unity_hierarchy(name_contains=...)` 找到 `object_id`，再直接调用 `unity_preview_add_component(scope, path, object_id, script, bindings)` 和 `unity_apply_edit`（同时支持普通对象和场景中的 Prefab 实例）。
  - 预览需要脚本的 `Assets/` 路径，绑定可以引用同一场景中名称唯一的对象或 `Assets/` 下的主资源。执行工具会显示预览并发起审批。成功后可在 Inspector 核对并用一次 Unity Undo 撤销，场景由用户手动保存。连接中断且结果不明时，先请用户核对 Inspector。
- 编辑现有组件字段或场景对象时，优先使用对应的预览工具，再调用 `unity_apply_edit` 请求用户审批：
  - `unity_preview_set_field`：修改标量/枚举字段（传 `value`）或绑定/清空对象与资产引用（传 `object_ref`）；
  - `unity_preview_transform` / `unity_preview_move_object`：修改局部位置、旋转（`euler`）和缩放（`scale`）；
  - `unity_preview_create_object` / `unity_preview_instantiate_prefab`：新建空物体或实例化 `Assets/...prefab`；
  - `unity_preview_set_active` / `unity_preview_reparent`：切换激活状态或更改父级；
  - `unity_preview_remove_component` / `unity_preview_delete_object`：移除组件或删除物体（支持一次 Undo 撤销）。
  - 场景 Prefab 实例只产生该实例的覆盖。
- 编辑 Prefab 资源时让用户先在 Unity 打开该资源的 Prefab Mode，再重新查询对象。审批中注明资源路径和影响范围。保存遵循 Unity 的 Auto Save 设置，Undo 在当前编辑上下文内使用。预览失效后重新读取目标，重新请求审批。
- 沿用 HarnessWK 的文件权限与工具审批。缺少工具时，完成可用的文件工作，并说明剩下哪一步需要编辑器。用户拒绝操作时，停在该操作并说明影响。

## 验证

1. 修改前用可用的 Console 查询记录相关已有错误。改完后等待 Unity 导入和编译结束，再查看新增错误及其文件和行号。
2. 按任务核对组件引用和序列化值，必要时运行相关的 Edit Mode 或 Play Mode 测试。只汇报实际观测到的结果。
3. Unity MCP 不可用时，明确区分「文件已修改」和「Unity 编译或场景行为仍待验证」，给出用户可在编辑器中执行的最短验证步骤。
4. 完成代码或场景改动后，HarnessWK 会自动把改动摘要写入项目根目录的 `HarnessWK_WorkLog.md`。最终回复请简洁说明：**核心实现思路、关键脚本/字段用途、挂在哪个对象上以及开发人员接手时需要注意的事项**，方便 Unity 团队直接阅读。
