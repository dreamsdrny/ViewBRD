"""Shared size budgets so import, comparison and write paths stay consistent."""

# Single input file (BRD / Gerber / JSON / project). Raised from 256 MB so
# large Allegro boards open; memory use stays bounded for pathological inputs.
MAX_INPUT_BYTES = 2 * 1024 * 1024 * 1024
# Raw object protocol JSON expands several times beyond the binary input.
MAX_RAW_BYTES = 4 * 1024 * 1024 * 1024