"""Compatibility alias, including monkeypatches used by existing integrations."""

import sys
from .importers import allegro as _implementation
from .importers.allegro_geometry import convert_raw, decode_bytes

_implementation.convert_raw = convert_raw
_implementation.decode_bytes = decode_bytes
sys.modules[__name__] = _implementation
