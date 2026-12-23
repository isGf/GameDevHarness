---
name: blender-modeling
description: Blender 3D 建模、PBR 材质制作、网格规范体检与 Unity FBX/GLB 资产导出。用于创建硬表面/道具/场景美术资产、修整外部 3D 模型并无缝导出到 Unity 工程。
---

# Blender 3D 建模与 Unity 资产流水线

## 核心原则

1. **真实物理尺寸（米制）**：Blender 默认 1 单位 = 1 米，与 Unity 完全一致。建模前先明确物体的真实长宽高（如纸箱 0.45×0.35×0.30m、工作台高 0.85m、按钮宽 0.08m），避免做出 20 米巨型道具或 2 毫米模型。
2. **结构分层与硬表面细节**：不要只丢一个单调立方体。将复杂道具拆分为合理命名的子部件（如 `Crate_Body`、`Crate_Lid`、`Handle_L`、`Label_Plate`），用倒角（Bevel）、挤出（Extrude）、内插面（Inset）、支撑边或清晰材质分区提升美术质感。
3. **兼容 Blender 4.2 ~ 5.2+ LTS API（及中文界面避坑）**：
   - 不要使用已废弃的 `mesh.use_auto_smooth`、`mesh.calc_normals()` 或旧版 `Principled BSDF` 的 `Emission`（4.0+ 改名为 `Emission Color` + `Emission Strength`）；
   - **严禁按英文名查找着色器节点**（如 `nodes.get("Principled BSDF")` 在中文版 Blender 下会返回 `None`，因为节点名已本地化为 `"原理化 BSDF"`）；务必按类型查找：`next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')`，或优先直接使用 `blender_material` 工具；
   - 切换渲染引擎时动态检查可用枚举（Blender 5.2 为 `BLENDER_EEVEE`，4.2 为 `BLENDER_EEVEE_NEXT`）；
   - 操作对象修改器/变换时优先使用 `bmesh` 或 `bpy.context.temp_override(...)`。

## 标准工作流（出模 → 视觉自检 → 规范化 → 导出 Unity）

1. **核对环境**：先调用 `blender_scene_info` 确认 Blender 已连接、当前场景内容与单位制。需要从空白开始建新资产时，可先调用 `blender_file(action="new", use_empty=true)` 清空默认灯光方块。
2. **程序化建模（`blender_run_python`）**：
   - 用清晰、结构化的 `bpy` / `bmesh` 脚本搭建模型主体与细节部件，命名语义化（方便导入 Unity 后直接按层级挂脚本或做交互）。
   - 若涉及多部件资产，建议把子部件挂在统一根 `Empty`（如 `HazmatBox_Root`）下或合并成干净的单一网格，方便 Unity 整体移动和放碰撞体。
3. **材质与表面表现（`blender_material`）**：
   - 使用 Principled BSDF，合理拉开不同部件的 `base_color`、`metallic` 和 `roughness` 对比（如哑光纸板 `roughness=0.85`、烤漆金属 `metallic=0.7, roughness=0.35`、玻璃/塑料反光区 `roughness=0.15`）。
   - 需要贴图时优先在 `blender_material` 绑定 `base_color_map` / `normal_map` / `roughness_map`。
4. **视觉自检（`blender_capture_view`）**：
   - 建完主体和材质后，务必调用 `blender_capture_view(view="multi_angle")` 渲染 **2×2 正/侧/背/俯四视角拼图**；
   - 结合画面检查：比例是否协调、部件是否穿模或悬空、朝向是否符合 Unity 正面（`-Z` / `+Z` 约定）、材质层次是否清晰。发现问题集中一次修完，最多迭代 2~3 轮，不要无休止微调。
5. **网格健康体检与规范化（导出前必做）**：
   - 调用 `blender_audit_mesh` 检查负缩放、未应用缩放、反转法线、非流形边、缺 UV、原点偏移与面数；
   - 发现问题直接调用 `blender_fix_mesh(apply_transforms=true, recalculate_normals=true, origin_mode="bottom_center", smart_uv=true)` 一键修干净（落地道具一律原点归底中心，方便在 Unity 里 `y = 0` 直接贴地摆放）。
6. **导出到 Unity（`blender_export_unity`）**：
   - 默认导出 **FBX**（`format="fbx"`, `embed_textures=true`），按需可选 `format="glb"`；
   - 若当前工作区是 Unity 项目，直接导出到 `Assets/Models/<AssetName>/<AssetName>.fbx`；
   - 如果当前会话同时授权了 Unity MCP 工具，导出完成后可紧接着调用 `unity_refresh` → `unity_asset_import(action="info", ...)` / `unity_preview_instantiate_prefab` 把新模型直接装配进 Unity 场景并截图验证！
