# 05 · v0.4 验收记录

> 本文下文保留 v0.4 历史基线。**当前 v0.5** 另增加边缘测量/质量/CSV 的测试及冻结 GEOS 自测；新结果见 `docs/v0.5-inspection.md` 与本轮 `build/release-smoke/report.json`。发布主程序和 ZIP 已按新版本生成后才能视为验收完成。

本轮已完成代码回归与复制后 frozen EXE 验收；截图和 JSON 报告保存在 `build/release-smoke/`。中间构建成功不等于交付完成，下面仅记录实际执行结果。

环境：Windows x64 / Python 3.12 / Qt/PySide 6.12 / Zig 0.13。当前未在独立干净 Windows 虚拟机测试，也未对程序进行商业代码签名。

验收命令：

```powershell
uv run pytest -q
uv run ruff check src/viewbrd --select F
uv run python -m compileall -q src scripts tests
uv run python scripts/package_windows.py
uv run python scripts/smoke_release.py --brd "D:/your-board.brd"
```

原板只读、独立 EDA 约束、源码版权哈希、加载取消、冻结资源路径、JSON/KiCad、C++ ABI 与 Qt 交互必须继续成立。当前制造几何限制没有因重构改变。

## 实际结果

| 检查 | 结果 |
|---|---|
| pytest | **86 passed** |
| Ruff F 规则（未定义/未使用等） | All checks passed |
| Python compileall | 成功 |
| C++ renderer 与 Allegro parser 重新构建 | 成功 |
| PyInstaller 6.22.3 / Python 3.12.13 | Windows GUI EXE 构建成功 |
| 冻结欢迎页、演示板、KiCad | 退出码 0，PNG 输出有效 |
| 真正 Windows Qt 桌面平台插件 | 退出码 0，desktop-welcome.png 有效 |
| 冻结损坏 BRD | 退出码 2，无“成功截图”、未假加载 |
| 冻结真实 FPGA BRD（强制冷解析） | 退出码 0，原板 SHA-256 未变 |
| 解压交付 source.zip 后重新编译 | renderer DLL 与 parser EXE 成功 |
| 解压源码目录中的完整测试 | **86 passed**，不使用工作区项目源码 |

真实输入为本机已有 `HSD_FPGA_final.brd`：8 铜层、380 器件、481 网络，约 52,573 对象。其所在 Cadence 安装目录仅是数据来源，没有启动厂商工具，未复制进发布包或源代码包。

发布自测条件：复制整个目录到临时中文路径，从目录外使用 EXE 绝对路径启动，PATH 为空，Python/EDA 环境变量清除，独立用户目录和全新缓存。测试运行的是 `ViewBRD.exe`，未调用外部 Python 解释器。

## 最终产物位置

- 可执行目录：`dist/ViewBRD/ViewBRD.exe`（必须保留 `_internal`）。
- 便携包：`release/ViewBRD-0.4.0-windows-x64.zip`。
- GPL 对应源码：`release/ViewBRD-0.4.0-source.zip`。
- 完整文件字节数和 SHA-256：`release/manifest.json`、`release/SHA256SUMS.txt`。
- 隔离验证报告：`build/release-smoke/report.json`。
- 源码重建报告：`build/release-smoke/source-rebuild.json`。

每次更新文档/源码后需重新运行打包脚本，让 source.zip 与执行程序版本对应；校验文件由脚本最终生成，不手工复制旧哈希。

## 不等于已经验证

- 另一台从未装过 Python 的 Windows 机器或干净虚拟机。
- Windows ARM、Linux/macOS 或 Windows 7。
- 所有版本真实 BRD，尤其负片铜、槽孔及未知 padstack。
- 制造间距/DRC/DFM、编辑、3D。
- 商业签名、安装器、自动升级或企业白名单。

PyInstaller 的警告文件仅出现条件性的 POSIX/Java/旧 Python 名称（pwd/grp/fcntl 等），不是 Windows 所需模块缺失；实际 frozen EXE 测试已通过。正式分发仍建议企业 IT 安全与许可证审查。

解压源码首轮编译时出现 Zig 0.13 附带 libunwind 的 `dllexport` 重声明警告，未出现在本项目解析/渲染源码中，不是构建失败；两个产物和 86 项测试均通过。未为了消除工具链警告修改第三方解析核心。
