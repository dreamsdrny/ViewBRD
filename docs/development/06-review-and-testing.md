# 06 · v0.7 代码检查、对照依据与测试流程

## 范围与边界

先检查 Git 工作区为空，再梳理 `src/`、`native/`、`scripts/`、`tests/`、`packaging/`、
`legacy/`、`skill/`、`third_party/` 的代码路径、运行依赖和测试。
业务链为输入校验 → 后台导入/项目内解析进程 → mm 模型 → C++ BVH/光栅化 → Qt 交互。
`legacy/cadence_extracta.py` 不在正常运行路径，可选 SKILL 不是启动依赖。
第三方解析核心保留固定修订及 SHA-256，不盲改未经验证的二进制布局。

`validate_project.py` 为以上代码生成逐文件行数和 SHA-256，存入实际报告
`build/validation/report.json` 的 `source_inventory`。清单代表纳入检查的范围，
**不代表第三方格式、所有分支、所有版本或整个程序已经被证明无缺陷**。
上游 `allegro_builder.cpp` 只是未编译参考，不能把其功能当成本项目已实现。

## 实际对照

启动指定 Allegro Free Physical Viewer 17.4 (S030)，打开本机已有八层实板。
观察左侧 Visibility 的 On/Off/Last、板层/对象列，右侧 Find 选择过滤及工具栏。
不复制没有对应导入数据的无效开关，不伪造 DRC、介质层或完整原厂能力。
本机证据 `build/review/`：`cadence-reference.png`、`cadence-real.png`、`before.png`、
`after-tabs.png`。实板截图不进入分发源码/运行包。

## 发现及处理

| 位置 | 问题 | 修复/验证 |
|---|---|---|
| `ui/display_panel.py` | 空层影响全部状态；两个列表挤占高度 | 按实际对象聚合、分页；Qt 鼠标/键盘/小屏测试 |
| `ui/main_window.py` | 显示与拾取过滤混淆；缺 Last | 明确说明、右侧 Find；快照恢复、菜单同步测试 |
| `ui/main_window.py` | 当前层/选中行/新板状态不同步 | 同步选择，清除旧过滤/模式/镜像；回归测试 |
| `importers/kicad.py` | 未显示槽孔可参与测量 | 标记受阻，验证拒绝 |
| `services/quality.py` | 已允许 null 计数却无法格式化 | 空值、JSON 往返及报告回归 |
| `runtime/bootstrap.py` | 自测继承/保存用户布局 | 自测使用独立窗口状态 |
| 版本/打包 | 多版本文档混写，缺一键验收 | 统一入口、版本测试、日志/JUnit/发布串联 |

## 分层测试

1. 两套 C++ 从项目/固定上游源码重建，不调用厂商程序。
2. compileall + Ruff F：语法、未定义/未使用导入。
3. pytest：模型/导入/坏数据、缓存/取消、C++ 像素/拾取、Qt、测量、CSV、来源许可。
4. GUI 自测：显示/原生拾取、单层、恢复默认、Last、键盘、Find、图标/截图。
5. 可选实板：无厂商环境、冷解析、原文件哈希不变、统计和 30 帧性能。
6. PyInstaller 后复制到中文临时目录，清空 PATH/EDA/Python 环境，验证欢迎页、Windows
   平台插件、演示、KiCad、损坏 BRD、GEOS/CSV、GUI 自测和可选真实 BRD。
7. 解压 source.zip，重编原生文件并执行测试。使用开发机依赖，**不是新机器部署测试**。

任何步骤非零即停止；实际日志和机器报告是结果依据，不沿用旧版测试结论。
命令及手动步骤见 [v0.7 说明](../evan-view-0.7.md)。

## 未解决风险

- `main_window.py` 仍较大，后续适合抽离控制器，不能在改 UI 时盲目改写逆向解析。
- 更多 BRD 版本/复杂 padstack 仍需授权实板对照；负片铜层不能用于测量签核。
- 解析进程超时/取消不是完整操作系统沙箱，也不等于全面模糊测试认证。
- 旧 QDragEnterEvent 构造器有一条弃用警告，不影响本轮功能测试。
- 未签名、未在独立干净 Windows 虚拟机验收；SKILL 未实跑；不承诺厂商功能完全一致。
