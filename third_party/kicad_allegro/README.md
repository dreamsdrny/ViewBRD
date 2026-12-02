# KiCad 独立 Allegro 解析源码（固定版本）

本目录是 GPL 第三方源码，不是 Cadence 文件。

上游修订、每个文件的原始路径及 SHA-256 见 `UPSTREAM.json`；源码原版权头和 `AUTHORS.txt` 保留。此目录中上游源码未修改；构建时 `native/allegro/parser_compat.py` 在生成副本上增加受限的 0x36/0x11 兼容处理，标准库兼容及 ViewBRD 桥接也位于 `native/allegro/`。

构建：`uv run python scripts/build_allegro.py`，不需要 wxWidgets、安装版 KiCad、Cadence 或授权服务器。

`scripts/fetch_allegro_source.py` 可重新获取同一固定版本以审计来源；**正常构建和运行不需要访问网络获取这些源码**。首次安装 Python/PySide/构建工具仍可能需要网络。

许可细节见 `LICENSE`、`LICENSE.GPLv3` 和根目录 `THIRD_PARTY.md`。
