# HarnessWK 实测踩坑与架构演进记录 (Lessons Learned)

这份文档记录我们在真实场景（尤其是 Unity 编辑器开发闭环）中踩过的坑、量化现象以及对应的工程解法，方便后续迭代和协作者避坑。

---

## 1. 场景层级 DFS 全树分页导致的 Token 爆炸（2026-12-07）

### 现象
在包含复杂 FBX 模型（`IO-360活塞发动机.fbx`，约 1,300+ 子零件节点）的 Unity 场景中，Agent 刚刚在根层级新建了 `HarnessSpinTest [3]`，随后试图查询它的 `object_id`。
- 旧版 `unity_hierarchy` 采用深度优先遍历（DFS）+ 每页 12 条 + 无过滤/无总数。
- 因为发动机节点排在 `HarnessSpinTest` 前面，Agent 为了跨过 1,300 个螺丝零件，被迫在上下文里手动画风般地二分猜 `offset`（`120 → 300 → 336 → 500 → 1000 → 2000 → 4000 → 1500 → 1250 → 1340`）。
- **代价**：单次查找白白多跑了 **10 轮 LLM 调用**，整轮任务消耗高达 **299,144 Token**（其中约 25 万 Token 纯属无意义翻页）。

### 根因
把“面向人类逐页浏览的底层遍历接口”直接暴露给 LLM，缺少 **层级折叠（只看当前层）** 和 **按名称/路径搜索** 两种 Agent 最常用的检索原语。

### 解法
1. `unity_hierarchy` 默认返回**根级直接子物体**（`direct_children=true`），并在每个节点附带 `child_count`，避免大子树堵死根级视角。
2. 新增 `parent_id`（按需展开单个父节点的直接子物体）和 `name_contains`（不区分大小写全树关键词搜索），并返回 `total_count`。
3. 同一场景定位从 **10+ 轮 / ~25 万 Token** 降为 **1 轮 / 1 次调用**。

---

## 2. 写工具过度限制“必须用户手动选中”，反向逼迫 Agent 手改 `.unity` YAML（2026-12-07）

### 现象
用户要求“不用我在 Unity 里点选，直接给 `IO-360活塞发动机` 挂上 `AutoSpinner.cs`”。
- Agent 明明已经拿到了目标的 `object_id`，但旧版 `unity_preview_add_component` 只接受 `selection`（必须用户在 Unity 里选中），且 `HarnessSceneEdit.ValidateTarget` 还拒绝了场景中的 Prefab 实例（`.fbx` 实例）。
- 被工具接口卡死后，Agent 绕过 Unity MCP，直接用 `edit_file` **手工修改了 `SampleScene.unity` 原始 YAML**。由于当前 Agent 开启了写入自动批准，改动直接落盘，导致 Unity 编辑器内存中的场景与磁盘不同步（需要手动 Reload，极易引发场景损坏）。

### 根因
1. **能力缺口会诱发 Agent 走危险旁路**：当合规工具能力残缺（有 ID 却不能操作）而底层文件写入工具开放时，强推理模型往往会“聪明地”绕道直接改序列化文件。
2. 工具接口不统一：`unity_preview_set_field` / `unity_preview_move_object` 支持 `object_id`，唯独 `unity_preview_add_component` 强绑定 `selection`。

### 解法
1. `unity_preview_add_component` 同时保留 `selection`（支持“给当前选中物体挂载”）并新增 **`scope + path + object_id`** 定位模式（无需用户手动点选）。
2. `HarnessSceneEdit` 放开对**场景中 Prefab 实例**的组件挂载支持，预览卡片明确标注 `Scope: Scene Prefab Instance (override on this instance only)`，走 Unity 原生 `Undo.AddComponent` + `RecordPrefabInstancePropertyModifications`。
3. 在 `unity-development` 技能与系统提示中明确禁止在 Unity 打开时用 `edit_file` / `write_file` 手改 `.unity` / `.prefab` YAML。

---

## 3. 可观测性与元数据归因的小陷阱（2026-12-07）

### 现象
1. **Trace 面板「加载技能」为空**：`trace_review` 只读取了用户手动附加的 `run_start.skills`，漏掉了模型在运行中通过 `read_agent_skill` 动态加载的技能。
2. **首轮记忆来源会话名为空**：新会话第 1 轮触发 `remember_agent_note` 时，会话尚未落盘生成标题，导致 `entries.json` 里的 `session_title` 为空字符串。
3. **WebView2 静态资源缓存**：桌面端未给 `/` 和 `/static/*` 设置 `Cache-Control: no-store`，导致更新前端代码后容易命中旧缓存。

### 解法
- `trace_review.py` 聚合时自动合并 `read_agent_skill` 调用过的技能名。
- `build_session_loop` 传入当前会话标题或首条用户消息摘要作为 `session_title` 兜底。
- FastAPI 托管前端路由统一附加 `Cache-Control: no-store`。

---

## 4. 升级内置 Unity 插件后触发 SHA-256 安全拦截（2026-12-07）

### 现象
更新 `src/harness/desktop/unity_plugin/Editor/*.cs` 后，在已有 Unity 项目点击「安装 Unity MCP」报错：`Assets/HarnessWK/Editor 已存在，其中的插件文件与内置版本不同或不完整`。

### 根因
`unity_project.py` 为防覆盖用户手改的 C# 脚本，只允许自动覆盖 `SHIPPED_SCRIPT_HASHES` 中登记过的历史官方版本 SHA-256。升级插件脚本后必须把**上一版本的规范化（LF）SHA-256** 追加到 `SHIPPED_SCRIPT_HASHES`。

### 解法
将升级前的 `HarnessEditorCommands.cs`、`HarnessEditorOperations.cs`、`HarnessSceneEdit.cs` 的 LF SHA-256 登记到 `SHIPPED_SCRIPT_HASHES`，即可无痛原地升级。
