"""Build-time, narrowly scoped adaptations to the pinned KiCad parser.

The original GPL source and its upstream hash remain untouched. Do not infer
record lengths for other unknown definition-table subtypes or file versions.
"""

from pathlib import Path
import sys


def make_parser_source(source: Path, destination: Path) -> None:
    text = source.read_text(encoding="utf-8")
    marker = """        case 0x12:
        {
            BLK_0x36_DEF_TABLE::X12 item;"""
    replacement = """        case 0x11:
        {
            // ViewBRD: observed in Allegro 17.4 (magic 0x00140902),
            // fixed 1600-byte slots. Contents are not interpreted as PCB
            // geometry; the bridge reports the omission to the user.
            // Refuse other versions rather than guessing their layout.
            const size_t slotStart = aStream.Position();
            aStream.Seek( 0 );
            const uint32_t fileMagic = aStream.ReadU32();
            aStream.Seek( slotStart );
            if( aVer != FMT_VER::V_174 || fileMagic != 0x00140902 )
                THROW_IO_ERROR( wxT( "Unsupported block 0x36 subtype 0x11 in this version" ) );
            aStream.Skip( 1600 );
            break;
        }
        case 0x12:
        {
            BLK_0x36_DEF_TABLE::X12 item;"""
    if text.count(marker) != 1:
        raise RuntimeError("Pinned parser no longer matches ViewBRD compatibility patch")
    destination.write_text(text.replace(marker, replacement), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    make_parser_source(Path(sys.argv[1]), Path(sys.argv[2]))
