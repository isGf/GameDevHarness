# HarnessWK

**HarnessWK** 是一个透明、可控的本地 **AI Agent 桌面工作台**，专为代码开发、个人助理与 **Unity 编辑器协同开发** 设计。

它不依赖黑盒 Agent 框架，而是从零构建极简清晰的事件循环、上下文管理、分级审批安全策略与结构化 Trace 追踪，让每一次工具调用、文件改动、Token 消耗与缓存命中率都一目了然。

---

## 核心特性

### 透明可控的 Agent 引擎
- **多模型轻量适配**：原生支持 **OpenAI / 兼容接口**（DeepSeek、Qwen、NewAPI、Ollama 等）、**Anthropic** 与 **Gemini**，支持按模型独立配置**思考强度（Reasoning Effort）**与**上下文预算（4k ～ 2M Token）**。
- **分级审批与 Diff 审阅**：读、写、命令执行严格隔离；文件修改（支持单次多处批量 `edit_file`）与命令执行支持预览差异后审批，并可在右侧「文件改动」面板随时回看历史 Diff。
- **断点恢复与防空转**：任务中断、达到预算或网络波动时自动保留断点，支持一键「从断点继续」；内置 429/502/503/HTTP/2 断流自动退避重试与只读死循环熔断器。
- **全链路可观测**：右侧「运行记录」按轮次展示技能、工具、审批、耗时与输出；「对话详情」内置**上下文窗口占用看板**、**一键压缩对话**与**缓存命中率趋势看板**。

### 顺手的桌面对话体验
- **独立 Agent 隔离**：每个自建 Agent 拥有独立的磁盘目录、默认模型、系统提示词、技能库（支持版本指纹检测与一键同步）、结构化长期记忆与独立 MCP 工具授权。
- **会话分支（Fork）**：支持整条会话分支或从任意历史回复处分叉，轻松试错或拆出独立支线，不污染主对话。
- **清爽对话流**：支持推理模型思考过程流式渲染、实时耗时状态条、连续只读/文件修改自动归组、运行中排队续发消息，并提供 `Graphite` / `Linen` / `Slate` 三套主题与可拖拽左右分栏。
- **通用 MCP 支持**：内置轻量 MCP 客户端（支持 STDIO 与 Streamable HTTP），无需第三方重型 SDK。

### 原生 Windows Unity 编辑器协同（内置 20 个 MCP 工具）
当会话工作目录为 Unity 项目根目录时，右侧自动激活专属 **「Unity 工具」** 面板：
- **实时状态与一键安装插件**：检测 Unity 版本、当前场景、编译/播放状态，支持安全无锁安装/就地升级 `Assets/HarnessWK/Editor/` 插件与一键触发 `AssetDatabase.Refresh()`。
- **0 Token 本地体检**：一键扫描场景/Prefab 的 **Missing Script 与断链引用**，以及按 `.meta` GUID **反查全项目资源引用**。
- **先预览后审批的场景编辑**：支持读取选中对象、层级搜索、Inspector 组件/Transform/包围盒查看、挂载脚本、修改标量/枚举/对象引用字段、调整 Transform、实例化 Prefab、切换显隐/父级、Play Mode 验证与 Scene/Game 视口截图（支持识图模型自动视觉核对）。
- **自动开发日志**：代码与场景改动自动摘要写入项目根目录的 `HarnessWK_WorkLog.md`。

---

## 快速开始

### 方式一：直接使用 Windows 独立包（推荐，免装 Python）
1. 从 [Releases](../../releases) 下载最新的 `HarnessWK-v*-win64.zip` 并完整解压到本地文件夹。
2. 双击运行 `HarnessWK.exe`（首次运行如遇 Windows SmartScreen 提示，点击「更多信息」→「仍要运行」）。
3. 点击左下角 **「设置 → 模型」** 配置 API 服务商、接口地址与密钥即可开始使用。
4. 后续升级直接覆盖程序文件夹即可，数据默认保存在 `%LOCALAPPDATA%\HarnessWK\.harnesswk`（在 `HarnessWK.exe` 同级新建 `.harnesswk` 空目录可切换为便携模式）。

### 方式二：从源码运行（Python 3.11+）
```bash
# 1. 创建并激活环境（conda 或 venv 均可）
pip install -e ".[dev]"

# 2. （可选）参考 .env.example 配置环境变量
# 3. 启动原生桌面窗口
harness-ui

# 或在浏览器中打开 Web 界面
harness-ui --browser

# 或启动终端 CLI 模式
harness
```

---

## Unity 项目接入建议

1. 在侧栏新建专属 Unity Agent，在「Agent 配置 → 默认提示词」写清项目目录与编码约定，开启 `unity-development` 技能。
2. 在会话顶部选择 Unity 项目根目录（包含 `Assets`、`Packages`、`ProjectSettings`）。
3. 打开右上角 **「Unity 工具」** → 点击 **「安装 Unity MCP」** → 切回 Unity 等待编译完成 → 点击 **「检测连接」**。
4. 建议在团队项目的 `.gitignore` 中排除本机插件与个人日志：
   ```gitignore
   Assets/HarnessWK/
   Assets/HarnessWK.meta
   HarnessWK_WorkLog.md
   ```

---

## 自行打包 Windows 独立版

安装构建依赖后，在项目根目录运行一键构建脚本（自动执行单元测试、PyInstaller 打包、冒烟测试并输出干净的 UTF-8 分发压缩包）：

```powershell
pip install -e ".[dev,build]"
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

产物位于 `dist\HarnessWK\HarnessWK.exe` 与 `dist\HarnessWK-v<version>-<date>-win64.zip`。更多构建说明见 [packaging/README.md](packaging/README.md)。

---

## 项目结构

```text
src/harness/
├── core/           # AgentLoop、ContextManager、多模型 Provider、统一事件协议
├── tools/          # 内置文件（支持批量 edit_file）与受控 Shell 工具
├── safety/         # 工作区沙箱与 read/write/exec 风险分级策略
├── mcp/            # 轻量 STDIO / Streamable HTTP MCP 客户端与 Unity Relay
├── observability/  # JSONL Trace 日志记录
└── desktop/        # FastAPI + WebSocket 桌面服务、pywebview 入口、前端 UI 与内置 Unity Editor 插件
packaging/          # Windows PyInstaller 打包脚本、图标与冒烟测试
tests/              # 单元测试与桌面 WebSocket / MCP 端到端测试
```

---

## 开源协议

本项目基于 [Apache License 2.0](LICENSE) 开源。
