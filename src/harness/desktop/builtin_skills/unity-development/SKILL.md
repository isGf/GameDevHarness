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

- `unity_console` 提供编译状态、错误位置和最近日志（传 `clear=true` 可在读取前清空 Console 与缓存）。改完 C# 脚本后直接调用 `unity_refresh`（默认 `wait_for_compile=true`），它会在本地自动等待导入、编译与 Domain Reload 完成，并直接一并返回编译状态与最新错误列表，**不要在 `unity_refresh` 之后再反复单独轮询 `unity_console`**（仅需看运行时日志时再查 `unity_console`）。`last_compilation=unknown` 表示插件还未观察到本次编辑器会话中的编译结果。
- **并发批量调用（提速省 Token）**：需要查询多个物体的 `unity_hierarchy` / `unity_inspector` 或读取多个脚本文件时，**必须在同一轮并行发出多个工具调用**，不要每轮只查 1 个对象；修改同一场景/Prefab 内多个组件字段时，必须合并进单次 `unity_preview_set_field(changes=[...])`。
- `unity_project_info` 一次读取 Unity 版本、Build Target、渲染管线（Built-in / URP / HDRP）、已加载场景与脏状态、当前 Prefab Mode、Build Settings 场景列表以及全部 Tags 和 Layers；搜索项目资产优先用 `unity_find_assets(filter=..., folder=...)`（支持 `t:Prefab`、`t:Material`、`t:Scene`、`t:AudioClip` 等原生筛选）。
- `unity_hierarchy` 用 `scope=scene` 和空 `path` 列出已加载的已保存场景。指定场景路径或 `scope=prefab_asset` 与 `Assets/...prefab` 路径时，默认只返回根级对象（`direct_children=true`）并附带 `child_count`；展开某个父对象传 `parent_id`，按名称或路径关键词全树查找传 `name_contains`（每页最多 30 项）。**查找场景/Prefab 中的中文对象名务必用 `unity_hierarchy(name_contains=...)`，不要用 `search_files` 正则搜 `.unity`/`.prefab` YAML（Unity 会将非 ASCII 中文转义为 `\uXXXX` 存储）**。避免在大型场景中盲目用 `offset` 逐页扫描。将返回的对象 ID 传给 `unity_inspector` 读取组件、完整局部/世界 Transform、UI `RectTransform`、激活状态、Tag/Layer/Static 和渲染包围盒（`bounds_center`/`bounds_size`），再按返回的组件索引读取可见字段（字段显示为数组或结构体时，可传 `field_prefix` 如 `buttons`/`m_Colors` 展开查看子字段及精确 `propertyPath`）。用 `next_offset` 翻页。
- **选中对象与视口定位**：读取用户当前选中的对象时调用 `unity_selection`（支持单选、多选和 Project 资产，返回全部选中对象的 `object_id`、`hierarchy_path`、`scene` 和 `scope`）；需要切换 Unity 当前选中对象、在 Hierarchy/Project 高亮定位、让 Scene View 聚焦（`F`）或紧接着截取该对象的 Inspector 画面时，先调用 `unity_select_object`（传 `object_id`、`name_contains`、`asset_path` 或 `clear=true`，可选 `focus_scene_view=true` / `ping=true`）；选中后会自动刷新 Inspector，随后直接调用 `unity_capture_view(view="window", window="Inspector")` 即可截到对应对象的 Inspector。
- **体检与依赖反查**：排查场景或 Prefab 的丢失脚本与断链引用时调用只读工具 `unity_audit_missing`（`scope` 可选 `scene` / `prefabs` / `all`）；修改或删除脚本、Prefab、材质等资产前先调用 `unity_find_references(asset_path=...)` 核对项目内引用范围。
- **画面验证与运行检查**：需要确认物体位置、朝向、遮挡、UI 排版或编辑器面板状态时，调用 `unity_capture_view`：
  - `view="scene"`：截取 Scene View（含 Gizmos、线框、选框）；
  - `view="game"`：截取 Game View（含 Screen Space - Overlay Canvas UI 叠加层）；
  - `view="editor"`：截取整个 Unity 编辑器主窗口（同时看到 Hierarchy、Scene/Game、Inspector、Project、Console）；
  - `view="window", window="Inspector"|"Hierarchy"|"Console"|"Project"|"Animator"|...`：截取任意已打开的 Unity 面板（`window` 传空或 `"list"` 可列出所有已打开窗口）；
  - `view="camera"`：强制离屏 3D 相机渲染（Unity 窗口最小化时也可用）；
  - `view="multi_angle"`：围绕指定 `object_id` 或当前选中 3D 对象自动渲染 2×2 正/侧/背/俯视等轴测四视角拼图，核对模型朝向与穿模非常直观。
  - 截图会自动展示在用户对话流中（开启识图时也会自动附带给模型核对）；若需给用户看项目里的其他贴图/图片文件，可调用 `show_image(path=..., caption=...)`。
  - 需要验证运行时行为或抓取 `NullReferenceException` 等运行报错时，调用 `unity_playmode(action="enter")`（需用户审批），稍后用 `unity_console(offset=cursor_before)` 读取新增日志，验证结束后调用 `unity_playmode(action="exit")` 退回 Edit Mode。
  - **静态 UI 编辑态优先规范**：在 Hierarchy 视图确认存在并且是纯 UI 颜色、背景板、字体、布局、显隐这类静态样式改动，直接修改场景或 Prefab 上的序列化组件，并在 Edit Mode 临时切换物体显隐截图确认（看完还原显隐），禁止写运行时覆写代码或为静态 UI 反复进出 Play Mode。
  - 需要跑项目内置单元测试时，调用 `unity_run_tests(action="run", mode="edit"|"play", filter=...)`（需审批），稍后调用 `unity_run_tests(action="status")` 查询通过数与失败堆栈。

## 执行改动

- 先说明要修改的脚本、场景、对象或组件。脚本修改用内置文件工具，让实际写入进入「文件改动」审阅。保留现有程序集边界、序列化字段及资产引用。
- 场景、Prefab、材质和其他序列化资产必须优先通过 Unity 编辑器 MCP 工具操作；**禁止**在 Unity 打开的情况下用 `edit_file` / `write_file` 直接手改 `.unity` 场景或 `.prefab` YAML 文件，以免导致磁盘与编辑器内存不同步或损坏引用。实验性或可能破坏原资产的变更先在副本验证。删除资产、应用 Prefab Override、批量移动资产或修改项目设置前，明确说明目标和影响并取得用户确认。移动资产时保留对应的 `.meta`。
- 使用 GameDevHarness 内置的 Unity MCP 挂载组件时：
  - 既支持自定义 MonoBehaviour（传 `script="Assets/...cs"`），也支持 Unity 内置或程序集组件（传 `component_type`，如 `BoxCollider`、`CanvasGroup`、`AudioSource`、`UnityEngine.UI.Image`、`TMPro.TextMeshProUGUI`）；
  - 若用户指明操作“当前选中对象”，依次调用 `unity_selection`（或先 `unity_select_object`）、`unity_preview_add_component(selection=...)`、`unity_apply_edit`；
  - 若用户指明场景或 Prefab Mode 中的对象名称且无需手动点选，先用 `unity_hierarchy(name_contains=...)` 找到 `object_id`，再直接调用 `unity_preview_add_component(scope, path, object_id, script/component_type, bindings)` 和 `unity_apply_edit`。
  - 绑定可引用同一场景中名称唯一的对象或 `Assets/` 下的主资源。执行工具会显示预览并发起审批，成功后支持一次 Unity Undo 撤销。连接中断且结果不明时，先请用户核对 Inspector。
- 编辑现有组件字段、UI 或场景对象时，优先使用对应的预览工具，再调用 `unity_apply_edit` 请求用户审批：
  - `unity_preview_set_field`：修改标量、枚举、`Color`（如 `#RRGGBB`/`#RRGGBBAA` 或 `r,g,b,a`）、`Vector2/3/4`、`Vector2Int/3Int`、`LayerMask`、嵌套结构体/数组元素（如 `buttons.Array.data[0]`、`buttons.Array.size`）或绑定/清空对象与资产引用（传 `object_ref`，同名场景物体优先用 `object_id` 或 `hierarchy_path` 精确绑定；未指定 `component` 时若字段期望组件类型如 `RectTransform`/`Image`/`Button` 会自动匹配该物体上唯一的兼容组件，指向贴图 `.png` 给 `Sprite` 字段赋值时也会自动匹配子资源）；同时修改同一场景或 Prefab 内多个对象/字段时，务必用 `changes=[{object_id, component_index, field, value/object_ref}, ...]` 合并为一次批量预览和审批（最多 32 项，支持一步 Undo），不要拆成十几次单独调用；
  - `unity_preview_transform`：修改 3D 对象的局部位置（`position`）、旋转（`euler`）和缩放（`scale`）；
  - `unity_preview_rect_transform`：修改 UI 对象 `RectTransform` 的 `anchored_position`、`size_delta`、`anchor_min`/`anchor_max`、`pivot`、`offset_min`/`offset_max`、旋转和缩放；
  - `unity_preview_object_meta`：修改对象名称（`name`）、`tag`、`layer`（支持层名或 0-31 索引）和 `is_static`（可选 `include_children`）；
  - `unity_preview_create_object` / `unity_preview_instantiate_prefab`：新建空物体或实例化 `Assets/...prefab`；
  - `unity_preview_set_active` / `unity_preview_reparent`：切换激活状态或更改父级；
  - `unity_preview_remove_component` / `unity_preview_delete_object`：移除组件或删除物体（支持一次 Undo 撤销）。
  - `unity_material`：查询 Shader/材质属性（`find_shader`/`get_shader_properties`/`info`，直接返回）以及预览创建材质球（`create`，支持 `lit`/`unlit` 简写按当前渲染管线自动匹配 URP/HDRP/Built-in）、修改材质属性（`set_property`）和分配到物体材质槽（`assign`），均走 `unity_apply_edit` 审批，无需临时写 `[MenuItem]` 脚本建材质。
  - `unity_prefab`：预览将场景物体保存为 Prefab 资产（`create`），或对场景 Prefab 实例执行 `apply`/`revert`/`unpack`，走 `unity_apply_edit` 审批。
  - `unity_ui_compose`：预览一键搭建 Canvas（`setup_canvas`）、Panel（`create_panel`）、Image（`create_image`）、Text/TMP（`create_text`）、Button（`create_button`），以及给 Button/Toggle 绑定持久化回调（`bind_event`），走 `unity_apply_edit` 审批并支持一次 Undo。
  - `unity_asset_import`：查询资产导入配置与子资源（`info`，直接返回），以及预览修改贴图导入设置（`set_texture`，如切 `Sprite`/像素单位/滤镜）、修改 3D 模型导入设置（`set_model`，如 FBX 缩放/轴向烘焙/碰撞体/材质模式）或安全移动重命名资产（`move`，自动保留 `.meta` 与 GUID 引用），写入操作走 `unity_apply_edit` 审批。
  - 场景 Prefab 实例只产生该实例的覆盖。
- **场景切换、保存与 Prefab Mode**：使用 `unity_scene`（需用户审批）切换/保存场景（`action="open"|"save"`；有未保存改动时默认拒绝切换，防止误丢）或直接进入/退出 Prefab Mode（`action="open_prefab"|"close_prefab"`）。编辑 Prefab 资源前可先用 `unity_scene(action="open_prefab", path=...)` 打开 Prefab Mode，再查询和修改对象。需要调用项目自定义的 `[MenuItem]` 编辑器命令时，使用 `unity_menu_item(menu_path=...)`（需用户审批）。
- **严禁覆盖用户的手工场景改动**：一旦用户说明自己已在 Unity 场景中手动调整了物体颜色、位置、旋转或删除了某些对象，**严禁**再执行全量重建或覆写整个场景的 `[MenuItem]` / Builder 脚本（以免把用户手工修改全覆盖回去）；必须先用 `unity_selection` / `unity_inspector` 核对当前场景实际状态，再对目标对象做精确增量修改。
- **临时批量 Editor 脚本规范**：常规材质、Prefab 和少量 UI 搭建优先直接使用 `unity_material`、`unity_prefab`、`unity_ui_compose` 等内置 MCP 工具；只有一次性批量生成或绑定几十上百个复杂对象、逐个调 MCP 效率过低时，才编写临时 `[MenuItem]` Editor 脚本。确需编写时，优先复用同一个临时工具脚本文件并收敛菜单入口，避免连续新建多个一次性脚本污染项目 `Tools/` 菜单；批量执行并验证通过后，主动询问用户是否清理该临时脚本（或按用户要求移除）。
- 沿用 GameDevHarness 的文件权限与工具审批。缺少工具时，完成可用的文件工作，并说明剩下哪一步需要编辑器。用户拒绝操作时，停在该操作并说明影响。

## 验证

1. 修改前用可用的 Console 查询记录相关已有错误。改完后等待 Unity 导入和编译结束，再查看新增错误及其文件和行号。
2. 按任务核对组件引用和序列化值，必要时运行相关的 Edit Mode 或 Play Mode 测试。只汇报实际观测到的结果。
3. Unity MCP 不可用时，明确区分「文件已修改」和「Unity 编译或场景行为仍待验证」，给出用户可在编辑器中执行的最短验证步骤。
4. 完成代码或场景改动后，GameDevHarness 会自动把改动摘要写入项目根目录的 `GameDevHarness_WorkLog.md`。最终回复请简洁说明：**核心实现思路、关键脚本/字段用途、挂在哪个对象上以及开发人员接手时需要注意的事项**，方便 Unity 团队直接阅读。
