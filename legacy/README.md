# 已停用的历史导入实现

这里保留 v0.2 的 Extracta 导入代码供对照，不属于 v0.3 的运行路径。GUI、`io.py`、后台 loader、构建/启动脚本均不导入该模块，也不扫描 Cadence 安装目录。

不要将这里的历史调用接回独立解析路径。当前入口为 `src/viewbrd/allegro.py`，内置 C++ 解析代码位于 `third_party/kicad_allegro/convert` 和 `native/allegro`。
