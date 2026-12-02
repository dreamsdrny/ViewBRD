"""Synthetic regression tests for the 17.4 0x36/0x11 definition table."""

from pathlib import Path
import subprocess
import sys

import pytest

from viewbrd.allegro import convert_raw
from test_standalone import raw_board

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "native/allegro"))
from parser_compat import make_parser_source


@pytest.fixture(scope="module")
def definition_parser(tmp_path_factory):
    work = tmp_path_factory.mktemp("allegro-definition")
    source = ROOT / "third_party/kicad_allegro"
    generated = work / "parser.cpp"
    make_parser_source(source / "convert/allegro_parser.cpp", generated)
    harness = work / "harness.cpp"
    harness.write_text(
        r'''
#include "convert/allegro_parser.h"
#include <cstdint>
#include <string>
#include <vector>
using namespace ALLEGRO;
int main(int argc, char** argv) {
    const std::string mode = argc > 1 ? argv[1] : "normal";
    unsigned magic = mode == "other-magic" ? 0x00140903 : 0x00140902;
    std::vector<uint8_t> bytes(4 + 36 + 2 * 1600 + 12, 0);
    auto put = [&](size_t p, uint32_t value) {
        for (int i = 0; i < 4; ++i) bytes[p+i] = (value >> (8*i)) & 0xff;
    };
    put(0, magic);
    bytes[4] = 0x36; bytes[6] = 0x11;
    put(8, 0x1234); put(20, 2); put(24, 1);
    bytes[40 + 1599] = 0xa5;
    bytes[40 + 2 * 1600] = 0x21; put(44 + 2 * 1600, 12);
    put(48 + 2 * 1600, 0x5678);
    if (mode == "truncated") bytes.resize(4 + 36 + 1599);
    FILE_STREAM stream(bytes.data(), bytes.size()); stream.Seek(4);
    BLOCK_PARSER parser(stream, mode == "newer" ? FMT_VER::V_175 : FMT_VER::V_174);
    bool end = false;
    try {
        auto block = parser.ParseBlock(end);
        if (!block || block->GetKey() != 0x1234 || stream.Position() != 40 + 2 * 1600)
            return 2;
        auto next = parser.ParseBlock(end);
        return next && next->GetKey() == 0x5678 && stream.Position() == bytes.size() ? 0 : 3;
    } catch (...) { return 1; }
}
''',
        encoding="utf-8",
    )
    exe = work / ("test.exe" if sys.platform == "win32" else "test")
    subprocess.run(
        [
            sys.executable, "-m", "ziglang", "c++", "-std=c++20", "-O0",
            "-I", str(ROOT / "native/allegro/compat"), "-I", str(source),
            str(generated), str(source / "convert/allegro_db.cpp"), str(harness),
            "-o", str(exe),
        ],
        check=True,
        capture_output=True,
    )
    return exe


def test_definition_table_stride_and_following_block(definition_parser):
    assert subprocess.run([str(definition_parser)]).returncode == 0


def test_unobserved_version_is_rejected(definition_parser):
    assert subprocess.run([str(definition_parser), "newer"]).returncode == 1
    assert subprocess.run([str(definition_parser), "other-magic"]).returncode == 1


def test_truncated_table_is_rejected(definition_parser):
    assert subprocess.run([str(definition_parser), "truncated"]).returncode == 1


def test_omitted_definition_table_is_reported():
    raw = raw_board()
    raw["blocks"].append({"type": 0x36, "key": 88, "next": 0,
                          "definition_code": 0x11, "definition_count": 200, "fonts": []})
    board = convert_raw(raw)
    assert any("0x36/0x11" in warning for warning in board.warnings)
    assert any("0x36/0x11" in issue["message"] for issue in board.import_report["issues"])


def test_patch_rejects_changed_upstream(tmp_path):
    source = tmp_path / "unexpected.cpp"
    source.write_text("not the pinned parser", encoding="utf-8")
    with pytest.raises(RuntimeError, match="no longer matches"):
        make_parser_source(source, tmp_path / "out.cpp")
