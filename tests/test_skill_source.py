"""Syntax-structure sanity check only. This is NOT an Allegro runtime test."""

from pathlib import Path
import re


def test_skill_balanced_delimiters():
    text = (
        Path(__file__).resolve().parents[1] / "skill" / "export_viewbrd.il"
    ).read_text(encoding="utf-8")
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|;[^\n]*|[()\[\]]', text)
    stack = []
    for token in tokens:
        if token.startswith(('"', ";")):
            continue
        if token in ("(", "["):
            stack.append(token)
        else:
            assert stack.pop() == {")": "(", "]": "["}[token]
    assert not stack
    assert "procedure(vbExport(filename)" in text
    # Keep the bridge read-only.
    for name in (
        "axlDBCreate",
        "axlDeleteObject",
        "axlSaveDesign",
        "axlDBChange",
        "axlTransformObject",
    ):
        assert name not in text
