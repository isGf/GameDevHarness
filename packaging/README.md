# GameDevHarness Windows 独立包打包与维护指南

## 1. 一键构建

在项目根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

如果只需要本地目录、不打 ZIP（例如快速自测）：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -NoZip
```

构建脚本会自动完成：
1. 运行全量 `pytest` 单元与集成测试及离线 Unity C# 编译校验（可用 `-SkipTests` 跳过）；
2. 若缺少 `packaging\GameDevHarness.ico`，用 `generate_icon.py` 生成多分辨率图标；
3. 使用 `packaging\GameDevHarness.spec` 以 `onedir` + 无控制台模式构建 `dist\GameDevHarness\GameDevHarness.exe`；
4. 对产出的 `GameDevHarness.exe` 执行自动冒烟测试（验证 `--unity-relay` STDIO MCP 协议、`--shell-gate` 门控子进程与本地服务）；
5. 写入 `使用说明.txt` 并生成 `dist\GameDevHarness-v<version>-<YYYYMMDD>-win64.zip`。

## 2. 数据目录与升级策略

`GameDevHarness.exe` 按以下优先级确定数据根目录（存放 `.gamedevharness/` 数据库、密钥、MCP 配置、技能池和默认 Agent 目录）：

1. 显式命令行参数：`GameDevHarness.exe --workspace D:\your\dir`
2. 环境变量：`GAMEDEVHARNESS_DATA_DIR`（兼容旧版 `HARNESSWK_DATA_DIR`）
3. 便携模式：若 `GameDevHarness.exe` 同级目录存在 `.gamedevharness\`（或旧版 `.harnesswk\`）文件夹，则直接使用该目录并自动迁移
4. **默认（推荐，升级安全）**：`%LOCALAPPDATA%\GameDevHarness\`；若本机尚未建立该目录但已存在旧版 `%LOCALAPPDATA%\HarnessWK\.harnesswk`，启动时会自动迁移为 `%LOCALAPPDATA%\GameDevHarness\.gamedevharness`，确保老用户升级无痛继承全部会话、Agent 与密钥。

**版本升级**：可在「设置 → 关于」一键更新，或直接替换整个 `GameDevHarness\` 程序目录，用户数据保留在独立数据目录中不受覆盖影响。

**从源码开发模式迁移旧数据**：若之前通过 `python -m harness.desktop.app` 运行过，只需把项目目录下的 `.gamedevharness`（或 `.harnesswk`）文件夹复制到 `%LOCALAPPDATA%\GameDevHarness\.gamedevharness`（或以便携模式放到 `dist\GameDevHarness\.gamedevharness`），原有模型配置、API 密钥和自建 Agent 会直接继承。

## 3. 长期维护注意事项

- **不要切换为 `onefile`**：内置 `Unity MCP`（`--unity-relay`）和 Windows Shell 门控（`--shell-gate`）通过复用 `GameDevHarness.exe` 启动轻量内部子进程，使用 `onedir` 可保证毫秒级拉起且避免重复解压到 `%TEMP%`。
- **新增动态导入依赖**：若后续新增了运行期反射加载的库，在 `packaging\GameDevHarness.spec` 的 `hiddenimports` 或 `collect_all` 中补充即可。
- **排障日志**：无控制台模式下的异常和启动日志自动写入 `<数据根目录>\.gamedevharness\desktop.log`（超过 2 MiB 自动轮转）。
