// ViewBRD native geometry conversion: parsed Allegro DB -> compact binary scene.
// GPL-3.0-or-later. Mirrors importers/allegro_geometry.py convert_raw so the
// Python model and the native scene stay geometrically identical.
#pragma once
#include "convert/allegro_parser.h"
#include <ostream>

namespace ALLEGRO {

// Convert the parsed database to vendor-independent millimetre geometry and
// write the "viewbrd-scene-1" binary stream consumed by the Python importer.
void exportScene(const BRD_DB& db, std::ostream& out);

}  // namespace ALLEGRO