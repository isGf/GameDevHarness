# GameDevHarness

**简体中文** | [English](README.en.md)

GameDevHarness（原名 HarnessWK）是一个本地运行的 AI Agent 桌面工作台，搭配 Unity 编辑器与 Blender 4.2–5.2+ LTS 使用，主要面向游戏开发、3D 资产建模流水线、多角色隔离与日常代码工程。

写这个工具的初衷很直接：把模型请求、工具调用、文件修改和上下文消耗都摊在明面上。改代码前能看 Diff，调 Unity 改场景前能看改动预览并点确认，跑久了或出错时也能回查每一轮到底发了什么、花了多少 Token、缓存有没有命中。它专注桌面端 Agent 编排和编辑器联动，不负责 IDE 内的行内代码补全或断点调试；适合已有 API 渠道、公司中转或本地模型，希望把上下文预算、提示词和审批权限握在自己手里的开发者。

### 实录演示视频（B 站）

> 空工程起步，同时控制 **Blender 5.2 + Unity** 18 分钟全自动完成化学滴液变色实验（建模、四视角自检、场景交互与中文化）实录复盘：[点击观看 B 站视频](https://www.bilibili.com/video/BV15WSszqEof/)

[![Blender + Unity 实时联动 18 分钟实录（点击跳转 B 站观看）](docs/images/demo-video-cover.jpg)](https://www.bilibili.com/video/BV15WSszqEof/)

![GameDevHarness 主界面、对话内联多图与用量缓存看板](docs/images/workbench-overview.png)

---

## 设计思路

常见以「项目」为中心的 AI 工作台（如 Codex、WorkBuddy、Qoder 等），通常会把已安装的 Skill 和 MCP 放在全局共享。但 Skill 本身依赖头部描述做渐进式加载，不同领域的工具装多了，很容易互相串台。

举个实际遇到的例子：
> 手头有两个文件夹，一个是「写作」，一个是「开发」。之前为了写文章装了一个“去 AI 味”的 Skill，描述写着“用清晰、通俗、人性化的方式输出内容”。后来切到「开发」目录，只是问了一句“这段代码我看不懂，能不能用通俗易懂的方式讲一下”，模型就很可能把写作的 Skill 误加载进来。

GameDevHarness 的设计参考了 QwenPaw 以 **Agent 为出发点** 的思路：
- **Agent 是人**：每个自建 Agent 代表一个具体角色（如“Unity 开发”“Blender 资产”“写作助手”），独立管理自己的系统提示词、Skill 副本、MCP 工具授权和长期记忆，互不干扰。
- **文件夹是工地**：项目目录本身只承载代码、资产状态和工作记录（如 `GameDevHarness_WorkLog.md`）。

使用过程就是**指派某个人去某个工地干活**——切到开发 Agent 进代码仓库，它只会带着开发的工具和技能工作，不会把写作或其他角色的 Skill 混进来。

![自建 Agent 独立勾选 Unity（31）与 Blender（11）MCP 工具](docs/images/agent-mcp-config.png)

同样的隔离思路也用在了 Unity 连接方式上：内置 Unity MCP 采用 **STDIO 中继 + 按项目路径哈希绑定的 Windows 命名管道（Named Pipe）**，Unity 侧直接基于 .NET 原生 `NamedPipeServerStream` 运行。
- **不占端口、多开不串台**：同时打开多个 Unity 工程时，每个项目各自绑定独立管道，不用手动配端口号，也不会把项目 A 的修改误发到项目 B。
- **零外部运行时依赖**：不需要额外安装 Node.js、uv 或常驻桥接服务，内置插件以独立 UPM 包安装在 `Packages/com.gamedevharness.unity/` 编译即可通信，外部共享服务则依然可以通过 Streamable HTTP MCP 接入。

---

## 主要功能

### 桌面端与 Agent 引擎
- **多模型渠道**：支持 OpenAI 兼容接口（DeepSeek、Qwen、NewAPI、Ollama 等）、Anthropic 和 Gemini。可在对话底部模型卡片内随时按模型动态切换思考强度（并自动降级兜底），每个模型支持单独配置上下文预算（4k ～ 2M）。
- **独立 Agent**：每个自建 Agent 有独立的数据目录、默认模型、系统提示词、技能副本（支持检测更新和同步）、长期记忆和权限配置。
- **权限隔离与 Diff 审阅**：读文件、写文件、Shell 命令分开管控；内置 `edit_file` 支持单次多处修改，改前弹窗审批，改后可在右侧「文件改动」里随时回看历史 Diff。
- **长对话与容错**：支持推理过程折叠流式渲染、连续只读/改文件步骤自动归组、消息时间戳、对话流内联发图（内置 `show_image` 与合并多图网格灯箱）、保存聊天附件到工作区（`save_attachment`）、运行中排队续发与 **立即纠偏（Steering）**、撤回消息并放回输入框重编辑、从任意历史回复创建分支（Fork）、手动与智能自动压缩对话（上限 200k Token 保护防雪球）、中断后断点继续、实时上下文窗口刷新，以及 429/502/断流自动重试和只读死循环熔断。
- **运行记录与用量看板**：右侧「运行记录」按轮展示工具参数与输出；「对话详情」查看上下文窗口占用和缓存命中率变化。
- **通用 MCP 客户端**：支持 STDIO 和 Streamable HTTP 两种外部 MCP 服务，按 Agent 单独勾选授权工具。

### Unity 编辑器联动（Windows，内置 31 个 MCP 工具）
当会话工作目录设为 Unity 项目根目录时，顶栏会自动出现 **Unity 状态胶囊**（点击展开右侧「Unity 工具」面板）：
- **独立嵌入式包（不污染 `Assets/`）**：插件以独立 `.asmdef` 程序集安装在 `Packages/com.gamedevharness.unity/`，与业务代码 `Assembly-CSharp` 编译隔离——即使业务脚本报错，插件仍能保持连接并读取 Console 报错（旧版 `Packages/com.harnesswk.unity/` 或 `Assets/HarnessWK/Editor/` 点击「更新 Unity MCP」会自动迁移清理）。
- **状态与刷新**：查看 Unity 版本、当前场景、编译/播放状态，支持一键触发 `AssetDatabase.Refresh()`。
- **本地体检（不消耗模型 Token）**：扫描场景或 Prefab 中的 Missing Script 与断链引用；按 `.meta` GUID 反查任意资产在项目里的引用位置。
- **先预览后审批的编辑器操作**：读取项目环境信息（Tags/Layers/渲染管线/Build Settings）、AssetDatabase 检索资产、Console（支持清空）、层级树、Inspector（含 `RectTransform` 与 Tag/Layer）；支持程序化选中对象并聚焦 Scene View / 刷新 Inspector、切换/保存场景与进出 Prefab Mode；挂载自定义脚本或内置组件、材质与 Shader 查改分配、Prefab 保存/应用/还原/解包、uGUI/TMP 组合搭建与按钮事件绑定、改字段/Transform/RectTransform/名称 Tag Layer、进出 Play Mode、运行 EditMode/PlayMode 单元测试、执行 `[MenuItem]` 菜单命令，以及截取 Scene / Game / 编辑器 / 子窗口 / 3D 四视角拼图画面。所有场景编辑类操作都会先生成预览，审批通过后再执行，并支持 Unity `Ctrl+Z` 一步撤销。
- **自动开发日志**：代码或场景改动完成后，自动将变更摘要写入项目根目录的 `GameDevHarness_WorkLog.md`。

#### 内置 31 个 Unity MCP 工具清单

| 分类 | 工具名 | 审批方式 | 说明 |
| --- | --- | --- | --- |
| 查询与定位 | `unity_selection` | 自动放行 | 读取当前 Unity 选中对象（支持单选、多选及 Project 资产）与层级路径 |
| 查询与定位 | `unity_select_object` | 自动放行 | 按对象 ID、名称或资源路径选中对象/资产，自动刷新 Inspector，可选 Scene View 聚焦（F）与 Ping 高亮 |
| 查询与定位 | `unity_project_info` | 自动放行 | 读取 Unity 版本、Build Target、渲染管线（Built-in/URP/HDRP）、已加载场景、Build Settings、Tags 与 Layers |
| 查询与定位 | `unity_find_assets` | 自动放行 | 通过 `AssetDatabase` 按类型/关键词搜索项目资产（如 `t:Prefab`、`t:Material`、`t:Scene`） |
| 查询与定位 | `unity_console` | 自动放行 | 读取 Console 日志与编译状态（支持游标增量拉取与 `clear=true` 清空日志） |
| 查询与定位 | `unity_hierarchy` | 自动放行 | 查询已加载场景或 Prefab 层级（支持父级展开与关键词搜索） |
| 查询与定位 | `unity_inspector` | 自动放行 | 查看组件、局部/世界 Transform、UI `RectTransform`、Tag/Layer/Static、激活状态、渲染包围盒及序列化字段 |
| 查询与定位 | `unity_audit_missing` | 自动放行 | 扫描场景或 Prefab 中的 Missing Script 与断链引用 |
| 查询与定位 | `unity_find_references` | 自动放行 | 按 `.meta` GUID 反查资产在全项目中的引用位置 |
| 查询与定位 | `unity_capture_view` | 自动放行 | 截取 Scene / Game（含 Overlay UI）/ 编辑器主窗 / 任意已打开子窗口 / 离屏相机 / 3D 四视角拼图（`multi_angle`），并自动在对话流展示 |
| 编译与运行 | `unity_refresh` | 自动放行 | 触发 `AssetDatabase.Refresh()`，默认等待导入/编译与 Domain Reload 完成并一并返回最新编译错误列表 |
| 编译与运行 | `unity_scene` | 逐次审批 | 列出/切换/保存场景（默认拦截未保存脏改动防丢失），以及直接打开或退出 Prefab Mode |
| 编译与运行 | `unity_playmode` | 逐次审批 | 查询、进入或退出 Play Mode，便于捕获运行时报错 |
| 编译与运行 | `unity_run_tests` | 逐次审批 | 运行或查询 Unity Test Runner 的 EditMode / PlayMode 单元测试（支持按过滤词筛选并返回失败堆栈） |
| 编译与运行 | `unity_menu_item` | 逐次审批 | 执行 Unity 编辑器菜单命令（支持项目自定义 `[MenuItem]`，自动拦截退出/删除等高危菜单） |
| 领域组合工具 | `unity_material` | 查询自动 / 写入预览 | 查 Shader 与材质属性（`find_shader`/`get_shader_properties`/`info`），以及预览创建材质球、改属性、分配到材质槽（`create`/`set_property`/`assign`） |
| 领域组合工具 | `unity_prefab` | 仅预览 | 预览将场景物体保存为 Prefab（`create`），或对实例执行应用覆盖/还原/解包（`apply`/`revert`/`unpack`） |
| 领域组合工具 | `unity_ui_compose` | 仅预览 | 预览一键创建 Canvas / Panel / Image / Text(TMP) / Button 及绑定持久化 UI 事件（`bind_event`） |
| 领域组合工具 | `unity_asset_import` | 查询自动 / 写入预览 | 查看资产 GUID/子资源/导入器参数（`info`），以及预览修改贴图导入设置（`set_texture`）、模型导入设置（`set_model`）与安全移动重命名资产（`move`，自动保留 `.meta`） |
| 场景编辑预览 | `unity_preview_add_component` | 仅预览 | 预览给选中对象或指定 `object_id` 挂载自定义 MonoBehaviour 脚本或 Unity 内置组件（如 `BoxCollider`、`CanvasGroup`、`AudioSource` 等）并绑定引用 |
| 场景编辑预览 | `unity_preview_set_field` | 仅预览 | 预览修改标量、枚举、`Color`、`Vector2/3/4`、`LayerMask`、嵌套结构体/数组元素或 `ObjectReference` 引用（支持 `object_id`/`hierarchy_path` 精确绑定、Sprite 子资源匹配及 `changes` 批量修改最多 32 处） |
| 场景编辑预览 | `unity_preview_transform` | 仅预览 | 预览同时或分别修改 3D 对象局部位置、欧拉角旋转和缩放 |
| 场景编辑预览 | `unity_preview_rect_transform` | 仅预览 | 预览修改 UI `RectTransform` 的锚点、位置、尺寸、Pivot、Offset 及旋转缩放 |
| 场景编辑预览 | `unity_preview_object_meta` | 仅预览 | 预览修改 GameObject 的名称、Tag、Layer（可选含子物体）和 Static 标记 |
| 场景编辑预览 | `unity_preview_create_object` | 仅预览 | 预览在场景或指定父级下新建空 GameObject |
| 场景编辑预览 | `unity_preview_instantiate_prefab` | 仅预览 | 预览将 `Assets/...prefab` 实例化到场景或 Prefab Mode |
| 场景编辑预览 | `unity_preview_set_active` | 仅预览 | 预览切换 GameObject 启用/禁用状态 |
| 场景编辑预览 | `unity_preview_reparent` | 仅预览 | 预览更改对象父级（可控制 `world_position_stays`） |
| 场景编辑预览 | `unity_preview_remove_component` | 仅预览 | 预览移除指定组件（自动保护 Transform / RectTransform） |
| 场景编辑预览 | `unity_preview_delete_object` | 仅预览 | 预览删除场景或 Prefab Mode 中的对象及其子物体 |
| 场景编辑执行 | `unity_apply_edit` | 逐次审批 | 提交上述预览的 `preview_id`，确认审批后执行改动（支持 `Ctrl+Z` 撤销） |

### Blender 3D 建模联动（Blender 4.2–5.2+ LTS，内置 11 个 MCP 工具）
支持新建 **「Blender 建模助手」** 独立 Agent，也可以在任意 Agent（包括 `UnityAgent`）中同时勾选 **Unity MCP + Blender MCP** 打通「Blender 建模 → 导出 FBX/GLB → Unity 刷新入场」全链路：
- **一键扫描、安装与启动**：自动识别本机 Blender 安装路径，一键复制并后台启用 Add-on，面板内支持 **一键启动 Blender** 与 0 Token 网格健康体检。
- **2×2 四视角视觉自检**：`blender_capture_view(view="multi_angle")` 自动架设棚拍灯光与四视角相机渲染并拼接为 2×2 标注图，在对话内联展示并附带给识图模型自检。
- **11 个高内聚工具**：`blender_scene_info`（场景对象与米制尺寸）、`blender_inspect_object`（变换/包围盒/修改器/UV/材质）、`blender_audit_mesh`（缩放/法线/非流形/UV/面数体检）、`blender_run_python`（带 `Ctrl+Z` Undo 快照的参数化 `bpy`/`bmesh` 建模脚本）、`blender_fix_mesh`（一键应用变换/重算法线/底部中心原点/Smart UV/减面/三角化）、`blender_material`（Principled PBR 与贴图节点装配）、`blender_capture_view`（四视角/相机/视口渲染）、`blender_import_asset`（导入 FBX/GLB/OBJ/USD）、`blender_export_unity`（Unity 坐标系 FBX/GLB 导出）、`blender_select_object` 与 `blender_file`。

### 界面预览

**内置角色模板（空白 Agent / Unity 开发助手 / Blender 建模助手）**

![新建 Agent 角色模板](docs/images/new-agent-templates.png)

**Unity 视口截图全屏灯箱核对**

![Unity Game View 全屏灯箱预览](docs/images/unity-capture-lightbox.png)

---

## 快速开始

### 方式一：使用 Windows 独立包（免装 Python）
1. 从 [Releases](https://github.com/isGf/GameDevHarness/releases) 下载最新的 `GameDevHarness-v*-win64.zip` 并完整解压到本地目录。
2. 双击 `GameDevHarness.exe` 启动（首次运行如遇 Windows SmartScreen 拦截，点「更多信息」→「仍要运行」）。
3. 点击左下角 **「设置 → 模型」**：
   - 选择服务商，填好接口地址和 API Key（也支持填环境变量名）；
   - 点 **「获取模型列表」** 勾选添加（如果渠道不支持拉取列表，直接手动输入模型 ID 点「添加」）；
   - 选中模型点 **「测试连通性」**，如需传图或让模型看 Unity 视口截图，再点一次 **「测试识图」**；
   - 按需设置上下文预算，点 **「保存并应用」**（思考强度可在对话底部模型卡片内随时按模型切换）。
4. 后续可在 **「设置 → 关于」** 一键检查并从 GitHub Releases 自动下载更新（也支持手动覆盖程序文件夹）。新安装默认把数据存放在 `%LOCALAPPDATA%\GameDevHarness\.gamedevharness`；如果本机已有旧版 HarnessWK 数据（`%LOCALAPPDATA%\HarnessWK\.harnesswk`），启动后会自动迁移，历史记录与配置完整保留（如需便携模式，在 `GameDevHarness.exe` 同级新建一个空的 `.gamedevharness` 文件夹即可）。

### 方式二：从源码运行（Python 3.11+）
```bash
# 创建并激活虚拟环境（conda / venv 均可）
pip install -e ".[dev]"

# 启动原生桌面窗口
harness-ui

# 或在浏览器打开
harness-ui --browser

# 或启动终端 CLI 模式
harness
```

---

## 首次接入 Unity 项目（完整步骤）

以下为从零开始把一个 Unity 项目接入 GameDevHarness 的完整流程（目前支持 Windows）：

1. **配置好模型**
   先在左下角 **「设置 → 模型」** 配好渠道并保存。如果打算用视口截图功能（`unity_capture_view`）让模型自己核对画面，记得对该模型点一次 **「测试识图」** 并保存。

2. **新建并切换到 Unity Agent（推荐用内置模板）**
   在左侧顶部点 **「+ 新建」**，模板选择 **「Unity 开发助手」**，确认名称和存放目录后点 **「创建」**。
   这一步会自动装好 `unity-development` 技能，并帮你注册且预授权本机 `Unity Editor（本机）` 的 31 个 MCP 工具（所有场景写入仍需先预览再审批）。
   > 内置的 `默认 Agent` 仅用于基础对话和普通文件操作，不支持挂载 MCP 工具；调用 Unity MCP 必须使用自建 Agent。

3. **按需微调提示词与权限（可选）**
   点左侧当前 Agent 下拉框右侧的齿轮图标打开 **「Agent 配置」**：
   - **默认提示词**：可补充项目脚本目录、命名习惯、注释语言等约定；
   - **MCP**：如果想收紧权限（例如只保留只读工具），可在这里手动取消勾选后保存；
   - **运行权限**：按习惯设置文件读写和 Shell 权限（Unity 场景修改和 Play Mode 本身始终逐次审批，不受文件自动写入影响）。

4. **选择 Unity 项目根目录**
   在对话顶部点 **「选择工作目录」**，选择 Unity 项目根目录（即同时包含 `Assets`、`Packages`、`ProjectSettings` 的文件夹）并应用。识别成功后，右上角选项卡栏会出现 **「Unity」**。

5. **安装 Unity 编辑器插件到项目**
   点击右上角 **「Unity」** 选项卡 → 点 **「安装 Unity MCP」**，将独立的嵌入式编辑器包安装到 Unity 项目的 `Packages/com.gamedevharness.unity/` 目录（不污染 `Assets/`；如果你前面创建的是「空白 Agent」，这一步也会顺带替你注册本机 Unity MCP 连接并授权全部 31 个工具）。

6. **切回 Unity 编译并检测连接**
   用 Unity Editor 打开同一个项目，切到 Unity 窗口等待它导入并编译插件包（独立 `.asmdef` 程序集与业务脚本隔离）。再回到 GameDevHarness，在 **「Unity」** 选项卡点 **「检测连接」**，顶部状态变为 **「Unity 已连接」** 即可开始协作。

7. **插件更新与团队 `.gitignore`**
   后续升级 GameDevHarness 后，如果插件有新版，右上角 **「Unity」** 选项卡会显示更新提示，点 **「更新 Unity MCP」** 即可自动同步更新（旧版位于 `Packages/com.harnesswk.unity/` 或 `Assets/HarnessWK/Editor/` 的工程也会自动迁移到 `Packages/com.gamedevharness.unity/` 并清理旧目录）。团队协作建议把插件包和个人开发日志加入 `.gitignore`：
   ```gitignore
   Packages/com.gamedevharness.unity/
   GameDevHarness_WorkLog.md
   ```

---

## 目录结构

```text
src/harness/
├── core/           # 事件循环、上下文管理、多模型 Provider、消息与事件协议
├── tools/          # 文件读写（支持批量 edit_file）与受控 Shell 工具
├── safety/         # 工作区路径校验与 read/write/exec 权限策略
├── mcp/            # STDIO / Streamable HTTP MCP 客户端与 Unity Named Pipe Relay
├── observability/  # JSONL Trace 日志记录
└── desktop/        # FastAPI + WebSocket 服务、pywebview 入口、前端界面与 Unity Editor 插件
packaging/          # Windows PyInstaller 构建脚本、图标与冒烟测试
tests/              # 单元测试与桌面端 / MCP 端到端测试
```

---

## 开源协议

基于 [Apache License 2.0](LICENSE) 开源。
