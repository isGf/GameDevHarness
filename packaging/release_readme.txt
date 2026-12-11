HarnessWK (Windows 独立版) 快速上手
====================================

项目主页：https://github.com/isGf/HarnessWK

一、启动与配模型
1. 完整解压整个压缩包，双击 HarnessWK.exe（不要把 exe 单独拖出来）。
   若 Windows 弹出安全拦截，点「更多信息 → 仍要运行」。
2. 点左下角「设置 → 模型」：选服务商、填接口地址和 API Key → 点「获取模型列表」添加模型（或手动输入模型 ID）→ 点「测试连通性」→ 点「保存并应用」。

二、连接 Unity 项目（4 步）
1. 左侧顶部点「+ 新建」创建一个自建 Agent 并切换过去（默认 Ha..wk Agent 不能连 Unity）。
2. 点该 Agent 下拉框右侧的齿轮图标 →「技能」→ 安装内置的 unity-development。
3. 对话顶部点「选择工作目录」，选 Unity 项目根目录（含 Assets / Packages / ProjectSettings），右上角选项卡会出现「Unity」。
4. 打开右上角「Unity」选项卡 → 点「安装 Unity MCP」→ 切回 Unity 等编译完成 → 点「检测连接」，变绿即可使用。
   * 点「安装 Unity MCP」会自动完成左下角「设置 → MCP 连接」的注册并全选 20 个工具，不用再去设置里手动添加。
   * 如需只勾选部分工具：先到左下角「设置 → MCP 连接」点「添加 Unity MCP」，再到 Agent 齿轮图标 →「MCP」按需勾选。
   * 团队项目建议在 .gitignore 中忽略：Assets/HarnessWK/、Assets/HarnessWK.meta、HarnessWK_WorkLog.md。

三、升级与数据
- 数据默认存在 %LOCALAPPDATA%\HarnessWK\.harnesswk，升级时关闭程序直接覆盖文件夹即可，数据不会丢。
- 便携模式：在 HarnessWK.exe 同级新建一个空的 .harnesswk 文件夹。
- 遇到问题可在软件里直接问默认助手，或在「设置 → 关于」打开数据目录查看 desktop.log。
