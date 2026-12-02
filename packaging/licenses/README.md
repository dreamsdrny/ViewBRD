# 运行依赖的开源声明

ViewBRD 使用 PySide6 / Shiboken / QtCore / QtGui / QtWidgets 动态库。PySide6_Essentials 6.12.0 的发行元数据声明 `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`；本项目不要求商业 Qt 许可。

该 wheel 的许可证目录只附带商业许可文字，并不覆盖其开源选项，因此本目录另外保留 Qt 上游 LGPLv3、GPLv3 与例外原文。源代码获取地址与准确版本：

- Qt 6.12.0：https://code.qt.io/cgit/qt/qtbase.git/tag/?h=v6.12.0
- Qt 源码归档：https://download.qt.io/official_releases/qt/6.12/6.12.0/single/
- Qt for Python 6.12.0：https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.12.0
- PySide6 开源许可说明：https://doc.qt.io/qtforpython-6/licenses.html

DLL 采用动态目录分发，可按 Qt 兼容 ABI 替换以调试修改版；本包不做禁止逆向调试/替换库的限制。对外再次分发时需履行所选择 LGPL/GPL 条款，以及 Qt 捆绑第三方组件的对应源码/告知义务。此说明不替代法律审查。

Python 运行时 LICENSE、PyInstaller bootloader 例外和 wheel 自带文字由打包脚本附入 `licenses/`。本项目源码包提供 ViewBRD 与集成的 KiCad 解析核心源码；通用 Qt/Python 工具链通过上述上游获取，未声称由本项目原创。
