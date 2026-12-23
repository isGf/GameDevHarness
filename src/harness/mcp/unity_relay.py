"""Built-in Unity STDIO relay. The project root is supplied by GameDevHarness."""

from __future__ import annotations

import errno
import json
import math
import re
import struct
import sys
import time
from pathlib import Path
from typing import BinaryIO

MAX_FRAME = 512 * 1024
NAME = "Unity Editor（本机）"
STATUS_REQUEST = "harness_unity_status"
LIVE_STATUS_REQUEST = "harness_unity_live_status"


class EditorReplyError(ValueError):
    """The editor responded with a command error."""


def object_schema(properties, *, optional=()):
    return {
        "type": "object", "properties": properties, "required": [name for name in properties if name not in optional],
        "additionalProperties": False,
    }


STRING = {"type": "string"}
OFFSET = {"type": "integer", "minimum": 0}
SCOPE = {"type": "string", "enum": ["scene", "prefab_asset"]}
TARGET = {"scope": SCOPE, "path": STRING, "object_id": STRING}
POSITION = object_schema(dict.fromkeys(("x", "y", "z"), {"type": "number"}))
VEC2 = object_schema(dict.fromkeys(("x", "y"), {"type": "number"}))
OBJECT_REF = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "asset_path": STRING,
        "object_id": STRING,
        "hierarchy_path": STRING,
        "scene_object": STRING,
        "component": STRING,
        "clear": {"type": "boolean"},
    },
}
MATERIAL_PROP = object_schema(
    {
        "name": STRING,
        "type": {"type": "string", "enum": ["texture", "color", "float", "int", "vector"]},
        "value": STRING,
    },
)
FIELD_CHANGE = object_schema(
    {
        "object_id": STRING,
        "component_index": OFFSET,
        "field": STRING,
        "value": STRING,
        "object_ref": OBJECT_REF,
    },
    optional=("object_id", "component_index", "value", "object_ref"),
)
PREVIEW_TOOLS = {
    "unity_preview_add_component",
    "unity_preview_set_field",
    "unity_preview_transform",
    "unity_preview_rect_transform",
    "unity_preview_object_meta",
    "unity_preview_create_object",
    "unity_preview_set_active",
    "unity_preview_reparent",
    "unity_preview_instantiate_prefab",
    "unity_preview_remove_component",
    "unity_preview_delete_object",
    "unity_material",
    "unity_prefab",
    "unity_ui_compose",
    "unity_asset_import",
}
TOOLS = {
    "unity_selection": (
        "读取当前会话项目的 Unity 选中对象（支持单选、多选和 Project 资产选中）。"
        "返回 selected_count、objects 列表（含每个对象的 object_id、hierarchy_path、scene、scope）；"
        "单选场景物体时还会返回预览所需的 selection 标识。层级路径中的 [数字] 是从 0 开始的同级序号。",
        object_schema({}),
    ),
    "unity_select_object": (
        "在 Unity 编辑器中选中指定场景对象或 Project 资产，自动刷新 Inspector 面板，可选在 Hierarchy/Project 高亮（ping，默认 true）并在 Scene View 聚焦（focus_scene_view，相当于按 F）。"
        "支持按 object_id、name_contains（场景对象名称/路径关键词）、asset_path（Assets/... 资源路径）选中，或传 clear=true 清空选中。"
        "选中后紧接着调用 unity_capture_view(view=\"window\", window=\"Inspector\") 即可直接截取该对象的 Inspector 画面。",
        object_schema(
            {
                "scope": SCOPE,
                "path": STRING,
                "object_id": STRING,
                "name_contains": STRING,
                "asset_path": STRING,
                "clear": {"type": "boolean"},
                "focus_scene_view": {"type": "boolean"},
                "ping": {"type": "boolean"},
            },
            optional=("scope", "path", "object_id", "name_contains", "asset_path", "clear", "focus_scene_view", "ping"),
        ),
    ),
    "unity_project_info": (
        "只读获取当前 Unity 项目环境与配置：Unity 版本、Build Target、渲染管线（Built-in / URP / HDRP）、"
        "已加载场景与脏状态、当前 Prefab Mode、Build Settings 场景列表以及全部可用 Tags 与 Layers。",
        object_schema({}),
    ),
    "unity_find_assets": (
        "通过 Unity AssetDatabase 搜索项目资源（支持原生语法如 t:Prefab、t:Material、t:Scene、t:AudioClip、t:Texture2D、t:ScriptableObject 或名称关键词）。"
        "可指定 Assets 子目录 folder，支持 offset / max_results 分页。",
        object_schema(
            {
                "filter": STRING,
                "folder": STRING,
                "offset": OFFSET,
                "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            optional=("filter", "folder", "offset", "max_results"),
        ),
    ),
    "unity_scene": (
        "管理 Unity 场景与 Prefab Mode（action 可选 list / open / save / open_prefab / close_prefab）。"
        "open 支持 mode=single（默认）或 additive；存在未保存改动时默认拒绝切换以防丢失，传 save_current=true 可先自动保存。"
        "open_prefab 可直接在 Unity 打开指定 Assets/...prefab 进入 Prefab Mode，修改后再用 save 保存或 close_prefab 退出。",
        object_schema(
            {
                "action": {"type": "string", "enum": ["list", "open", "save", "open_prefab", "close_prefab"]},
                "path": STRING,
                "mode": {"type": "string", "enum": ["single", "additive"]},
                "save_current": {"type": "boolean"},
            },
            optional=("path", "mode", "save_current"),
        ),
    ),
    "unity_console": (
        "读取插件运行期间记录的 Unity Console 和编译状态。首次读取可省略 offset，"
        "后续将 next_cursor 作为 offset 获取新日志。修改 C# 前先记录游标，编译期间等待再查。"
        "传 clear=true 可在读取前清空 Console 与日志缓存。",
        object_schema({"offset": OFFSET, "clear": {"type": "boolean"}}, optional=("offset", "clear")),
    ),
    "unity_refresh": (
        "在 Edit Mode 下主动触发 Unity AssetDatabase.Refresh()，让后台窗口中的 Unity 立即导入新修改的 C# 脚本或资产。"
        "默认 wait_for_compile=true，会在本地自动等待编译与 Domain Reload 完成并一并返回最新编译状态和错误列表（无需再额外调用 unity_console 轮询）。",
        object_schema(
            {
                "wait_for_compile": {"type": "boolean"},
                "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 60},
            },
            optional=("wait_for_compile", "timeout_seconds"),
        ),
    ),
    "unity_audit_missing": (
        "只读扫描已加载场景和/或 Assets 下 Prefab 中的 Missing Script（丢失脚本）与断链 ObjectReference（丢失引用）。"
        "scope 可选 scene（默认）、prefabs 或 all；folder 可指定 Assets 子目录；max_results 限制返回条数（默认 50，最大 100）。",
        object_schema(
            {
                "scope": {"type": "string", "enum": ["scene", "prefabs", "all"]},
                "path": STRING,
                "folder": STRING,
                "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            optional=("scope", "path", "folder", "max_results"),
        ),
    ),
    "unity_find_references": (
        "只读反查指定 Assets 资源（脚本、Prefab、材质、贴图等）的 .meta GUID 在整个项目场景、Prefab、材质、控制器和 ScriptableObject 中的引用位置。"
        "修改或删除重要资源前可先调用此工具确认影响范围。",
        object_schema(
            {
                "asset_path": STRING,
                "folder": STRING,
                "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            optional=("folder", "max_results"),
        ),
    ),
    "unity_capture_view": (
        "截取 Unity 编辑器画面（JPEG，保存到项目 Temp/GameDevHarness_Captures/ 并自动在对话流里展示给用户）。"
        "view 可选：scene（Scene View 含 Gizmos）、game（Game View 含 Screen Space Overlay UI 叠加层）、"
        "editor（整个 Unity 编辑器主窗口）、window（按 window 参数截取指定已打开窗口，如 Inspector / Hierarchy / Console / Project / Animator，传空或 list 返回所有已打开窗口名）、"
        "camera（强制离屏 3D 相机渲染，窗口最小化时也可用）、"
        "multi_angle（围绕指定 object_id 或当前选中 3D 对象自动渲染 2x2 正/侧/背/俯视等轴测四视角拼图，便于核对朝向和穿模）。"
        "若当前模型已启用识图，截图还会自动附带到下一轮对话供模型直接核对画面。",
        object_schema(
            {
                "view": {"type": "string", "enum": ["scene", "game", "editor", "window", "camera", "multi_angle"]},
                "window": {"type": "string", "minLength": 1},
                "scope": SCOPE,
                "path": STRING,
                "object_id": STRING,
                "width": {"type": "integer", "minimum": 320, "maximum": 1920},
                "height": {"type": "integer", "minimum": 240, "maximum": 1200},
            },
            optional=("view", "window", "scope", "path", "object_id", "width", "height"),
        ),
    ),
    "unity_playmode": (
        "查询、进入或退出 Unity Play Mode（action 可选 status / enter / exit）。"
        "进入 Play Mode 会返回 cursor_before，等待运行片刻后调用 unity_console(offset=cursor_before) 即可检查运行时报错，验证完记得调用 exit 退出。",
        object_schema({"action": {"type": "string", "enum": ["status", "enter", "exit"]}}),
    ),
    "unity_hierarchy": (
        "查询已加载场景或 Prefab 资源的对象及 ID。scope=scene 且 path 为空时列出已保存的已加载场景；"
        "指定场景或 Prefab 路径时，默认只返回根级对象（direct_children=true），每个对象附带 child_count。"
        "传 parent_id 可只列该父对象的直接子物体；传 name_contains 可在整个层级中按名称或路径关键词搜索（不区分大小写，中文对象名也必须用本工具而非 search_files 搜 .unity YAML）。"
        "每页最多返回 30 项，返回 total_count 与 next_offset（-1 表示读完）。",
        object_schema(
            {
                "scope": SCOPE,
                "path": STRING,
                "parent_id": STRING,
                "name_contains": STRING,
                "direct_children": {"type": "boolean"},
                "offset": OFFSET,
            },
            optional=("parent_id", "name_contains", "direct_children", "offset"),
        ),
    ),
    "unity_inspector": (
        "从层级返回的对象 ID 查询组件、完整局部与世界 Transform（位置/旋转/缩放）、UI RectTransform（如存在）、"
        "激活状态、Tag、Layer、Static 标记、父级信息、渲染包围盒（has_bounds/bounds_center/bounds_size）及来源 Prefab。"
        "传 component_index 查看该组件的可见序列化字段（每页 24 项，传 next_offset 翻页）；"
        "当字段显示为数组或结构体（如 (5 items)）时，可传 field_prefix（如 buttons、m_Colors、m_Padding）展开查看其内部子字段和精确 propertyPath。",
        object_schema({**TARGET, "component_index": OFFSET, "field_prefix": STRING, "offset": OFFSET},
                      optional=("component_index", "field_prefix", "offset")),
    ),
    "unity_preview_set_field": (
        "预览修改组件的可编辑序列化字段（支持标量 int/float/bool/string、枚举、Color、Vector2/3/4、Vector2Int/3Int、LayerMask、嵌套结构体/数组元素如 buttons.Array.data[0] 与 Array.size，以及 ObjectReference 引用）。"
        "ObjectReference 支持通过 object_id、hierarchy_path（如 Canvas/Panel/SubmitBtn）、scene_object、asset_path 或 clear=true 绑定；"
        "当字段期望组件类型（如 RectTransform/Image/Button/MonoBehaviour）而未写 component 时，会自动匹配该 GameObject 上唯一的兼容组件；指向贴图 .png 给 Sprite 字段赋值时也会自动匹配子资源。"
        "支持单处修改（传 object_id + component_index + field + value/object_ref），也支持批量修改同一场景或 Prefab 内多个对象/组件的多个字段（传 changes 列表，最多 32 项，每项含 object_id、component_index、field 与 value 或 object_ref；省略 object_id 或 component_index 时继承顶层参数）。"
        "多处字段修改请优先合并到一次 changes 批量调用中，生成单张预览卡片供用户一次审批并支持一步 Ctrl+Z 撤销。"
        "场景实例只产生覆盖；编辑 Prefab 资源时必须先在 Unity 打开该 Prefab 的 Prefab Mode 并重新读取目标。预览后调用 unity_apply_edit 请求审批。",
        object_schema(
            {
                "scope": SCOPE,
                "path": STRING,
                "object_id": STRING,
                "component_index": OFFSET,
                "field": STRING,
                "value": STRING,
                "object_ref": OBJECT_REF,
                "changes": {"type": "array", "minItems": 1, "maxItems": 32, "items": FIELD_CHANGE},
            },
            optional=("object_id", "component_index", "field", "value", "object_ref", "changes"),
        ),
    ),
    "unity_preview_transform": (
        "预览同时或分别修改对象的局部位置（position）、局部欧拉角旋转（euler）和局部缩放（scale），至少传其中一项。"
        "UI 的 RectTransform 请改用 unity_preview_rect_transform。预览后调用 unity_apply_edit 请求审批。",
        object_schema(
            {**TARGET, "position": POSITION, "euler": POSITION, "scale": POSITION},
            optional=("position", "euler", "scale"),
        ),
    ),
    "unity_preview_rect_transform": (
        "预览修改 UI 对象 RectTransform 的 anchored_position、size_delta、anchor_min、anchor_max、pivot、offset_min、offset_max、euler 或 scale（至少传一项）。"
        "预览后调用 unity_apply_edit 请求审批，支持一次 Undo 撤销。",
        object_schema(
            {
                **TARGET,
                "anchored_position": VEC2,
                "size_delta": VEC2,
                "anchor_min": VEC2,
                "anchor_max": VEC2,
                "pivot": VEC2,
                "offset_min": VEC2,
                "offset_max": VEC2,
                "euler": POSITION,
                "scale": POSITION,
            },
            optional=(
                "anchored_position", "size_delta", "anchor_min", "anchor_max",
                "pivot", "offset_min", "offset_max", "euler", "scale",
            ),
        ),
    ),
    "unity_preview_object_meta": (
        "预览修改 GameObject 的名称（name）、Tag（tag）、Layer（layer，可传层名或 0-31 索引）或 Static 标记（is_static），至少传一项。"
        "include_children=true 可将 layer / is_static 一并应用到子物体。预览后调用 unity_apply_edit 请求审批。",
        object_schema(
            {
                **TARGET,
                "name": STRING,
                "tag": STRING,
                "layer": STRING,
                "is_static": {"type": "boolean"},
                "include_children": {"type": "boolean"},
            },
            optional=("name", "tag", "layer", "is_static", "include_children"),
        ),
    ),
    "unity_preview_create_object": (
        "预览新建一个空 GameObject。object_id 为父对象 ID，场景根级可传空字符串。"
        "填写局部位置。编辑 Prefab 资源时先在 Prefab Mode 查询父对象。"
        "预览后调用 unity_apply_edit 请求审批。",
        object_schema({**TARGET, "name": STRING, "position": POSITION}),
    ),
    "unity_preview_set_active": (
        "预览切换对象的启用/禁用状态（GameObject.SetActive），预览后调用 unity_apply_edit 请求审批。",
        object_schema({**TARGET, "active": {"type": "boolean"}}),
    ),
    "unity_preview_reparent": (
        "预览更改对象的父级。parent_id 为目标父对象 ID，场景根级传空字符串；world_position_stays 默认为 true。"
        "预览后调用 unity_apply_edit 请求审批。",
        object_schema(
            {**TARGET, "parent_id": STRING, "world_position_stays": {"type": "boolean"}},
            optional=("world_position_stays",),
        ),
    ),
    "unity_preview_instantiate_prefab": (
        "预览将 Assets/...prefab 实例化到场景或 Prefab Mode 中。object_id 为目标父对象 ID（场景根级传空字符串），"
        "可选 name、position（局部位置）、euler（局部旋转）。预览后调用 unity_apply_edit 请求审批。",
        object_schema(
            {**TARGET, "asset_path": STRING, "name": STRING, "position": POSITION, "euler": POSITION},
            optional=("name", "position", "euler"),
        ),
    ),
    "unity_preview_remove_component": (
        "预览移除对象上指定 component_index 的组件（禁止移除 Transform/RectTransform；场景中的 Prefab 实例仅允许移除覆盖新增组件）。"
        "预览后调用 unity_apply_edit 请求审批，支持一次 Undo 撤销。",
        object_schema({**TARGET, "component_index": OFFSET}),
    ),
    "unity_preview_delete_object": (
        "预览删除场景或 Prefab Mode 中的对象及其子物体（禁止删除 Prefab Mode 根物体及场景 Prefab 实例内部子物体）。"
        "预览后调用 unity_apply_edit 请求审批，支持一次 Undo 撤销。",
        object_schema({**TARGET}),
    ),
    "unity_preview_add_component": (
        "预览给场景对象（普通物体、场景 Prefab 实例或 Prefab Mode 对象）添加组件：既支持自定义 MonoBehaviour 脚本（传 script 为 Assets/...cs），"
        "也支持 Unity 内置或程序集组件（传 component_type，如 BoxCollider、CanvasGroup、AudioSource、UnityEngine.UI.Image、TMPro.TextMeshProUGUI）。"
        "支持两种定位方式：1) 给当前选中物体挂载时，先调用 unity_selection/unity_select_object 并传入 selection；"
        "2) 无需手动选中时，直接传入从 unity_hierarchy 获得的 scope、path 和 object_id。"
        "可选传 bindings 绑定序列化引用字段。预览成功后调用 unity_apply_edit，用户将在审批卡片上确认。",
        object_schema(
            {
                "selection": STRING,
                "scope": SCOPE,
                "path": STRING,
                "object_id": STRING,
                "script": STRING,
                "component_type": STRING,
                "bindings": {
                    "type": "array", "maxItems": 16,
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["field"],
                        "properties": dict.fromkeys(("field", "object_id", "hierarchy_path", "scene_object", "component", "asset_path"), STRING),
                    },
                },
            },
            optional=("selection", "scope", "path", "object_id", "script", "component_type", "bindings"),
        ),
    ),
    "unity_run_tests": (
        "运行或查询 Unity Test Runner 单元测试（需要项目已安装 com.unity.test-framework）。"
        "action=run（默认）启动测试，mode 可选 edit（默认）或 play，filter 可按类名/命名空间/测试名关键词过滤；"
        "启动后稍等片刻调用 action=status 读取通过数、失败数及失败堆栈。",
        object_schema(
            {
                "action": {"type": "string", "enum": ["run", "status"]},
                "mode": {"type": "string", "enum": ["edit", "play"]},
                "filter": STRING,
            },
            optional=("action", "mode", "filter"),
        ),
    ),
    "unity_menu_item": (
        "经用户审批后执行 Unity 编辑器菜单命令（EditorApplication.ExecuteMenuItem），例如项目自定义 [MenuItem(\"Tools/...\")] 或编辑器菜单。"
        "退出编辑器与删除资产等高危菜单项默认拦截。",
        object_schema({"menu_path": STRING}),
    ),
    "unity_material": (
        "查询或编辑 Unity 材质与 Shader（按 action 路由）。"
        "只读查询直接返回结果：find_shader（按 filter 搜索可用 Shader 并返回当前管线默认 Lit/Unlit）、get_shader_properties（查 Shader 或材质的全部属性名与类型）、info（读材质当前 Shader 与属性值）。"
        "写入操作返回 preview_id，需再调用 unity_apply_edit 审批执行：create（创建 .mat，shader 可填全名或简写 lit/unlit，可顺带传 properties 设贴图/颜色/浮点/整数/向量）、"
        "set_property（修改已有 .mat 的 shader 或 properties）、assign（将 .mat 赋给指定对象的 Renderer 材质槽 slot 或 UI Graphic）。",
        object_schema(
            {
                "action": {
                    "type": "string",
                    "enum": ["find_shader", "get_shader_properties", "info", "create", "set_property", "assign"],
                },
                "filter": STRING,
                "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
                "shader": STRING,
                "asset_path": STRING,
                "properties": {"type": "array", "maxItems": 32, "items": MATERIAL_PROP},
                "scope": SCOPE,
                "path": STRING,
                "object_id": STRING,
                "slot": OFFSET,
            },
            optional=("filter", "max_results", "shader", "asset_path", "properties", "scope", "path", "object_id", "slot"),
        ),
    ),
    "unity_prefab": (
        "管理 Prefab 资产与场景 Prefab 实例（全部返回 preview_id，需调用 unity_apply_edit 审批执行）。"
        "action 可选：create（把场景对象保存为 Assets/...prefab，connect 默认 true，overwrite 默认 false）、"
        "apply（将场景 Prefab 实例覆盖写回源 Prefab 资产）、revert（还原实例全部覆盖）、"
        "unpack（解包实例，completely=true 完全解包，默认 false 仅解包最外层）。",
        object_schema(
            {
                "action": {"type": "string", "enum": ["create", "apply", "revert", "unpack"]},
                **TARGET,
                "asset_path": STRING,
                "connect": {"type": "boolean"},
                "overwrite": {"type": "boolean"},
                "completely": {"type": "boolean"},
            },
            optional=("asset_path", "connect", "overwrite", "completely"),
        ),
    ),
    "unity_ui_compose": (
        "一键组合搭建常用 uGUI/TMP 界面元素或绑定持久化 UI 事件（全部返回 preview_id，需调用 unity_apply_edit 审批执行，支持一次 Undo）。"
        "action 可选：setup_canvas（创建 Canvas + CanvasScaler + GraphicRaycaster + EventSystem，size_delta 为参考分辨率默认 1920x1080，mode 可选 overlay/camera/world）、"
        "create_panel（全屏或指定尺寸背景面板）、create_image（图片，可传 asset_path 指向 Sprite 和 preserve_aspect）、"
        "create_text（文本）与 create_button（带 Image 与子 Label 的完整按钮）：均支持 use_tmp=false 使用传统 UnityEngine.UI.Text（默认优先 TMP）、font_path（Assets/...ttf 或 TMP 字体资产）与 text_alignment（如 Center/MiddleCenter/Left/MiddleLeft）；"
        "bind_event（给 Button/Toggle 等控件的 event_field 如 onClick 绑定目标对象 target_object_id 上 target_component 的公开无参 void 方法 method_name）。",
        object_schema(
            {
                "action": {
                    "type": "string",
                    "enum": ["setup_canvas", "create_panel", "create_image", "create_text", "create_button", "bind_event"],
                },
                "scope": SCOPE,
                "path": STRING,
                "object_id": STRING,
                "name": STRING,
                "mode": {"type": "string", "enum": ["overlay", "camera", "world"]},
                "text": STRING,
                "color": STRING,
                "text_color": STRING,
                "font_size": {"type": "number", "minimum": 4, "maximum": 256},
                "use_tmp": {"type": "boolean"},
                "font_path": STRING,
                "text_alignment": STRING,
                "asset_path": STRING,
                "preserve_aspect": {"type": "boolean"},
                "anchored_position": VEC2,
                "size_delta": VEC2,
                "anchor_min": VEC2,
                "anchor_max": VEC2,
                "pivot": VEC2,
                "target_object_id": STRING,
                "target_component": STRING,
                "method_name": STRING,
                "event_field": STRING,
            },
            optional=(
                "object_id", "name", "mode", "text", "color", "text_color", "font_size",
                "use_tmp", "font_path", "text_alignment", "asset_path", "preserve_aspect", "anchored_position", "size_delta",
                "anchor_min", "anchor_max", "pivot", "target_object_id", "target_component",
                "method_name", "event_field",
            ),
        ),
    ),
    "unity_asset_import": (
        "查询或修改 Unity 资产导入设置（TextureImporter / ModelImporter）以及安全移动/重命名资产（自动保留 .meta 与 GUID 引用）。"
        "action=info 只读直接返回资产 GUID、子资源列表（如 Sprite/Mesh）及导入器参数；"
        "action=set_texture（改贴图类型为 Sprite/NormalMap/Default、sprite_mode、pixels_per_unit、alpha_is_transparency、srgb、mipmap_enabled、is_readable、filter_mode、wrap_mode、max_size）、"
        "action=set_model（改 FBX/OBJ/GLB 的 global_scale、use_file_scale、bake_axis_conversion、add_collider、is_readable、import_cameras、import_lights、mesh_compression、animation_type、material_import_mode）、"
        "action=move（将 asset_path 安全移动或重命名到 destination_path，自动创建目标文件夹并同步 .meta）均先返回 preview_id，再调用 unity_apply_edit 审批执行。",
        object_schema(
            {
                "action": {"type": "string", "enum": ["info", "set_texture", "set_model", "move"]},
                "asset_path": STRING,
                "destination_path": STRING,
                "texture_type": STRING,
                "sprite_mode": STRING,
                "pixels_per_unit": {"type": "number"},
                "alpha_is_transparency": {"type": "boolean"},
                "srgb": {"type": "boolean"},
                "mipmap_enabled": {"type": "boolean"},
                "is_readable": {"type": "boolean"},
                "filter_mode": STRING,
                "wrap_mode": STRING,
                "max_size": {"type": "integer", "minimum": 32, "maximum": 8192},
                "global_scale": {"type": "number"},
                "use_file_scale": {"type": "boolean"},
                "bake_axis_conversion": {"type": "boolean"},
                "add_collider": {"type": "boolean"},
                "import_cameras": {"type": "boolean"},
                "import_lights": {"type": "boolean"},
                "mesh_compression": STRING,
                "animation_type": STRING,
                "material_import_mode": STRING,
            },
            optional=(
                "destination_path", "texture_type", "sprite_mode", "pixels_per_unit",
                "alpha_is_transparency", "srgb", "mipmap_enabled", "is_readable",
                "filter_mode", "wrap_mode", "max_size", "global_scale", "use_file_scale",
                "bake_axis_conversion", "add_collider", "import_cameras", "import_lights",
                "mesh_compression", "animation_type", "material_import_mode",
            ),
        ),
    ),
    "unity_apply_edit": (
        "申请执行刚刚生成的 Unity 场景或 Prefab 改动。参数必须是工具返回的 preview_id。"
        "如果用户拒绝，停止这项改动。如果连接中断或结果不明，先让用户确认编辑器状态。",
        object_schema({"preview_id": STRING}),
    ),
}


def read_exact(pipe: BinaryIO, size: int) -> bytes:
    result = bytearray()
    while len(result) < size:
        chunk = pipe.read(size - len(result))
        if not chunk:
            raise EOFError
        result.extend(chunk)
    return bytes(result)


def _plugin_installed_in_project(project: Path) -> bool:
    return (
        (project / "Packages" / "com.gamedevharness.unity" / "Editor" / "HarnessEditorPipe.cs").is_file()
        or (project / "Packages" / "com.harnesswk.unity" / "Editor" / "HarnessEditorPipe.cs").is_file()
        or (project / "Assets" / "HarnessWK" / "Editor" / "HarnessEditorPipe.cs").is_file()
    )


def _is_reloading_marker(raw: str) -> bool:
    if not raw.startswith("RELOADING:"):
        return False
    ts_part = raw.split(":", 1)[1].strip()
    if not ts_part.isdigit():
        return True
    age = time.time() - int(ts_part)
    return -30 <= age <= 120


def open_pipe(name: str) -> BinaryIO:
    path = "\\\\.\\pipe\\" + name
    deadline = time.monotonic() + 1
    while True:
        try:
            return open(path, "r+b", buffering=0)
        except OSError as exc:
            # Windows CRT maps ERROR_PIPE_BUSY to EINVAL. Retry before sending any bytes.
            if sys.platform != "win32" or exc.errno != errno.EINVAL or time.monotonic() >= deadline:
                raise
            time.sleep(0.025)


def _connect_pipe(project: Path, *, retry_seconds: float = 0.0) -> BinaryIO:
    primary_descriptor = project / "Library" / "GameDevHarness.UnityEditor.pipe"
    legacy_descriptor = project / "Library" / "HarnessWK.UnityEditor.pipe"
    deadline = time.monotonic() + max(0.0, retry_seconds)
    saw_reloading = False
    plugin_present = _plugin_installed_in_project(project)

    while True:
        descriptor = primary_descriptor if primary_descriptor.is_file() or not legacy_descriptor.is_file() else legacy_descriptor
        try:
            with descriptor.open(encoding="utf-8") as stream:
                raw_text = stream.read(128).strip()
        except OSError as exc:
            if (saw_reloading or plugin_present) and time.monotonic() < deadline:
                time.sleep(0.25)
                continue
            if saw_reloading:
                raise ValueError("Unity 正在编译或执行域重载（Domain Reload），请等待 2~3 秒后重试。") from exc
            if plugin_present:
                raise ValueError(
                    "当前未检测到活跃的 Unity 编辑器连接（可能未打开项目，或正在编译/域重载中），请确认 Unity 已打开且编译完成后重试。"
                ) from exc
            raise ValueError("请打开这个 Unity 项目，安装 GameDevHarness 编辑器插件并等待编译完成。") from exc

        if _is_reloading_marker(raw_text):
            saw_reloading = True
            if time.monotonic() < deadline:
                time.sleep(0.25)
                continue
            raise ValueError("Unity 正在编译或执行域重载（Domain Reload），请等待 2~3 秒后重试。")

        if raw_text.startswith("RELOADING:"):
            raise ValueError("当前未检测到活跃的 Unity 编辑器连接（上次域重载可能未完成或编辑器已关闭），请确认 Unity 已打开且无编译错误。")

        if not re.fullmatch(r"(?:GameDevHarness|HarnessWK)-Unity-[0-9a-f]{32}", raw_text):
            raise ValueError("Unity 编辑器连接信息无效，请重新打开这个 Unity 项目。")

        try:
            return open_pipe(raw_text)
        except OSError as exc:
            if time.monotonic() < deadline:
                time.sleep(0.25)
                continue
            if saw_reloading:
                raise ValueError("Unity 正在编译或执行域重载（Domain Reload），请等待 2~3 秒后重试。") from exc
            raise ValueError("无法连接对应的 Unity 编辑器，请确认项目已打开并等待编译完成。") from exc


def exchange(
    project: Path,
    name: str,
    arguments: dict,
    *,
    retry_seconds: float | None = None,
) -> dict:
    if not (project / "ProjectSettings" / "ProjectVersion.txt").is_file():
        raise ValueError("请在对话上方选择 Unity 项目根目录。")
    payload = json.dumps({
        **arguments, "project": str(project), "operation": name,
    }, ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_FRAME:
        raise ValueError("Unity 请求过大。")
    if retry_seconds is None:
        if name == LIVE_STATUS_REQUEST:
            wait_budget = 0.0
        elif name == STATUS_REQUEST:
            wait_budget = 1.5
        else:
            wait_budget = 6.0
    else:
        wait_budget = retry_seconds
    pipe = _connect_pipe(project, retry_seconds=wait_budget)
    try:
        with pipe:
            frame = struct.pack("<I", len(payload)) + payload
            if pipe.write(frame) != len(frame):
                raise OSError("Incomplete pipe write")
            size, = struct.unpack("<I", read_exact(pipe, 4))
            if not 0 < size <= MAX_FRAME:
                raise ValueError("Unity 响应长度无效。")
            body = read_exact(pipe, size)
            pipe.write(b"\0")
            result = json.loads(body)
    except (OSError, EOFError, UnicodeError, json.JSONDecodeError) as exc:
        if name == "unity_apply_edit":
            raise ValueError("Unity 连接中断，改动结果可能不明确。请先检查 Inspector。") from exc
        raise ValueError("无法连接对应的 Unity 编辑器，请确认项目已打开并等待编译完成。") from exc
    if not isinstance(result, dict):
        raise ValueError("无法识别 Unity 编辑器的响应。")
    if result.get("error"):
        raise EditorReplyError(result["error"])
    return result


REFERENCE_EXTENSIONS = frozenset({
    ".unity", ".prefab", ".asset", ".mat", ".controller", ".overridecontroller", ".playable", ".anim",
})
GUID_META_RE = re.compile(r"^guid:\s*([0-9a-fA-F]{32})\s*$", re.MULTILINE)
YAML_NAME_RE = re.compile(r"^\s*m_Name:\s*(.+?)\s*$")


def _normalize_assets_relpath(raw: str, *, allow_root: bool = False) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("请提供 Assets/ 开头的资源路径。")
    path = raw.strip().replace("\\", "/").rstrip("/")
    if allow_root and path == "Assets":
        return "Assets"
    if not path.startswith("Assets/"):
        raise ValueError("请提供 Assets/ 内的相对路径。")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("资源路径不能包含 . 或 ..。")
    return path


def find_asset_references(
    project: Path,
    asset_path: str,
    folder: str = "Assets",
    max_results: int = 50,
) -> dict:
    root = project.resolve()
    if not (root / "ProjectSettings" / "ProjectVersion.txt").is_file():
        raise ValueError("请在对话上方选择 Unity 项目根目录。")
    rel_asset = _normalize_assets_relpath(asset_path)
    rel_folder = _normalize_assets_relpath(folder, allow_root=True)
    target = (root / rel_asset).resolve()
    meta_path = (root / f"{rel_asset}.meta").resolve()
    if not target.is_relative_to(root / "Assets") or not meta_path.is_relative_to(root / "Assets"):
        raise ValueError("资源路径必须位于项目 Assets 目录内。")
    if not meta_path.is_file():
        raise ValueError(f"找不到资源的 .meta 文件：{rel_asset}.meta")
    meta_text = meta_path.read_text(encoding="utf-8", errors="ignore")[:4096]
    match = GUID_META_RE.search(meta_text)
    if not match:
        raise ValueError(f"无法从 {rel_asset}.meta 解析 GUID。")
    guid = match.group(1).lower()
    needle = f"guid: {guid}"

    scan_root = (root / rel_folder).resolve()
    if not scan_root.is_relative_to(root / "Assets") or not scan_root.is_dir():
        raise ValueError(f"找不到扫描目录：{rel_folder}")

    limit = max(1, min(int(max_results or 50), 100))
    references = []
    scanned_files = 0
    total_matches = 0
    truncated = False

    for candidate in sorted(scan_root.rglob("*")):
        if not candidate.is_file() or candidate.is_symlink():
            continue
        if candidate.suffix.lower() not in REFERENCE_EXTENSIONS:
            continue
        try:
            rel = candidate.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel == rel_asset or rel.startswith("Assets/HarnessWK/"):
            continue
        scanned_files += 1
        try:
            if candidate.stat().st_size > 16 * 1024 * 1024:
                continue
            text = candidate.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        lowered = text.lower()
        count = lowered.count(needle)
        if not count:
            continue
        total_matches += 1
        if len(references) >= limit:
            truncated = True
            continue
        samples: list[str] = []
        last_name = ""
        for line in text.splitlines():
            name_match = YAML_NAME_RE.match(line)
            if name_match:
                candidate_name = name_match.group(1).strip().strip("'\"")
                if candidate_name:
                    last_name = candidate_name
            elif needle in line.lower() and last_name and last_name not in samples:
                samples.append(last_name)
                if len(samples) >= 5:
                    break
        references.append({
            "path": rel,
            "occurrences": count,
            "sample_objects": samples,
        })

    return {
        "asset_path": rel_asset,
        "guid": guid,
        "folder": rel_folder,
        "scanned_files": scanned_files,
        "reference_count": total_matches,
        "truncated": truncated,
        "references": references,
    }


def _validate_vec3(raw: object, label: str = "局部坐标") -> None:
    if not isinstance(raw, dict) or raw.keys() != {"x", "y", "z"} or any(
        type(value) not in (int, float) or abs(value) > 3.402823466e38 or not math.isfinite(value)
        for value in raw.values()
    ):
        raise ValueError(f"请分别提供有限的 x、y、z {label}。")


def _validate_vec2(raw: object, label: str = "二维向量") -> None:
    if not isinstance(raw, dict) or raw.keys() != {"x", "y"} or any(
        type(value) not in (int, float) or abs(value) > 3.402823466e38 or not math.isfinite(value)
        for value in raw.values()
    ):
        raise ValueError(f"请分别提供有限的 x、y {label}。")


def _coerce_int(raw: object) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if math.isfinite(raw) and raw.is_integer():
            return int(raw)
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
    return None


def respond(method: str, params: dict, project: Path | None) -> dict:
    if method == "initialize":
        return {
            "protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
            "serverInfo": {"name": NAME, "version": "1.0.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [
            {"name": name, "description": description, "inputSchema": schema}
            for name, (description, schema) in TOOLS.items()
        ]}
    if method != "tools/call":
        raise LookupError(method)
    try:
        name = params.get("name")
        if name not in TOOLS and name != STATUS_REQUEST:
            raise ValueError("未知的 Unity 工具。")
        if project is None:
            raise ValueError("请先在对话上方选择 Unity 项目根目录。")
        if name == STATUS_REQUEST:
            # Existing plugins reject this operation after validating the project and dispatching
            # on the editor thread, so the status check works without reinstalling the plugin.
            try:
                exchange(project, STATUS_REQUEST, {})
            except EditorReplyError as exc:
                if str(exc) != "Unknown Unity operation.":
                    raise
            result = {"connected": True}
        else:
            try:
                arguments = params.get("arguments", {})
                if not isinstance(arguments, dict):
                    raise ValueError("Unity 工具参数必须是对象。")
                arguments = dict(arguments)
                for int_key in ("offset", "component_index", "max_results", "width", "height", "max_size", "slot_index"):
                    if int_key in arguments and arguments[int_key] is not None:
                        coerced = _coerce_int(arguments[int_key])
                        if coerced is not None:
                            arguments[int_key] = coerced
                if name == "unity_find_references":
                    result = find_asset_references(
                        project,
                        arguments.get("asset_path", ""),
                        folder=arguments.get("folder") or "Assets",
                        max_results=arguments.get("max_results") or 50,
                    )
                    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
                if name == "unity_hierarchy":
                    arguments = dict(arguments)
                    if (
                        arguments.get("path")
                        and not arguments.get("name_contains")
                        and not arguments.get("parent_id")
                        and "direct_children" not in arguments
                    ):
                        arguments["direct_children"] = True
                elif name == "unity_select_object":
                    arguments = dict(arguments)
                    has_selector = bool(
                        arguments.get("clear") is True
                        or (isinstance(arguments.get("asset_path"), str) and arguments["asset_path"].strip())
                        or (isinstance(arguments.get("object_id"), str) and arguments["object_id"].strip())
                        or (isinstance(arguments.get("name_contains"), str) and arguments["name_contains"].strip())
                    )
                    if not has_selector:
                        raise ValueError("请提供 object_id、name_contains、asset_path 或 clear=true。")
                    if "ping" not in arguments:
                        arguments["ping"] = True
                elif name == "unity_scene":
                    arguments = dict(arguments)
                    action = arguments.get("action")
                    if action not in {"list", "open", "save", "open_prefab", "close_prefab"}:
                        raise ValueError("action 必须是 list、open、save、open_prefab 或 close_prefab。")
                    if action in {"open", "open_prefab"} and not (isinstance(arguments.get("path"), str) and arguments["path"].strip()):
                        raise ValueError(f"执行 {action} 时必须提供 Assets/ 资源路径 path。")
                elif name == "unity_preview_add_component":
                    arguments = dict(arguments)
                    has_selection = isinstance(arguments.get("selection"), str) and bool(arguments["selection"].strip())
                    has_target = all(
                        isinstance(arguments.get(k), str) and bool(arguments[k].strip())
                        for k in ("scope", "path", "object_id")
                    )
                    if not has_selection and not has_target:
                        raise ValueError("请提供 selection（来自 unity_selection），或同时提供 scope、path 和 object_id（来自 unity_hierarchy）。")
                    has_script = isinstance(arguments.get("script"), str) and bool(arguments["script"].strip())
                    has_type = isinstance(arguments.get("component_type"), str) and bool(arguments["component_type"].strip())
                    if not has_script and not has_type:
                        raise ValueError("请提供 script（Assets/...cs）或 component_type（如 BoxCollider、CanvasGroup）。")
                    if "bindings" not in arguments or arguments["bindings"] is None:
                        arguments["bindings"] = []
                elif name == "unity_preview_rect_transform":
                    arguments = dict(arguments)
                    any_part = False
                    for key, label in (
                        ("anchored_position", "anchoredPosition"),
                        ("size_delta", "sizeDelta"),
                        ("anchor_min", "anchorMin"),
                        ("anchor_max", "anchorMax"),
                        ("pivot", "pivot"),
                        ("offset_min", "offsetMin"),
                        ("offset_max", "offsetMax"),
                    ):
                        if key in arguments and arguments[key] is not None:
                            _validate_vec2(arguments[key], label)
                            arguments[f"has_{key}"] = True
                            any_part = True
                    for key, label in (("euler", "局部旋转"), ("scale", "局部缩放")):
                        if key in arguments and arguments[key] is not None:
                            _validate_vec3(arguments[key], label)
                            arguments[f"has_{key}"] = True
                            any_part = True
                    if not any_part:
                        raise ValueError("请至少提供一项要修改的 RectTransform 属性。")
                elif name == "unity_preview_object_meta":
                    arguments = dict(arguments)
                    any_meta = False
                    for key in ("name", "tag", "layer"):
                        if key in arguments and arguments[key] is not None:
                            if not isinstance(arguments[key], str):
                                raise ValueError(f"{key} 必须是字符串。")
                            arguments[f"has_{key}"] = True
                            any_meta = True
                    if "is_static" in arguments and arguments["is_static"] is not None:
                        if type(arguments["is_static"]) is not bool:
                            raise ValueError("is_static 必须是布尔值。")
                        arguments["has_is_static"] = True
                        any_meta = True
                    if not any_meta:
                        raise ValueError("请至少提供 name、tag、layer 或 is_static 之一。")
                elif name == "unity_run_tests":
                    arguments = dict(arguments)
                    action = arguments.get("action") or "run"
                    if action not in {"run", "status"}:
                        raise ValueError("action 必须是 run 或 status。")
                    arguments["action"] = action
                    if "mode" in arguments and arguments["mode"] not in {"edit", "play"}:
                        raise ValueError("mode 必须是 edit 或 play。")
                elif name == "unity_menu_item":
                    if not (isinstance(arguments.get("menu_path"), str) and arguments["menu_path"].strip()):
                        raise ValueError("请提供非空的 menu_path。")
                elif name == "unity_material":
                    arguments = dict(arguments)
                    action = arguments.get("action")
                    if action not in {"find_shader", "get_shader_properties", "info", "create", "set_property", "assign"}:
                        raise ValueError("action 必须是 find_shader、get_shader_properties、info、create、set_property 或 assign。")
                    if action in {"info", "create", "set_property", "assign"} and not (
                        isinstance(arguments.get("asset_path"), str) and arguments["asset_path"].strip()
                    ):
                        raise ValueError(f"执行 {action} 时必须提供材质路径 asset_path（Assets/...mat）。")
                    if action == "assign" and not all(
                        isinstance(arguments.get(k), str) and arguments[k].strip()
                        for k in ("scope", "path", "object_id")
                    ):
                        raise ValueError("分配材质（assign）时必须提供目标对象的 scope、path 和 object_id。")
                elif name == "unity_prefab":
                    arguments = dict(arguments)
                    action = arguments.get("action")
                    if action not in {"create", "apply", "revert", "unpack"}:
                        raise ValueError("action 必须是 create、apply、revert 或 unpack。")
                    if action == "create":
                        if not (isinstance(arguments.get("asset_path"), str) and arguments["asset_path"].strip()):
                            raise ValueError("创建 Prefab（create）时必须提供目标 asset_path（Assets/...prefab）。")
                        if "connect" not in arguments:
                            arguments["connect"] = True
                elif name == "unity_ui_compose":
                    arguments = dict(arguments)
                    action = arguments.get("action")
                    if action not in {"setup_canvas", "create_panel", "create_image", "create_text", "create_button", "bind_event"}:
                        raise ValueError("action 必须是 setup_canvas、create_panel、create_image、create_text、create_button 或 bind_event。")
                    if "use_tmp" not in arguments:
                        arguments["use_tmp"] = True
                    for key, label in (
                        ("anchored_position", "anchoredPosition"),
                        ("size_delta", "sizeDelta"),
                        ("anchor_min", "anchorMin"),
                        ("anchor_max", "anchorMax"),
                        ("pivot", "pivot"),
                    ):
                        if key in arguments and arguments[key] is not None:
                            _validate_vec2(arguments[key], label)
                            arguments[f"has_{key}"] = True
                    if action == "bind_event":
                        for req_key in ("object_id", "target_object_id", "target_component", "method_name"):
                            if not (isinstance(arguments.get(req_key), str) and arguments[req_key].strip()):
                                raise ValueError(f"绑定事件（bind_event）时必须提供 {req_key}。")
                elif name == "unity_asset_import":
                    arguments = dict(arguments)
                    action = arguments.get("action")
                    if action not in {"info", "set_texture", "set_model", "move"}:
                        raise ValueError("action 必须是 info、set_texture、set_model 或 move。")
                    if not (isinstance(arguments.get("asset_path"), str) and arguments["asset_path"].strip()):
                        raise ValueError("请提供 Assets/ 开头的 asset_path。")
                    if action == "move":
                        if not (isinstance(arguments.get("destination_path"), str) and arguments["destination_path"].strip()):
                            raise ValueError("移动/重命名资产（move）时必须提供 destination_path。")
                    elif action == "set_texture":
                        has_any = any(
                            isinstance(arguments.get(k), str) and arguments[k].strip()
                            for k in ("texture_type", "sprite_mode", "filter_mode", "wrap_mode")
                        )
                        for num_key in ("pixels_per_unit",):
                            if num_key in arguments and arguments[num_key] is not None:
                                if type(arguments[num_key]) not in (int, float) or not math.isfinite(arguments[num_key]) or arguments[num_key] <= 0:
                                    raise ValueError("pixels_per_unit 必须是正数。")
                                arguments[f"has_{num_key}"] = True
                                has_any = True
                        if "max_size" in arguments and arguments["max_size"] is not None:
                            ms = _coerce_int(arguments["max_size"])
                            if ms is None or not (32 <= ms <= 8192):
                                raise ValueError("max_size 必须是 32～8192 的整数。")
                            arguments["max_size"] = ms
                            arguments["has_max_size"] = True
                            has_any = True
                        for bool_key in ("alpha_is_transparency", "srgb", "mipmap_enabled", "is_readable"):
                            if bool_key in arguments and arguments[bool_key] is not None:
                                if type(arguments[bool_key]) is not bool:
                                    raise ValueError(f"{bool_key} 必须是布尔值。")
                                arguments[f"has_{bool_key}"] = True
                                has_any = True
                        if not has_any:
                            raise ValueError("set_texture 请至少提供一项要修改的贴图导入设置。")
                    elif action == "set_model":
                        has_any = any(
                            isinstance(arguments.get(k), str) and arguments[k].strip()
                            for k in ("mesh_compression", "animation_type", "material_import_mode")
                        )
                        if "global_scale" in arguments and arguments["global_scale"] is not None:
                            if type(arguments["global_scale"]) not in (int, float) or not math.isfinite(arguments["global_scale"]) or arguments["global_scale"] <= 0:
                                raise ValueError("global_scale 必须是正数。")
                            arguments["has_global_scale"] = True
                            has_any = True
                        for bool_key in ("use_file_scale", "bake_axis_conversion", "add_collider", "is_readable", "import_cameras", "import_lights"):
                            if bool_key in arguments and arguments[bool_key] is not None:
                                if type(arguments[bool_key]) is not bool:
                                    raise ValueError(f"{bool_key} 必须是布尔值。")
                                arguments[f"has_{bool_key}"] = True
                                has_any = True
                        if not has_any:
                            raise ValueError("set_model 请至少提供一项要修改的模型导入设置。")
                elif name == "unity_preview_create_object":
                    _validate_vec3(arguments.get("position"), "局部坐标")
                elif name == "unity_preview_set_field":
                    arguments = dict(arguments)
                    raw_changes = arguments.get("changes")
                    if raw_changes is not None:
                        if not isinstance(raw_changes, list) or not (1 <= len(raw_changes) <= 32):
                            raise ValueError("changes 必须是包含 1～32 项修改的非空数组。")
                        default_obj = arguments.get("object_id")
                        default_comp = _coerce_int(arguments.get("component_index"))
                        normalized_changes = []
                        for idx, raw_item in enumerate(raw_changes, start=1):
                            if not isinstance(raw_item, dict):
                                raise ValueError(f"changes[{idx}] 必须是对象。")
                            item = dict(raw_item)
                            obj_id = item.get("object_id") if item.get("object_id") not in (None, "") else default_obj
                            if not isinstance(obj_id, str) or not obj_id.strip():
                                raise ValueError(f"changes[{idx}] 缺少 object_id。")
                            item["object_id"] = obj_id
                            raw_comp = item.get("component_index") if item.get("component_index") is not None else default_comp
                            comp_idx = _coerce_int(raw_comp)
                            if comp_idx is None or comp_idx < 0:
                                raise ValueError(f"changes[{idx}] 缺少有效的 component_index。")
                            item["component_index"] = comp_idx
                            if not isinstance(item.get("field"), str) or not item["field"].strip():
                                raise ValueError(f"changes[{idx}] 缺少字段名 field。")
                            has_value = "value" in item and item["value"] is not None
                            has_ref = "object_ref" in item and item["object_ref"] is not None
                            if not has_value and not has_ref:
                                raise ValueError(f"changes[{idx}] 请提供 value 或 object_ref。")
                            if has_ref:
                                if not isinstance(item["object_ref"], dict):
                                    raise ValueError(f"changes[{idx}] 的 object_ref 必须是对象。")
                                item["has_object_ref"] = True
                            normalized_changes.append(item)
                        arguments["changes"] = normalized_changes
                    else:
                        if not isinstance(arguments.get("object_id"), str) or not arguments["object_id"].strip():
                            raise ValueError("请提供 object_id 或批量 changes。")
                        comp_idx = _coerce_int(arguments.get("component_index"))
                        if comp_idx is None or comp_idx < 0:
                            raise ValueError("请提供有效的 component_index。")
                        arguments["component_index"] = comp_idx
                        if not isinstance(arguments.get("field"), str) or not arguments["field"].strip():
                            raise ValueError("请提供字段名 field。")
                        has_value = "value" in arguments and arguments["value"] is not None
                        has_ref = "object_ref" in arguments and arguments["object_ref"] is not None
                        if not has_value and not has_ref:
                            raise ValueError("请提供 value（标量/枚举）或 object_ref（对象/资产引用）。")
                        if has_ref:
                            if not isinstance(arguments["object_ref"], dict):
                                raise ValueError("object_ref 必须是对象。")
                            arguments["has_object_ref"] = True
                elif name == "unity_preview_transform":
                    arguments = dict(arguments)
                    any_part = False
                    for key, label in (("position", "局部位置"), ("euler", "局部旋转"), ("scale", "局部缩放")):
                        if key in arguments and arguments[key] is not None:
                            _validate_vec3(arguments[key], label)
                            arguments[f"has_{key}"] = True
                            any_part = True
                    if not any_part:
                        raise ValueError("请至少提供 position、euler 或 scale 之一。")
                elif name == "unity_preview_instantiate_prefab":
                    arguments = dict(arguments)
                    for key, label in (("position", "局部位置"), ("euler", "局部旋转")):
                        if key in arguments and arguments[key] is not None:
                            _validate_vec3(arguments[key], label)
                            arguments[f"has_{key}"] = True
                elif name == "unity_preview_reparent":
                    arguments = dict(arguments)
                    if "world_position_stays" not in arguments:
                        arguments["world_position_stays"] = True
                elif name == "unity_refresh":
                    arguments = dict(arguments)
                    wait_compile = arguments.pop("wait_for_compile", True)
                    timeout_s = _coerce_int(arguments.pop("timeout_seconds", 25))
                    if timeout_s is None or not (5 <= timeout_s <= 60):
                        timeout_s = 25
                    result = exchange(project, name, {})
                    if wait_compile is not False:
                        deadline = time.monotonic() + float(timeout_s)
                        time.sleep(0.6)
                        latest_console: dict | None = None
                        saw_reload_gap = False
                        while time.monotonic() < deadline:
                            try:
                                probe = exchange(project, "unity_console", {})
                                latest_console = probe
                                if not probe.get("compiling") and not probe.get("updating"):
                                    break
                            except (ValueError, OSError):
                                saw_reload_gap = True
                            time.sleep(0.5)
                        if latest_console is not None:
                            entries = latest_console.get("entries") or []
                            recent_errors = [
                                item for item in entries
                                if str(item.get("level", "")).lower() in {"error", "exception", "assert"}
                            ][-10:]
                            result = {
                                **result,
                                "waited_for_compile": True,
                                "domain_reloaded": saw_reload_gap,
                                "compiling": bool(latest_console.get("compiling")),
                                "updating": bool(latest_console.get("updating")),
                                "last_compilation": latest_console.get("last_compilation", ""),
                                "compilation_errors": int(latest_console.get("compilation_errors") or 0),
                                "compilation_warnings": int(latest_console.get("compilation_warnings") or 0),
                                "next_cursor": latest_console.get("next_cursor"),
                                "recent_errors": recent_errors,
                            }
                elif name == "unity_preview_set_active":
                    if type(arguments.get("active")) is not bool:
                        raise ValueError("请提供布尔值 active。")
                if name != "unity_refresh":
                    result = exchange(project, name, arguments)
            except EditorReplyError as exc:
                if str(exc) == "Unknown Unity operation.":
                    raise ValueError("请在对话工作目录重新安装 Unity MCP，并等待 Unity 编译。") from exc
                raise
        if name == "unity_selection":
            objects = result.get("objects")
            selected_count = result.get("selected_count")
            if selected_count is None:
                selected_count = 1 if result.get("target") else 0
            formatted = {
                "project": result.get("project"),
                "selected_count": selected_count,
                "scene": result.get("scene"),
                "scope": result.get("scope"),
                "object_id": result.get("object_id"),
                "hierarchy_path": result.get("target"),
                "hierarchy_path_index_meaning": "方括号中的数字表示从 0 开始的同级序号。",
                "selection": result.get("selection"),
            }
            if isinstance(objects, list):
                formatted["objects"] = objects
            if selected_count > 1:
                formatted["note"] = (
                    f"当前在 Unity 中同时选中了 {selected_count} 个对象；"
                    "可直接用 objects 中各自的 object_id、scope 和 scene 路径进行后续查询或编辑。"
                )
            elif selected_count == 0:
                formatted["note"] = "当前 Unity 编辑器未选中任何对象或资产。"
            result = formatted
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
    except (ValueError, TypeError) as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}


def main() -> None:
    project = Path(sys.argv[1]) if len(sys.argv) == 2 else None
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        request_id = None
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            request_id = request["id"]
            response = {"result": respond(request["method"], request.get("params") or {}, project)}
        except LookupError:
            response = {"error": {"code": -32601, "message": "Method not found"}}
        except (TypeError, ValueError, AttributeError):
            response = {"error": {"code": -32600, "message": "Invalid request"}}
        print(json.dumps({"jsonrpc": "2.0", "id": request_id, **response}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
