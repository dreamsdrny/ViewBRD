"""Errors shared by format adapters and application services."""


class BoardError(ValueError):
    """Invalid, unsupported, or incomplete PCB data."""


class ImportCancelled(BoardError):
    pass


class CadenceExportRequired(BoardError):
    """Legacy explicit sidecar-only mode; never used by normal BRD loading."""

    def __init__(self, path):
        self.path = path
        super().__init__(
            "此次调用显式禁用了原生 BRD 解析（native_brd=False），且没有旁路 JSON。\n"
            "正常打开请启用项目内独立解析器（默认开启），不需要 Cadence 软件。"
        )
