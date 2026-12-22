# GameDevHarness 实测踩坑与架构演进记录 (Lessons Learned)

这份文档记录我们在真实开发与打包发布（尤其是 Unity 编辑器闭环与 Windows 独立包升级）中踩过的坑、量化现象和对应工程解法，方便后续迭代避坑。

---

## 1. 场景层级 DFS 全树分页导致的 Token 爆炸（2026-12-07）

### 现象
在包含复杂 FBX 模型（约 1,300+ 子零件节点）的 Unity 场景中，旧版 `unity_hierarchy` 采用深度优先遍历（DFS）+ 每页 12 条 + 无过滤/无总数。Agent 为了定位新建的根级对象，被迫在上下文里反复二分猜 `offset`，单次查找多跑了 10 轮调用，消耗近 30 万 Token。

### 解法
1. `unity_hierarchy` 默认返回**根级直接子物体**（`direct_children=true`）并附带 `child_count`；
2. 新增 `parent_id`（按需展开单个父节点）和 `name_contains`（不区分大小写全树搜索），并返回 `total_count`；
3. 同场景定位从 10+ 轮降为 1 次调用。

---

## 2. 写工具过度限制“必须手动选中”，反向逼迫 Agent 手改 `.unity` YAML（2026-12-07）

### 现象
旧版 `unity_preview_add_component` 只接受 `selection`（必须用户在 Unity 手动点选）且拒绝场景中的 Prefab 实例。被接口卡死后，强推理模型直接绕过 Unity MCP，用 `edit_file` 手改了 `.unity` YAML，导致编辑器内存与磁盘不同步。

### 解法
1. `unity_preview_add_component` 同时支持 `selection` 与 `scope + path + object_id` 两种定位模式，并放开对场景中 Prefab 实例的覆盖支持；
2. 随后把 `ResolveReference` 扩展为支持 `object_id` 和 `hierarchy_path`，并给 `unity_preview_set_field` 补齐 `Color`/`Vector`/`LayerMask`/数组与批量 `changes`，消除绕路动机；
3. 在 `unity-development` 技能中明令禁止在 Unity 打开时用文件工具直接手改 `.unity` / `.prefab` YAML。

---

## 3. 可观测性与静态资源缓存陷阱（2026-12-07）

### 现象
1. Trace 面板漏掉了模型动态调用 `read_agent_skill` 加载的技能；
2. 首轮记忆记录时会话尚未生成标题导致来源会话名为空；
3. WebView2 命中了旧版静态前端资源缓存。

### 解法
- `trace_review.py` 聚合动态读取的技能名；
- `build_session_loop` 传入首条消息摘要兜底；
- FastAPI 托管前端路由统一附加 `Cache-Control: no-store`。

---

## 4. 升级内置 Unity 插件后触发 SHA-256 安全拦截（2026-12-07）

### 现象
更新 `src/harness/desktop/unity_plugin/Editor/*.cs` 后，在已有项目点「更新 Unity MCP」触发冲突拦截。

### 根因与规范
`unity_project.py` 为防覆盖用户手改的 C# 脚本，只允许自动覆盖 `SHIPPED_SCRIPT_HASHES` 中登记过的官方版本 LF 规范化 SHA-256。每次改动插件脚本前，必须先把上一正式版的 SHA-256 登记到 `SHIPPED_SCRIPT_HASHES`；废弃文件则加入 `OBSOLETE_PACKAGE_FILES` 以便升级时安全清理。

---

## 5. PyInstaller 无控制台模式抢先创建 `desktop.log` 阻断旧数据迁移（2026-12-21）

### 现象
`v0.2.0` 从 `HarnessWK` 更名为 `GameDevHarness` 后，老用户首次双击 `GameDevHarness.exe` 弹窗报错：`FileExistsError: Both ...\.harnesswk and ...\.gamedevharness exist`。

### 根因
在 PyInstaller `console=False` 模式下 `sys.stdout` 为 `None`，`app.py` 在调用 `create_app()` 之前先执行了 `_configure_windowed_streams()`，提前创建了 `.gamedevharness\desktop.log`；随后 `data_directory()` 尝试把 `.harnesswk` 原子重命名为 `.gamedevharness` 时，因目标目录已存在且没有 `sessions.sqlite3` 直接抛错。而在 `pytest` 中 `sys.stdout` 非空，因此早期单测未覆盖该路径。

### 解法
1. `_configure_windowed_streams()` 改为先调用 `data_directory(workspace_root)` 完成目录迁移，再打开 `desktop.log`；
2. `storage.py` 增加自愈逻辑：当目标目录仅包含孤立的 `desktop.log` 而无数据库时，自动合并日志并清理空目录后完成重命名；
3. 新增模拟 `sys.stdout = None, sys.stderr = None` 冻结无控制台升级与自愈的单元测试。
