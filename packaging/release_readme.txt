HarnessWK (Windows 独立版) 使用说明
====================================

一、首次运行
1. 请将整个压缩包完整解压到任意本地文件夹（不要在压缩软件内直接双击运行，也不要单独拷贝 HarnessWK.exe 脱离 _internal 文件夹）。
2. 双击运行 HarnessWK.exe。
3. 若 Windows 弹出“Windows 已保护你的电脑”提示（未签名应用常见提示），点击「更多信息」→「仍要运行」即可。
4. 首次打开后，点击左下角「设置 → 模型」，配置你的 API 服务商、接口地址与密钥，保存即可开始使用。

二、Unity 协同开发
1. 新建专属 Agent（推荐），在会话顶部选择 Unity 项目根目录（包含 Assets、Packages、ProjectSettings）。
2. 在右上角打开「Unity 工具」→ 点击「安装 Unity MCP」→ 切回 Unity 编辑器等待编译完成 → 点击「检测连接」。
3. 建议在 Unity 项目的 .gitignore 中忽略 Assets/HarnessWK/、Assets/HarnessWK.meta 与 HarnessWK_WorkLog.md。

三、后续升级（不会丢失数据）
- 聊天记录、Agent 配置与 API 密钥默认保存在：
  %LOCALAPPDATA%\HarnessWK\.harnesswk
- 收到新版压缩包后，关闭正在运行的 HarnessWK.exe，直接用新版 HarnessWK 文件夹覆盖旧版即可无缝升级。
- 如需便携模式（数据随目录携带），只需在 HarnessWK.exe 同级目录手动新建一个名为 .harnesswk 的空文件夹即可。

四、排障
- 可在「设置 → 关于」一键打开数据目录或复制运行环境信息；独立包启动日志位于数据目录下的 desktop.log。
