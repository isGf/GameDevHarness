GameDevHarness (Windows 独立版) 快速上手
=========================================

项目主页：https://github.com/isGf/GameDevHarness

一、启动与配模型
1. 完整解压整个压缩包，双击 GameDevHarness.exe（不要把 exe 单独拖出来）。
   若 Windows 弹出安全拦截，点「更多信息 → 仍要运行」。
2. 点左下角「设置 → 模型」：选服务商、填接口地址和 API Key → 点「获取模型列表」添加模型（或手动输入模型 ID）→ 点「测试连通性」→ 点「保存并应用」。
   思考强度可在对话底部的模型选择卡片里随时切换。

二、连接 Unity 项目（3 步）
1. 左侧顶部点「+ 新建」，模板选「Unity 开发助手」点「创建」（会自动装好 unity-development 技能并预注册/授权本机 Unity MCP；内置「默认 Agent」不能连 Unity）。
2. 对话顶部点「选择工作目录」，选 Unity 项目根目录（含 Assets / Packages / ProjectSettings），右上角选项卡会出现「Unity」。
3. 打开右上角「Unity」选项卡 → 点「安装 Unity MCP」（把插件装进 Packages/com.gamedevharness.unity/）→ 切回 Unity 等编译完成 → 点「检测连接」，变绿即可使用。
   * 如需只开放部分工具：点 Agent 下拉框右侧齿轮图标 →「MCP」取消不需要的工具并保存即可。
   * 团队项目建议在 .gitignore 中忽略：Packages/com.gamedevharness.unity/、GameDevHarness_WorkLog.md。

三、升级与数据
- 新安装默认把数据存在 %LOCALAPPDATA%\GameDevHarness\.gamedevharness；若本机已有旧版 HarnessWK 数据（%LOCALAPPDATA%\HarnessWK\.harnesswk），启动后会自动迁移，历史数据不会丢。
- 后续可在「设置 → 关于」一键在线升级，或关闭程序直接覆盖文件夹，数据不会丢。
- 便携模式：在 GameDevHarness.exe 同级新建一个空的 .gamedevharness 文件夹。
- 遇到问题可在软件里直接问「默认 Agent」，或在「设置 → 关于」打开数据目录查看 desktop.log。
