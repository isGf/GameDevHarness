GameDevHarness (Windows 独立版) 快速上手
=========================================

项目主页：https://github.com/isGf/GameDevHarness

一、启动与配模型
1. 完整解压整个压缩包，双击 GameDevHarness.exe（不要把 exe 单独拖出来）。
   若 Windows 弹出安全拦截，点「更多信息 → 仍要运行」。
2. 点左下角「设置 → 模型」：选服务商、填接口地址和 API Key → 点「获取模型列表」添加模型（或手动输入模型 ID）→ 点「测试连通性」→ 点「保存并应用」。
   思考强度可在对话底部的模型选择卡片里随时切换。

二、连接 Unity / Blender
1. Unity：左侧点「+ 新建」选「Unity 开发助手」模板 → 对话顶部选 Unity 项目根目录 → 点顶部 Unity 状态胶囊展开面板 → 点「安装 Unity MCP」→ 等 Unity 编译后点「检测连接」变绿即可。
2. Blender（4.2–5.2+ LTS）：左侧点「+ 新建」选「Blender 建模助手」模板（也可在现有 Agent 的「配置 → MCP」同时勾选 Unity + Blender）→ 点顶部 Blender 胶囊展开面板 → 点「安装 Blender MCP」→ 点「启动 Blender」即可自动连上。
   * 团队项目建议在 .gitignore 中忽略：Packages/com.gamedevharness.unity/、GameDevHarness_WorkLog.md。

三、升级与数据
- 新安装默认把数据存在 %LOCALAPPDATA%\GameDevHarness\.gamedevharness；若本机已有旧版 HarnessWK 数据（%LOCALAPPDATA%\HarnessWK\.harnesswk），启动后会自动迁移，历史数据不会丢。
- 后续可在「设置 → 关于」一键在线升级，或关闭程序直接覆盖文件夹，数据不会丢。
- 便携模式：在 GameDevHarness.exe 同级新建一个空的 .gamedevharness 文件夹。
- 遇到问题可在软件里直接问「默认 Agent」，或在「设置 → 关于」打开数据目录查看 desktop.log。
