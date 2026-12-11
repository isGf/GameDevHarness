# HarnessWK Windows 独立包打包与维护指南

## 1. 一键构建

在项目根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

如需同时产出可分发的 ZIP 归档（`dist\HarnessWK-win64-<version>.zip`）：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Zip
```

构建脚本会自动完成：
1. 运行全量 `pytest` 单元与集成测试（可用 `-SkipTests` 跳过）；
2. 若缺少 `packaging\HarnessWK.ico`，用 `generate_icon.py` 生成多分辨率图标；
3. 使用 `packaging\HarnessWK.spec` 以 `onedir` + 无控制台模式构建 `dist\HarnessWK\HarnessWK.exe`；
4. 对产出的 `HarnessWK.exe` 执行自动冒烟测试（验证 `--unity-relay` STDIO MCP 协议与 `--shell-gate` 门控子进程）。

## 2. 数据目录与升级策略

`HarnessWK.exe` 按以下优先级确定数据根目录（存放 `.harnesswk/` 数据库、密钥、MCP 配置、技能池和默认 Agent 目录）：

1. 显式命令行参数：`HarnessWK.exe --workspace D:\your\dir`
2. 环境变量：`HARNESSWK_DATA_DIR`
3. 便携模式：若 `HarnessWK.exe` 同级目录存在 `.harnesswk\` 文件夹，则直接使用该目录
4. **默认（推荐，升级安全）**：`%LOCALAPPDATA%\HarnessWK\`（即 `C:\Users\<用户名>\AppData\Local\HarnessWK\.harnesswk`）

**版本升级**：直接替换整个 `HarnessWK\` 程序目录即可，用户数据（配置档案、加密密钥、MCP、会话和 Agent）保留在 `%LOCALAPPDATA%\HarnessWK\.harnesswk`，不受覆盖影响。

**从源码开发模式迁移旧数据**：若之前通过 `python -m harness.desktop.app` 运行过，只需把项目目录下的 `.harnesswk` 文件夹复制到 `%LOCALAPPDATA%\HarnessWK\.harnesswk`（或以便携模式放到 `dist\HarnessWK\.harnesswk`），原有模型配置、API 密钥和自建 Agent 会直接继承。

## 3. 长期维护注意事项

- **不要切换为 `onefile`**：内置 `Unity MCP`（`--unity-relay`）和 Windows Shell 门控（`--shell-gate`）通过复用 `HarnessWK.exe` 启动轻量内部子进程，使用 `onedir` 可保证毫秒级拉起且避免重复解压到 `%TEMP%`。
- **新增动态导入依赖**：若后续新增了运行期反射加载的库，在 `packaging\HarnessWK.spec` 的 `hiddenimports` 或 `collect_all` 中补充即可。
- **排障日志**：无控制台模式下的异常和启动日志自动写入 `<数据根目录>\.harnesswk\desktop.log`（超过 2 MiB 自动轮转）。
