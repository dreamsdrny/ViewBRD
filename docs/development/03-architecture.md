# 03 · 架构与接口开发文档

版本：0.4.0。此文档描述实际代码结构，不把规划当已完成。

## 分层架构

```mermaid
flowchart TD
    Boot[runtime/bootstrap 启动] --> UI[ui/main_window 与 canvas]
    UI --> Loader[services/loading Qt worker]
    UI --> Queries[services/queries 纯查询]
    Loader --> Router[services/board_io 路由]
    Router --> JSON[importers/board_json]
    Router --> KiCad[importers/kicad]
    Router --> Import[importers/allegro 进程与缓存]
    Import --> Parser[项目内 C++ parser]
    Import --> Geometry[importers/allegro_geometry]
    Geometry --> Domain[domain Board/Layer/Entity]
    Loader --> Renderer[rendering/native ctypes]
    Renderer --> CPP[native/renderer.cpp]
    UI --> Resources[runtime/resources]
```

Domain 只有标准库。Importers 不允许依赖 Qt/窗口；services/queries 与 board_io 是纯 Python；services/loading 是明确的 Qt 工作线程适配。Rendering 只负责 C++ 图元和帧缓冲，Canvas 只负责视角/显示交互。`app.py` 等顶层模块为旧 API 兼容层，不继续添加新业务。

## 目录与所有权

```text
src/viewbrd/
  domain/       模型、公共错误
  importers/    JSON、KiCad、Allegro 系统适配与几何适配
  services/     文件路由、BoardIndex、属性格式、后台加载
  rendering/    C++ ABI 桥接与资源生命期
  ui/           主窗口、画布、主题
  runtime/      启动、资源定位、可写用户目录
native/
  renderer.cpp  自有软件光栅器、BVH 和拾取
  allegro/      自有解析 CLI/标准库兼容层
third_party/kicad_allegro/  原样固定版本 GPL 解析源码
packaging/      启动器、PyInstaller spec、版本资源、运行许可证
legacy/         历史厂商工具 adapter，不参与产品运行
docs/development/ 当前开发文档
```

## 模型契约

- Board: name/layers/objects/source/warnings。
- Layer: ID 唯一，color 为 #RRGGBB，visible 为显示状态；kind 如 copper/outline/mask/paste/technical。
- Entity: object ID 全局唯一；kind 为 outline/polygon/track/pad/via/component/silk/text。
- 世界长度固定 mm，X 右/Y 上，正角逆时针；底面视图只是镜像观察，不改变模型坐标。
- points 若存在，为已变换世界坐标，不再次应用 rotation。
- holes 是 void 环；多层 pad/via 是逐层实例。实体 x/y 与 points 的关系必须由 adapter 明确。
- drill 只表达当前支持的中心圆孔，不将槽孔伪造为圆孔。

完整 JSON 字段见 [data-format](../data-format.md)。

## 文件路由和解析协议

`load_board(path, native_brd=True, progress=None, cancelled=None, refresh=False)` 是统一入口：文件大小限制 256 MB、精确剥除 UTF-8 BOM、文件头识别，然后加载 JSON/KiCad/独立 BRD。

原生 BRD 流程：

1. 冻结源字节并哈希，不写原板。
2. 校验独立缓存键（源字节 + parser EXE SHA-256 + ADAPTER_VERSION）。
3. 唯一临时目录、STDIN/STDOUT 文件句柄；只执行项目内 parser。
4. 独立进程 120 秒超时；取消仅杀当前子进程，不杀其他应用。
5. C++ raw protocol `viewbrd-allegro-raw-1` → geometry adapter。
6. 公共 JSON 校验 → 完整 Board → 原子发布缓存。

失败不会回退同名 JSON、Extracta 或安装版 KiCad。`native_brd=False` 是旧显式 sidecar 测试兼容，不是 UI 运行模式。

版本调整规则：改变几何映射/缓存语义须增加 ADAPTER_VERSION；改变 C++ raw 输出结构时须调整 schema 并更新对应适配和测试。

## UI 加载与线程生命期

`BoardLoader` 在 QThread 中完成 Board + 新 NativeRenderer 场景准备，发出 ready(board, renderer)；原视图直到成功交接前保留。GUI 主线程设置 canvas，释放旧 renderer。取消或异常时工作线程释放未交接的 renderer。

关闭窗口时若 worker 未结束：请求 interruption，暂时拒绝关闭，在 finished 后再关闭，防止 `QThread destroyed while running`。新文件请求会取消旧任务，旧任务结束后加载排队的最新请求。

NativeRenderer 不应同时被 UI 渲染和工作线程修改；本实现用全新 renderer 构建并转移所有权。新增后台功能必须保持此规则。

## 渲染 ABI

当前 v0.5 `vb_version() == 3`（v0.4 为 2），新增批量候选拾取。主要接口：

| 接口 | 功能 |
|---|---|
| vb_create / vb_destroy / vb_clear | Scene 分配/释放/清理 |
| vb_add | 上传 points、ring offsets、对象/层/Net ID、线宽、填充标志 |
| vb_finalize | 构建 BVH 索引 |
| vb_render | 输出 uint32 RGB32 帧，按可见层、选择、Net 和相机渲染 |
| vb_pick | 世界坐标拾取并返回 Python objects 数组索引 |
| vb_pick_many | 世界坐标拾取重叠候选，按当前层/类型/面积/索引稳定排序 |
| vb_style / vb_recolor / vb_pick_filter | 当前层、铜皮模式、颜色与拾取过滤 |

object 数组索引不等于 object.id；排序上传时仍保留原索引。C++ 完成填充/抗锯齿/拾取；Qt 叠加文字、比例尺、测量。缓存 key 需覆盖所有影响几何显示的状态，颜色修改后显式 invalidate。

## 资源路径和可写数据

`runtime/resources.py` 统一管理：

| 模式 | 二进制 | 文档/许可 |
|---|---|---|
| 源码开发 | 项目/build | 项目目录 |
| PyInstaller 便携 | sys._MEIPASS/bin | sys._MEIPASS |

不以当前工作目录定位任何 DLL/EXE。可写缓存和日志默认 `%LOCALAPPDATA%/ViewBRD`，测试可用 `VIEWBRD_DATA_DIR` 重定向；不写发布目录或 `_internal`。QSettings 保存窗口布局、单位及最近文件，是用户状态，不跟源码发布。

## 错误与日志

- BoardError：损坏/不支持/无效几何。
- ImportCancelled：正常取消，不当成制造数据错误弹窗。
- Native startup error：解析/DLL 缺失或 ABI 不一致。
- 日志：`user_data_dir()/logs/viewbrd.log`；不主动上传设计。导入 warnings 显示近似/缺失项，不静默隐藏。
- Qt worker 导入异常记录 traceback；正常取消不记录为故障。日志可能包含文件路径和导入错误，按设计数据安全要求管理。

## 后续接口边界

新 importer 加在 importers + router；网络/测量业务加在 services；新的渲染方法需 ABI 和 native 测试一起改；widgets 放 ui。未来的编辑/DFM 应新增事务/规则服务，不直接改 parser raw blocks。当前没有编辑事务、GPU、3D 或制造级间距保证。

v0.5 新增 `services/measurement.py`（GEOS 几何与缓存）、`measurement_worker.py`（后台测量）、`quality.py`（报告）、`exports.py`（UTF-8 CSV），以及 raw 校验/曲线原语模块。Board 的 `import_report` 为可选元数据，随 JSON/缓存往返；旧 JSON 默认未知质量，不伪造验证通过状态。
