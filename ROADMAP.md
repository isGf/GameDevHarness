# GameDevHarness 技术路线与架构说明 (Technical Roadmap)

**GameDevHarness**（原名 HarnessWK）是一个本地运行、透明可控的 **AI Agent 桌面工作台**，面向 **Unity 游戏开发、Blender 3D 建模资产流水线与日常代码工程**，以独立 Agent 角色隔离和预览审批机制为核心。

---

## 1. 设计原则

- **全链路透明**：每轮提示词、工具参数、文件 Diff、Token 消耗与 Prompt 缓存命中率均可追溯。
- **按 Agent 严格隔离**：每个自建 Agent 独立管理提示词、技能副本、MCP 授权、长期记忆和会话库，避免不同任务域的工具串台。
- **预览后审批**：代码写入、Shell 命令和 Unity 场景/资产修改均先生成预览再确认执行，场景改动支持 Unity `Ctrl+Z` 一步撤销。
- **零外部运行时依赖**：Windows 独立包开箱即用，Unity 编辑器通过本地 STDIO Relay + 命名管道（Named Pipe）直连，不依赖 Node.js 或 `uv`。

---

## 2. 整体架构

```text
+-------------------------------------------------------------------+
|                   桌面 UI 层（pywebview / Web / CLI）              |
|  - Desktop: pywebview 原生窗口 + FastAPI / WebSocket 前端          |
|  - CLI:     rich 交互式终端                                        |
+---------------------------------+---------------------------------+
                                  | 结构化事件流 (AgentEvent)
                                  v
+-------------------------------------------------------------------+
|                     核心引擎层 (src/harness/core)                  |
|  - AgentLoop:      模型调用 → 工具执行 → 审批 → 断点恢复闭环        |
|  - ContextManager: 上下文预算管理、增量裁剪、自动压缩与落盘 spill   |
|  - ModelProvider:  OpenAI 兼容 / Anthropic / Gemini + 动态思考强度 |
+-----------------+-------------------------------+-----------------+
                  |                               |
                  v                               v
+---------------------------------+   +-----------------------------+
| 工具、MCP 与安全层               |   | 可观测性与工程记录           |
| - fs (批量 edit_file) / shell   |   | - TraceLogger (JSONL)       |
| - STDIO / Streamable HTTP MCP   |   | - 文件 Diff 审阅 / 缓存看板  |
| - Unity Named Pipe Relay + UPM  |   | - GameDevHarness_WorkLog.md |
+---------------------------------+   +-----------------------------+
```

---

## 3. 分阶段演进

### Phase 1：核心底座与桌面工作台（已完成）
- [x] **统一事件循环与多模型适配**：OpenAI 兼容、Anthropic、Gemini，对话内按模型动态切换思考强度（自动降级兜底）。
- [x] **独立 Agent 与技能池**：独立提示词、技能副本（支持检测更新和一键同步）、长期记忆（增删改查 + 相关性检索）、独立 MCP 授权与运行权限。
- [x] **长对话与容错**：任务断点恢复、排队续发、会话分支（Fork）、手动与 95% 自动压缩（剥离冗余大体积图片）、429/502/断流退避重试、只读死循环熔断。
- [x] **视觉与文件交互**：内联发图（`show_image`）、保存聊天附件到工作区（`save_attachment`）、大图灯箱缩放与原文件定位、文件改动 Diff 审阅、TTFT / TPS / 缓存命中率看板。
- [x] **Windows 独立包与一键更新**：PyInstaller 免 Python 独立版、GitHub Releases 一键下载校验重启更新、自动无损迁移旧数据目录（`.harnesswk` → `.gamedevharness`）。

### Phase 2：Windows Unity 编辑器深度协同（已完成）
- [x] **嵌入式 UPM 插件包**：安装到 `Packages/com.gamedevharness.unity/`（独立 `.asmdef` 程序集，业务脚本报错时仍可读取 Console 并自动迁移清理旧目录）。
- [x] **31 个内置 Unity MCP 工具**：覆盖项目环境、资产检索与导入设置（`TextureImporter`/`ModelImporter` + 安全移动）、Console 增量拉取与清空、Hierarchy 折叠检索、Inspector 嵌套/数组展开、程序化选中与视口聚焦、场景/Prefab Mode 管理、组件挂载与丰富字段批量编辑（`Color`/`Vector`/`LayerMask`/数组/精确 `object_id` 引用）、材质与 Shader、Prefab 覆盖管理、uGUI/TMP 组合搭建与事件绑定、Play Mode、Test Runner、`[MenuItem]` 与多视角/子窗口截图。
- [x] **0 Token 本地体检与自动日志**：丢失脚本/断链扫描、`.meta` GUID 引用反查、`GameDevHarness_WorkLog.md` 自动维护。

### Phase 3：Blender 3D 建模协作与多 DCC 扩展（MVP 已完成）
- [x] **Unity + Blender 并存协作架构**：右侧工具面板与顶部状态胶囊支持 Unity 与 Blender 同台并存；单个 Agent 可同时授权 Unity MCP + Blender MCP，也可使用「Blender 建模助手」模板独立建模。
- [x] **Blender 建模协作 MVP**：自包含 Blender 4.2–5.2+ Add-on（一键自动扫描/安装/启用）+ 本地 TCP 桥接 + STDIO MCP Relay，提供 11 个高内聚工具（场景与对象检查、0 Token 网格健康体检、带 `Ctrl+Z` Undo 快照的参数化 `bpy` 脚本执行、一键缩放/法线/底部原点/Smart UV 规范化修复、Principled PBR 材质与贴图节点装配、2×2 四视角 Eevee 视觉自检闭环、Unity 坐标系 FBX/GLB 导出与资产导入）。
- [x] **Unity + Blender 跨工具资产流水线**：Blender 建模/修模并直接导出至 Unity 工作区 `Assets/` 目录，配合 `unity_refresh` / `unity_asset_import` / `unity_material` 无缝入场。
- [ ] **进阶 3D 流水线扩展（后续）**：绑定/权重/动画片段导出、高模烘焙贴图（Normal / AO）与场景级多物件布局预设。

### 长期演进待办
- [ ] **文件改动安全回退**：撤销某次 Agent 改动时保留用户后续手动修改。
- [ ] **更强运行隔离与自动化**：操作系统级 Shell 目录隔离、多 Agent 协同编排与定时任务。
