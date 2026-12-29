// ViewBRD native geometry conversion. GPL-3.0-or-later.
// Line-by-line port of importers/allegro_geometry.py convert_raw operating on
// the typed parser database, emitting the compact "viewbrd-scene-1" binary.
#include "geometry.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <iomanip>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <variant>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#endif

using namespace ALLEGRO;

namespace {

constexpr double TAU = 6.283185307179586476925286766559;
struct Pt { double x, y; };

template <class T> const T* get(const BRD_DB& db, uint32_t key) {
    auto b = db.GetObjectByKey(key);
    auto v = dynamic_cast<const BLOCK<T>*>(b);
    return v ? &v->GetData() : nullptr;
}
template <class T> const T& data(const BLOCK_BASE& b) { return dynamic_cast<const BLOCK<T>&>(b).GetData(); }

// ---- string decoding (mirrors decode_bytes: utf-8, locale, gb18030, cp1252) ----
#ifdef _WIN32
bool tryDecode(UINT cp, const std::string& raw, std::string& out) {
    if (raw.empty()) { out.clear(); return true; }
    int wlen = MultiByteToWideChar(cp, MB_ERR_INVALID_CHARS, raw.data(), (int)raw.size(), nullptr, 0);
    if (wlen <= 0) return false;
    std::wstring w(wlen, L'\0');
    if (MultiByteToWideChar(cp, MB_ERR_INVALID_CHARS, raw.data(), (int)raw.size(), w.data(), wlen) <= 0) return false;
    int u8len = WideCharToMultiByte(CP_UTF8, 0, w.data(), wlen, nullptr, 0, nullptr, nullptr);
    if (u8len <= 0) return false;
    out.resize(u8len);
    WideCharToMultiByte(CP_UTF8, 0, w.data(), wlen, out.data(), u8len, nullptr, nullptr);
    return true;
}
#endif
std::string decodeBytes(const std::string& raw) {
    std::string body = raw;
    while (!body.empty() && body.back() == '\0') body.pop_back();
    std::string out;
#ifdef _WIN32
    if (tryDecode(CP_UTF8, body, out)) return out;
    if (tryDecode(GetACP(), body, out)) return out;
    if (tryDecode(54936, body, out)) return out;   // GB18030
    if (tryDecode(1252, body, out)) return out;
    // lossy UTF-8 fallback
    int wlen = MultiByteToWideChar(CP_UTF8, 0, body.data(), (int)body.size(), nullptr, 0);
    std::wstring w(wlen > 0 ? wlen : 0, L'\0');
    if (wlen > 0) MultiByteToWideChar(CP_UTF8, 0, body.data(), (int)body.size(), w.data(), wlen);
    int u8len = WideCharToMultiByte(CP_UTF8, 0, w.data(), wlen, nullptr, 0, nullptr, nullptr);
    out.resize(u8len > 0 ? u8len : 0);
    if (u8len > 0) WideCharToMultiByte(CP_UTF8, 0, w.data(), wlen, out.data(), u8len, nullptr, nullptr);
    return out;
#else
    return body;  // non-Windows build: assume UTF-8
#endif
}

// ---- binary writers (little-endian) ----
void wU8(std::ostream& o, uint8_t v) { o.put((char)v); }
void wU32(std::ostream& o, uint32_t v) { for (int i = 0; i < 4; ++i) o.put((char)((v >> (8 * i)) & 0xff)); }
void wI32(std::ostream& o, int32_t v) { wU32(o, (uint32_t)v); }
void wI64(std::ostream& o, int64_t v) { uint64_t u = (uint64_t)v; for (int i = 0; i < 8; ++i) o.put((char)((u >> (8 * i)) & 0xff)); }
void wF64(std::ostream& o, double v) { uint64_t u; std::memcpy(&u, &v, 8); for (int i = 0; i < 8; ++i) o.put((char)((u >> (8 * i)) & 0xff)); }
void wStr(std::ostream& o, const std::string& s) { wU32(o, (uint32_t)s.size()); o.write(s.data(), s.size()); }

std::string jsonEscape(const std::string& s) {
    std::string r;
    for (unsigned char c : s) {
        if (c == '"' || c == '\\') { r += '\\'; r += (char)c; }
        else if (c < 0x20) { char buf[8]; snprintf(buf, sizeof buf, "\\u%04x", c); r += buf; }
        else r += (char)c;
    }
    return r;
}

// ---- property value ----
struct Prop {
    enum Type { STR, INT, BOOL, DOUBLE } type = STR;
    std::string s; int64_t i = 0; bool b = false; double d = 0;
    static Prop S(std::string v) { Prop p; p.type = STR; p.s = std::move(v); return p; }
    static Prop I(int64_t v) { Prop p; p.type = INT; p.i = v; return p; }
    static Prop B(bool v) { Prop p; p.type = BOOL; p.b = v; return p; }
};

struct Entity {
    std::string kind, layer, net, refdes, pin, package, text, shape = "rect";
    double x = 0, y = 0, width = 0, height = 0, rotation = 0, drill = 0;
    std::vector<Pt> points;
    std::vector<std::vector<Pt>> holes;
    std::vector<std::pair<std::string, Prop>> properties;
    void prop(const std::string& k, Prop v) { properties.emplace_back(k, std::move(v)); }
};
struct Layer { std::string id, name, color, kind, role; bool visible = true; };

// ---- typed block access restricted to the exported block set (mirrors blocks dict) ----
struct BlockRef { unsigned type; uint32_t key; uint32_t next; const BLOCK_BASE* base; };
struct Blocks {
    std::vector<BlockRef> order;
    std::unordered_map<uint32_t, size_t> byKey;
    const BRD_DB& db;
    explicit Blocks(const BRD_DB& d) : db(d) {}
    const BlockRef* get(uint32_t key) const {
        auto it = byKey.find(key);
        return it == byKey.end() ? nullptr : &order[it->second];
    }
    template <class T> const T* as(uint32_t key) const {
        const BlockRef* r = get(key);
        if (!r) return nullptr;
        auto v = dynamic_cast<const BLOCK<T>*>(r->base);
        return v ? &v->GetData() : nullptr;
    }
    unsigned type(uint32_t key) const { const BlockRef* r = get(key); return r ? r->type : 0; }
};

bool exported(unsigned t) {
    switch (t) {
        case 1: case 4: case 5: case 6: case 7: case 8: case 0xd: case 0xe:
        case 0x14: case 0x15: case 0x16: case 0x17: case 0x1b: case 0x1c:
        case 0x24: case 0x28: case 0x2b: case 0x2c: case 0x2d: case 0x30:
        case 0x31: case 0x32: case 0x33: case 0x34: case 0x36: case 0x37:
            return true;
        default: return false;
    }
}

double dist(const Pt& a, const Pt& b) { return std::hypot(a.x - b.x, a.y - b.y); }

Pt transformPoint(Pt p, Pt origin, double rotation, bool mirror) {
    if (mirror) p.x = -p.x;
    double a = rotation * TAU / 360.0, c = std::cos(a), s = std::sin(a);
    return {origin.x + p.x * c - p.y * s, origin.y + p.x * s + p.y * c};
}

// segment_points: line or discretized arc.
std::vector<Pt> segmentPoints(unsigned type, const double* start, const double* end,
                              const double* center, double radius, bool cw, double scale) {
    Pt a{start[0] * scale, start[1] * scale}, b{end[0] * scale, end[1] * scale};
    if (type != 1) return {a, b};
    Pt c{center[0] * scale, center[1] * scale};
    double r = radius * scale;
    if (!std::isfinite(r) || r <= 0) throw std::runtime_error("BRD 圆弧半径无效");
    double sa = std::atan2(a.y - c.y, a.x - c.x), ea = std::atan2(b.y - c.y, b.x - c.x);
    double d = ea - sa;
    double sweep = d - TAU * std::floor(d / TAU);  // Python modulo semantics
    if (cw) sweep = sweep > 1e-12 ? sweep - TAU : -TAU;
    else if (sweep < 1e-12) sweep = TAU;
    int count = (int)std::max(8.0, std::min(8192.0, std::ceil(std::abs(sweep) * r / 0.025)));
    std::vector<Pt> pts;
    pts.reserve(count + 1);
    for (int i = 0; i <= count; ++i) {
        double ang = sa + sweep * i / count;
        pts.push_back({c.x + r * std::cos(ang), c.y + r * std::sin(ang)});
    }
    pts.front() = a; pts.back() = b;
    return pts;
}

// Entity.contour() for local pad templates (x=y=rotation=0).
std::vector<Pt> templateContour(double w, double h, const std::string& shape) {
    std::vector<Pt> points;
    if (shape == "circle" || shape == "oval") {
        if (shape == "circle") {
            for (int i = 0; i < 48; ++i)
                points.push_back({w / 2 * std::cos(i * TAU / 48), h / 2 * std::sin(i * TAU / 48)});
        } else {
            double r = std::min(w, h) / 2, offset = std::abs(w - h) / 2;
            for (int i = 0; i < 48; ++i) {
                double a = i * TAU / 48;
                double px = r * std::cos(a), py = r * std::sin(a);
                if (w >= h) px += px >= 0 ? offset : -offset;
                else py += py >= 0 ? offset : -offset;
                points.push_back({px, py});
            }
        }
    } else {
        points = {{-w / 2, -h / 2}, {w / 2, -h / 2}, {w / 2, h / 2}, {-w / 2, h / 2}};
    }
    return points;
}

std::array<double, 4> boundsOf(const Entity& e) {
    if (e.points.empty()) return {e.x, e.y, e.x, e.y};
    double margin = (e.kind == "track" || e.kind == "outline" || e.kind == "silk") ? e.width / 2 : 0;
    double a = 1e300, b = 1e300, c = -1e300, d = -1e300;
    for (auto& p : e.points) { a = std::min(a, p.x); b = std::min(b, p.y); c = std::max(c, p.x); d = std::max(d, p.y); }
    return {a - margin, b - margin, c + margin, d + margin};
}

const std::map<int, std::string>& classNames() {
    static const std::map<int, std::string> m = {
        {1, "BOARD GEOMETRY"}, {2, "COMPONENT VALUE"}, {3, "DEVICE TYPE"}, {4, "DRAWING FORMAT"},
        {5, "DRC"}, {6, "ETCH"}, {7, "MANUFACTURING"}, {8, "ANALYSIS"}, {9, "PACKAGE GEOMETRY"},
        {10, "PACKAGE KEEPIN"}, {11, "PACKAGE KEEPOUT"}, {12, "PIN"}, {13, "REF DES"},
        {14, "ROUTE KEEPIN"}, {15, "ROUTE KEEPOUT"}, {16, "TOLERANCE"}, {17, "USER PART NUMBER"},
        {18, "VIA CLASS"}, {19, "VIA KEEPOUT"}, {20, "ANTI ETCH"}, {21, "BOUNDARY"}, {22, "CONSTRAINT REGION"},
    };
    return m;
}
const std::map<std::pair<int, int>, std::string>& staticLayers() {
    static std::map<std::pair<int, int>, std::string> m = [] {
        std::map<std::pair<int, int>, std::string> x = {
            {{1, 0xEA}, "OUTLINE"}, {{1, 0xFD}, "DESIGN_OUTLINE"}, {{1, 0xED}, "SOLDERMASK_BOTTOM"},
            {{1, 0xEE}, "SOLDERMASK_TOP"}, {{1, 0xF0}, "SILKSCREEN_BOTTOM"}, {{1, 0xF1}, "SILKSCREEN_TOP"},
            {{9, 0xEC}, "PASTEMASK_BOTTOM"}, {{9, 0xED}, "PASTEMASK_TOP"}, {{9, 0xF3}, "SOLDERMASK_BOTTOM"},
            {{9, 0xF4}, "SOLDERMASK_TOP"}, {{9, 0xF6}, "SILKSCREEN_BOTTOM"}, {{9, 0xF7}, "SILKSCREEN_TOP"},
            {{9, 0xF9}, "PIN_NUMBER"}, {{9, 0xFA}, "PLACE_BOUND_BOTTOM"}, {{9, 0xFB}, "PLACE_BOUND_TOP"},
            {{9, 0xFC}, "ASSEMBLY_BOTTOM"}, {{9, 0xFD}, "ASSEMBLY_TOP"},
        };
        for (int cls : {2, 3, 13, 16, 17})
            for (auto& sn : std::vector<std::pair<int, std::string>>{
                     {0xF8, "DISPLAY_BOTTOM"}, {0xF9, "DISPLAY_TOP"}, {0xFA, "SILKSCREEN_BOTTOM"},
                     {0xFB, "SILKSCREEN_TOP"}, {0xFC, "ASSEMBLY_BOTTOM"}, {0xFD, "ASSEMBLY_TOP"}})
                x[{cls, sn.first}] = sn.second;
        return x;
    }();
    return m;
}

struct Converter {
    const BRD_DB& db;
    Blocks blocks;
    std::unordered_map<uint32_t, std::string> strings;
    std::map<int, std::vector<std::pair<std::string, uint32_t>>> layerLists;  // class -> (name, flags)
    std::vector<std::pair<std::string, uint32_t>> copper;
    std::vector<Layer> layers;
    std::unordered_map<std::string, size_t> layerIndex;
    std::vector<Entity> objects;
    std::map<std::string, int> notes;
    std::vector<std::string> negativeLayers;
    std::unordered_map<uint32_t, std::string> names;        // 0x1B key -> net name
    std::unordered_map<uint32_t, std::string> assignments;  // type4 key -> net name
    std::unordered_map<uint32_t, std::string> assignedItems;  // item -> net name
    std::unordered_map<uint32_t, std::string> packageByFp;
    std::unordered_map<uint32_t, const BlockRef*> fpByKey;
    std::unordered_map<uint32_t, std::string> refByFp;
    std::unordered_map<uint32_t, std::string> textOwners;
    std::unordered_map<std::string, std::vector<std::array<double, 4>>> componentGeometry;
    std::vector<std::pair<double, double>> fontDefs;  // (h, w)
    double scale = 1;

    explicit Converter(const BRD_DB& d) : db(d), blocks(d) {}

    std::string str(uint32_t id) const { auto it = strings.find(id); return it == strings.end() ? "" : it->second; }
    void note(const std::string& m) { notes[m]++; }

    const std::string& ensure(const std::string& lid, const std::string& kind = "technical",
                              bool visible = false, const std::string& color = "#a0b6c8") {
        auto it = layerIndex.find(lid);
        if (it == layerIndex.end()) {
            layerIndex[lid] = layers.size();
            layers.push_back({lid, lid, color, kind, "", visible});
        }
        return layerIndex.find(lid)->first;
    }

    std::string lid(int cls, int sub) {
        if ((cls == 6 || cls == 12 || cls == 18) && sub < (int)copper.size())
            return "ETCH/" + copper[sub].first;
        std::string name;
        auto sl = staticLayers().find({cls, sub});
        if (sl != staticLayers().end()) name = sl->second;
        else {
            auto it = layerLists.find(cls);
            if (it != layerLists.end() && sub < (int)it->second.size()) name = it->second[sub].first;
            else { char buf[32]; snprintf(buf, sizeof buf, "SUBCLASS_%02X", sub); name = buf; }
        }
        if (name.find("SOLDERMASK") != std::string::npos)
            return ensure("MASK/" + std::string(name.find("BOTTOM") != std::string::npos ? "BOTTOM" : "TOP"), "mask");
        if (name.find("PASTEMASK") != std::string::npos || name.find("SOLDERPASTE") != std::string::npos)
            return ensure("PASTE/" + std::string(name.find("BOTTOM") != std::string::npos ? "BOTTOM" : "TOP"), "paste");
        auto cn = classNames().find(cls);
        std::string clsName = cn != classNames().end() ? cn->second : [&]{ char b[32]; snprintf(b, sizeof b, "CLASS_%02X", cls); return std::string(b); }();
        name = clsName + "/" + name;
        bool outline = cls == 1 && (sub == 0xEA || sub == 0xFD);
        bool silk = name.find("SILKSCREEN") != std::string::npos;
        bool vis = outline || (silk && name.find("TOP") != std::string::npos && (cls == 1 || cls == 9 || cls == 13));
        return ensure(name, outline ? "outline" : silk ? "silk" : "technical", vis, outline ? "#e9d7a3" : "#c1d2de");
    }

    Entity& add(const std::string& kind, const std::string& layer) {
        objects.push_back({});
        Entity& e = objects.back();
        e.kind = kind; e.layer = layer;
        return e;
    }

    // walk linked list; returns refs. Throws on cycle.
    std::vector<const BlockRef*> walk(uint32_t first, uint32_t terminator) {
        std::vector<const BlockRef*> out;
        std::set<uint32_t> seen;
        uint32_t key = first;
        while (key && key != terminator) {
            if (seen.count(key)) { char b[64]; snprintf(b, sizeof b, "BRD 对象链循环：0x%x", key); throw std::runtime_error(b); }
            seen.insert(key);
            const BlockRef* item = blocks.get(key);
            if (!item) break;
            out.push_back(item);
            key = item->next;
        }
        return out;
    }

    std::vector<Pt> segment(const BlockRef* item) {
        unsigned t = item->type;
        if (t == 1) {
            auto& v = data<BLK_0x01_ARC>(*item->base);
            double s[2] = {(double)v.m_StartX, (double)v.m_StartY}, e[2] = {(double)v.m_EndX, (double)v.m_EndY};
            double c[2] = {(double)v.m_CenterX, (double)v.m_CenterY};
            return segmentPoints(1, s, e, c, (double)v.m_Radius, (v.m_SubType & 0x40) != 0, scale);
        }
        auto& v = data<BLK_0x15_16_17_SEGMENT>(*item->base);
        double s[2] = {(double)v.m_StartX, (double)v.m_StartY}, e[2] = {(double)v.m_EndX, (double)v.m_EndY};
        return segmentPoints(t, s, e, nullptr, 0, false, scale);
    }

    std::vector<Pt> contour(uint32_t first, uint32_t owner, bool closed) {
        std::vector<Pt> points;
        for (const BlockRef* item : walk(first, owner)) {
            if (item->type != 1 && item->type != 0x15 && item->type != 0x16 && item->type != 0x17) break;
            std::vector<Pt> part = segment(item);
            if (!points.empty()) {
                if (dist(points.back(), part.back()) < dist(points.back(), part.front()))
                    std::reverse(part.begin(), part.end());
                if (dist(points.back(), part.front()) > 0.003) throw std::runtime_error("BRD 不连续轮廓");
                points.insert(points.end(), part.begin() + 1, part.end());
            } else points = part;
        }
        if (closed) {
            if (points.size() < 4 || dist(points.front(), points.back()) > 0.003)
                throw std::runtime_error("BRD 未闭合铜皮轮廓");
            points.back() = points.front();
            points.pop_back();
        }
        return points;
    }

    void shapeGeometry(const BLK_0x28_SHAPE& item, uint32_t key, std::vector<Pt>& pts, std::vector<std::vector<Pt>>& holes) {
        pts = contour(item.m_FirstSegmentPtr, key, true);
        uint32_t firstHole = item.m_FirstKeepoutPtr;
        if (firstHole && firstHole != key && !blocks.get(firstHole)) throw std::runtime_error("BRD 铜皮孔洞引用缺失");
        for (const BlockRef* hole : walk(firstHole, key)) {
            if (hole->type != 0x34) throw std::runtime_error("BRD 铜皮孔洞引用类型无效");
            auto& h = data<BLK_0x34_KEEPOUT>(*hole->base);
            holes.push_back(contour(h.m_FirstSegmentPtr, hole->key, true));
            uint32_t nxt = hole->next;
            if (nxt && nxt != key && !blocks.get(nxt)) throw std::runtime_error("BRD 铜皮孔洞链缺失");
        }
    }

    // slot_shape: returns false when omitted.
    bool slotShape(const PADSTACK_COMPONENT& comp, Pt origin, double rotation, bool mirrored,
                   std::vector<Pt>& points, std::vector<std::vector<Pt>>& holes, double& w, double& h) {
        int typ = comp.m_Type;
        w = std::abs((double)comp.m_W) * scale; h = std::abs((double)comp.m_H) * scale;
        if (typ == 0) return false;
        if (typ == 5) h = w;
        if (w <= 0 || h <= 0) { if (typ != 0x16) return false; }
        points.clear(); holes.clear();
        if (typ == 0x16) {
            const BlockRef* target = blocks.get(comp.m_ShapePtr);
            if (!target || target->type != 0x28) { note("异形焊盘缺少轮廓，已省略"); return false; }
            try { shapeGeometry(data<BLK_0x28_SHAPE>(*target->base), target->key, points, holes); }
            catch (const std::exception&) { note("异形焊盘轮廓无效，已省略"); return false; }
        } else if (typ == 2 || typ == 5 || typ == 6 || typ == 11 || typ == 12) {
            std::string shape = typ == 2 ? "circle" : (typ == 11 || typ == 12) ? "oval" : "rect";
            points = templateContour(w, h, shape);
        } else if (typ == 3 || typ == 7 || typ == 10 || typ == 15 || typ == 16 || typ == 18 || typ == 30) {
            int count;
            switch (typ) { case 3: count = 8; break; case 7: count = 4; break; case 10: count = 5; break;
                case 15: case 16: count = 6; break; case 18: count = 3; break;
                default: count = std::max(3, std::min(64, (int)comp.m_Z1.value_or(6))); break; }
            double phase = typ == 3 ? TAU / 16 : (typ == 16 || typ == 18) ? TAU / 4 : 0;
            std::vector<Pt> base;
            for (int i = 0; i < count; ++i) base.push_back({std::cos(phase + i * TAU / count), std::sin(phase + i * TAU / count)});
            double mx = 0, my = 0;
            for (auto& p : base) { mx = std::max(mx, std::abs(p.x)); my = std::max(my, std::abs(p.y)); }
            for (auto& p : base) points.push_back({p.x * w / (2 * mx), p.y * h / (2 * my)});
        } else if (typ == 27 || typ == 28) {
            double radius = std::min({std::abs((double)comp.m_Z1.value_or(0)) * scale, w / 2, h / 2});
            if (typ == 27) {
                struct C { double cx, cy, start; };
                C cs[4] = {{w / 2 - radius, h / 2 - radius, 0}, {-w / 2 + radius, h / 2 - radius, 90},
                           {-w / 2 + radius, -h / 2 + radius, 180}, {w / 2 - radius, -h / 2 + radius, 270}};
                for (auto& c : cs)
                    for (int i = 0; i < 13; ++i) {
                        double a = (c.start + i * 90.0 / 12) * TAU / 360.0;
                        points.push_back({c.cx + radius * std::cos(a), c.cy + radius * std::sin(a)});
                    }
            } else {
                points = {{-w / 2 + radius, -h / 2}, {w / 2 - radius, -h / 2}, {w / 2, -h / 2 + radius},
                          {w / 2, h / 2 - radius}, {w / 2 - radius, h / 2}, {-w / 2 + radius, h / 2},
                          {-w / 2, h / 2 - radius}, {-w / 2, -h / 2 + radius}};
            }
        } else {
            char b[64]; snprintf(b, sizeof b, "未支持 padstack 图形 0x%02x，已省略", typ); note(b); return false;
        }
        Pt offset{(double)comp.m_OffsetX * scale, (double)comp.m_OffsetY * scale};
        for (auto& p : points) p = transformPoint({p.x + offset.x, p.y + offset.y}, origin, rotation, mirrored);
        for (auto& ring : holes) for (auto& p : ring) p = transformPoint({p.x + offset.x, p.y + offset.y}, origin, rotation, mirrored);
        return true;
    }

    void pads(const BLK_0x1C_PADSTACK& stack, Pt origin, double angle, bool mirror,
              const std::string& ref, const std::string& pin, const std::string& net,
              const std::string& kind, uint32_t objectKey) {
        int start = (int)stack.m_StartLayer, count = stack.GetLayerCount();
        auto& comps = stack.m_Components;
        double drill = (double)stack.GetDrillSize() * scale;
        std::string measurementBlocked;
        double slotX = 0, slotY = 0;
        std::visit([&](auto& hh) { slotX = hh.m_SlotX; slotY = hh.m_SlotY; }, stack.m_Header);
        if (slotY > 0) {
            note("槽孔方向/偏置仍需实板验证，孔洞暂不显示");
            measurementBlocked = "该 padstack 含未显示槽孔，拒绝基于不完整孔洞几何测量。";
            drill = 0;
        }
        int fixed = stack.m_NumFixedCompEntries, stride = stack.m_NumCompsPerLayer;
        for (int i = 0; i < count; ++i) {
            int index = fixed + i * stride + 2;
            if (index >= (int)comps.size()) throw std::runtime_error("BRD padstack 表越界");
            int boardLayer = start + i;
            if (mirror) boardLayer = (int)copper.size() - 1 - boardLayer;
            if (boardLayer < 0 || boardLayer >= (int)copper.size()) { note("padstack 铜层索引超范围，已省略"); continue; }
            std::vector<Pt> pts; std::vector<std::vector<Pt>> holes; double w, h;
            if (!slotShape(comps[index], origin, angle, mirror, pts, holes, w, h)) continue;
            Entity& pad = add(kind, "ETCH/" + copper[boardLayer].first);
            pad.x = origin.x; pad.y = origin.y; pad.width = w; pad.height = h; pad.rotation = angle;
            pad.points = pts; pad.holes = holes; pad.net = net; pad.refdes = ref; pad.pin = pin; pad.drill = drill;
            std::string startLayer, endLayer;
            if (start >= 0 && start + count <= (int)copper.size() && count > 0) {
                startLayer = "ETCH/" + copper[mirror ? (int)copper.size() - start - count : start].first;
                endLayer = "ETCH/" + copper[mirror ? (int)copper.size() - 1 - start : start + count - 1].first;
            }
            pad.prop("padstack", Prop::S(str(stack.m_PadStr)));
            pad.prop("source_key", Prop::I(objectKey));
            pad.prop("physical_kind", Prop::S(kind));
            pad.prop("start_layer", Prop::S(startLayer));
            pad.prop("end_layer", Prop::S(endLayer));
            pad.prop("plated", Prop::B(stack.IsPlated()));
            pad.prop("measurement_blocked", Prop::S(measurementBlocked));
            if (!ref.empty()) componentGeometry[ref].push_back(boundsOf(pad));
        }
        std::vector<std::pair<int, std::string>> slots =
            fixed >= 21 ? std::vector<std::pair<int, std::string>>{{14, "MASK/TOP"}, {15, "MASK/BOTTOM"}, {16, "PASTE/TOP"}, {17, "PASTE/BOTTOM"}}
                        : std::vector<std::pair<int, std::string>>{{1, "MASK/TOP"}, {5, "MASK/BOTTOM"}, {6, "PASTE/TOP"}};
        for (auto& sf : slots) {
            int index = sf.first; std::string film = sf.second;
            if (index >= (int)comps.size()) continue;
            if (mirror) {
                if (film.find("TOP") != std::string::npos) film = film.substr(0, film.find("TOP")) + "BOTTOM";
                else if (film.find("BOTTOM") != std::string::npos) film = film.substr(0, film.find("BOTTOM")) + "TOP";
            }
            std::vector<Pt> pts; std::vector<std::vector<Pt>> holes; double w, h;
            if (!slotShape(comps[index], origin, angle, mirror, pts, holes, w, h)) continue;
            std::string flid = ensure(film, film.rfind("MASK", 0) == 0 ? "mask" : "paste");
            Entity& pad = add("pad", flid);
            pad.points = pts; pad.holes = holes; pad.x = origin.x; pad.y = origin.y; pad.width = w; pad.height = h;
            pad.rotation = angle; pad.net = net; pad.refdes = ref; pad.pin = pin;
            pad.prop("padstack", Prop::S(str(stack.m_PadStr)));
            pad.prop("source_key", Prop::I(objectKey));
            pad.prop("physical_kind", Prop::S(kind));
        }
    }

    void run() {
        // divisor / units / scale
        int divisor = db.m_Header->m_UnitsDivisor;
        if (divisor <= 0) throw std::runtime_error("BRD 单位除数无效");
        static const double unitScale[] = {0, 0.0254, 25.4, 1, 10, 0.001};
        int units = (int)db.m_Header->m_BoardUnits;
        if (units < 1 || units > 5) throw std::runtime_error("未知 BRD 单位");
        scale = unitScale[units] / divisor;

        // exported blocks in original order
        for (auto& ptr : db.m_Blocks) {
            const BLOCK_BASE& b = *ptr;
            unsigned t = b.GetBlockType();
            if (!exported(t)) continue;
            uint32_t key = b.GetKey();
            if (key && blocks.byKey.count(key)) { char buf[64]; snprintf(buf, sizeof buf, "BRD 重复对象键 0x%x", key); throw std::runtime_error(buf); }
            blocks.byKey[key] = blocks.order.size();
            blocks.order.push_back({t, key, b.GetNext(), &b});
        }
        // strings
        for (auto& kv : db.m_StringTable) strings[kv.first] = decodeBytes(std::string(kv.second));
        // layer lists
        for (size_t i = 0; i < db.m_Header->m_LayerMap.size(); ++i) {
            auto l = get<BLK_0x2A_LAYER_LIST>(db, db.m_Header->m_LayerMap[i].m_LayerList0x2A);
            if (!l) continue;
            auto& entries = layerLists[(int)i];
            if (l->m_RefEntries.has_value()) for (auto& e : *l->m_RefEntries)
                entries.emplace_back(decodeBytes(std::string(db.GetString(e.mLayerNameId))), e.m_Properties);
            if (l->m_NonRefEntries.has_value()) for (auto& e : *l->m_NonRefEntries)
                entries.emplace_back(decodeBytes(std::string(e.m_Name)), e.m_Properties);
        }
        auto copperIt = layerLists.find(6);
        if (copperIt == layerLists.end() || copperIt->second.empty()) throw std::runtime_error("BRD 缺少铜层列表");
        copper = copperIt->second;

        for (auto& br : blocks.order) if (br.type == 0x36) {
            auto& v = data<BLK_0x36_DEF_TABLE>(*br.base);
            if (v.m_Code == 0x11) note("0x36/0x11 定义表内容未解析，可能包含未显示的配置");
        }
        for (auto& br : blocks.order) if (br.type == 0x1B) names[br.key] = str(data<BLK_0x1B_NET>(*br.base).m_NetName);
        for (auto& br : blocks.order) if (br.type == 4) {
            auto& v = data<BLK_0x04_NET_ASSIGNMENT>(*br.base);
            auto it = names.find(v.m_Net);
            std::string nm = it == names.end() ? "" : it->second;
            assignments[br.key] = nm;
            assignedItems[v.m_ConnItem] = nm;
        }
        const std::vector<std::string> palette = {"#f47778", "#c6a961", "#a38fe8", "#64cdb0", "#60a5ed"};
        for (size_t i = 0; i < copper.size(); ++i) {
            std::string id = "ETCH/" + copper[i].first;
            bool vis = i == 0 || i == copper.size() - 1;
            std::string color = (i == copper.size() - 1 && i) ? palette.back() : palette[i % palette.size()];
            ensure(id, "copper", vis, color);
            if (copper[i].second & 0x100) {
                layers[layerIndex[id]].role = "plane";
                negativeLayers.push_back(id);
                note("负片铜层 " + copper[i].first + " 未反相重建，不用于电气间距判定");
            }
        }
        // package / footprint / refdes / text ownership
        for (auto& br : blocks.order) if (br.type == 0x2B) {
            auto& def = data<BLK_0x2B_FOOTPRINT_DEF>(*br.base);
            for (const BlockRef* inst : walk(def.m_FirstInstPtr, br.key)) {
                if (inst->type != 0x2D) break;
                packageByFp[inst->key] = str(def.m_FpStrRef);
            }
        }
        for (auto& br : blocks.order) if (br.type == 0x2D) fpByKey[br.key] = &br;
        for (auto& br : blocks.order) if (br.type == 0x36) {
            auto& v = data<BLK_0x36_DEF_TABLE>(*br.base);
            for (auto& item : v.m_Items) if (auto f = std::get_if<BLK_0x36_DEF_TABLE::FontDef_X08>(&item))
                fontDefs.emplace_back((double)f->m_CharHeight, (double)f->m_CharWidth);
        }
        for (auto& fk : fpByKey) {
            const BlockRef* refBlk = blocks.get(data<BLK_0x2D_FOOTPRINT_INST>(*fk.second->base).GetInstRef());
            uint32_t refdesId = refBlk ? data<BLK_0x07_COMPONENT_INST>(*refBlk->base).m_RefDesStrPtr : 0;
            refByFp[fk.first] = str(refdesId);
        }
        for (auto& fk : fpByKey) {
            auto& fp = data<BLK_0x2D_FOOTPRINT_INST>(*fk.second->base);
            for (const BlockRef* ti : walk(fp.m_TextPtr, fk.first)) {
                if (ti->type != 0x30) break;
                textOwners[ti->key] = refByFp[fk.first];
            }
        }

        // main traversal
        for (size_t index = 0; index < blocks.order.size(); ++index) {
            const BlockRef& item = blocks.order[index];
            unsigned typ = item.type; uint32_t key = item.key;
            if (typ == 0x32) {
                auto& v = data<BLK_0x32_PLACED_PAD>(*item.base);
                const BlockRef* pad = blocks.get(v.m_PadPtr);
                const BlockRef* fp = fpByKey.count(v.m_ParentFp) ? fpByKey[v.m_ParentFp] : nullptr;
                if (!fp && blocks.type(v.m_ParentFp) == 0x2B) continue;
                if (!pad || !fp) { note("放置焊盘缺少父对象，已省略"); continue; }
                auto& padDef = data<BLK_0x0D_PAD>(*pad->base);
                const BlockRef* stackBlk = blocks.get(padDef.m_PadStack);
                if (!stackBlk) { note("焊盘缺少 padstack，已省略"); continue; }
                auto& stack = data<BLK_0x1C_PADSTACK>(*stackBlk->base);
                auto& fpd = data<BLK_0x2D_FOOTPRINT_INST>(*fp->base);
                Pt origin{(double)fpd.m_CoordX * scale, (double)fpd.m_CoordY * scale};
                double angle = (double)fpd.m_Rotation / 1000;
                bool mirror = (int)fpd.m_Layer != 0;
                Pt position = transformPoint({(double)padDef.m_CoordsX * scale, (double)padDef.m_CoordsY * scale}, origin, angle, mirror);
                double rotation = angle + (mirror ? -1 : 1) * (double)padDef.m_Rotation / 1000;
                auto asIt = assignments.find(v.m_NetPtr);
                pads(stack, position, rotation, mirror, refByFp[fp->key], str(padDef.m_NameStrId),
                     asIt == assignments.end() ? "" : asIt->second, "pad", key);
            } else if (typ == 0x33) {
                auto& v = data<BLK_0x33_VIA>(*item.base);
                const BlockRef* stackBlk = blocks.get(v.m_Padstack);
                if (stackBlk) {
                    auto asIt = assignments.find(v.m_NetPtr);
                    pads(data<BLK_0x1C_PADSTACK>(*stackBlk->base), {(double)v.m_CoordsX * scale, (double)v.m_CoordsY * scale},
                         0, false, "", "", asIt == assignments.end() ? "" : asIt->second, "via", key);
                }
            } else if (typ == 5 || typ == 0x14) {
                uint32_t segments, assignment, parent; int lcls, lsub;
                if (typ == 5) { auto& v = data<BLK_0x05_TRACK>(*item.base); segments = v.m_FirstSegPtr; assignment = v.m_NetAssignment; parent = 0; lcls = v.m_Layer.m_Class; lsub = v.m_Layer.m_Subclass; }
                else { auto& v = data<BLK_0x14_GRAPHIC>(*item.base); segments = v.m_SegmentPtr; assignment = 0; parent = v.m_Parent; lcls = v.m_Layer.m_Class; lsub = v.m_Layer.m_Subclass;
                    if (blocks.type(parent) == 0x2B) continue; }
                std::string layer = lid(lcls, lsub);
                std::string ref = refByFp.count(parent) ? refByFp[parent] : "";
                auto asIt = assignments.find(assignment);
                std::string net = asIt == assignments.end() ? "" : asIt->second;
                for (const BlockRef* seg : walk(segments, key)) {
                    if (seg->type != 1 && seg->type != 0x15 && seg->type != 0x16 && seg->type != 0x17) break;
                    std::vector<Pt> pts = segment(seg);
                    double width = (seg->type == 1 ? data<BLK_0x01_ARC>(*seg->base).m_Width : data<BLK_0x15_16_17_SEGMENT>(*seg->base).m_Width) * scale;
                    std::string kind = typ == 5 ? "track" : (layers[layerIndex[layer]].kind == "outline" ? "outline" : "silk");
                    Entity& obj = add(kind, layer);
                    obj.points = pts; obj.width = width; obj.net = net; obj.refdes = ref;
                    obj.prop("source_key", Prop::I(seg->key));
                    if (!ref.empty()) componentGeometry[ref].push_back(boundsOf(obj));
                }
            } else if (typ == 0xE || typ == 0x24) {
                int lcls, lsub; uint32_t parent; const int32_t* coords; double rotation;
                if (typ == 0xE) { auto& v = data<BLK_0x0E_RECT>(*item.base); lcls = v.m_Layer.m_Class; lsub = v.m_Layer.m_Subclass; parent = v.m_FpPtr; coords = v.m_Coords.data(); rotation = (double)v.m_Rotation; }
                else { auto& v = data<BLK_0x24_RECT>(*item.base); lcls = v.m_Layer.m_Class; lsub = v.m_Layer.m_Subclass; parent = 0; coords = v.m_Coords.data(); rotation = (double)v.m_Rotation; }
                if (blocks.type(parent) == 0x2B) continue;
                std::string layer = lid(lcls, lsub);
                double a = coords[0] * scale, b = coords[1] * scale, c = coords[2] * scale, d = coords[3] * scale;
                std::vector<Pt> pts = {{a, b}, {c, b}, {c, d}, {a, d}};
                if (rotation != 0) for (auto& p : pts) p = transformPoint({p.x - a, p.y - b}, {a, b}, rotation / 1000, false);
                std::string kind = layers[layerIndex[layer]].kind == "outline" ? "outline" : "silk";
                Entity& obj = add(kind, layer);
                obj.points = pts; obj.points.push_back(pts.front()); obj.width = 0.08;
                obj.prop("source_key", Prop::I(key));
            } else if (typ == 0x28) {
                auto& v = data<BLK_0x28_SHAPE>(*item.base);
                if (blocks.type(v.m_Ptr1) == 0x2B) continue;
                std::string layer = lid(v.m_Layer.m_Class, v.m_Layer.m_Subclass);
                std::vector<Pt> pts; std::vector<std::vector<Pt>> holes;
                try { shapeGeometry(v, key, pts, holes); }
                catch (const std::exception&) { note("铜皮或形状未闭合，已整体省略（不会填成实铜）"); continue; }
                auto aiIt = assignedItems.find(key);
                std::string net = aiIt == assignedItems.end() ? "" : aiIt->second;
                const BlockRef* table = blocks.get(v.GetTablePtr());
                if (table && table->type == 0x2C) {
                    auto& tbl = data<BLK_0x2C_TABLE>(*table->base);
                    const BlockRef* array = blocks.get(tbl.m_Ptr1);
                    if (array && array->type == 0x37) {
                        for (uint32_t pointer : data<BLK_0x37_PTR_ARRAY>(*array->base).m_Ptrs)
                            if (names.count(pointer)) { net = names[pointer]; break; }
                    }
                }
                if (v.m_Layer.m_Class == 21) {
                    Entity& obj = add("silk", layer);
                    obj.points = pts; obj.points.push_back(pts.front()); obj.width = 0.06; obj.net = net;
                    obj.prop("source_key", Prop::I(key)); obj.prop("kind", Prop::S("design boundary only"));
                } else if (layers[layerIndex[layer]].kind == "outline") {
                    Entity& obj = add("outline", layer);
                    obj.points = pts; obj.points.push_back(pts.front()); obj.width = 0.08;
                    obj.prop("source_key", Prop::I(key));
                } else {
                    Entity& obj = add("polygon", layer);
                    obj.points = pts; obj.holes = holes; obj.net = net;
                    obj.prop("source_key", Prop::I(key));
                }
            } else if (typ == 0x30) {
                auto& v = data<BLK_0x30_STR_WRAPPER>(*item.base);
                const BlockRef* graphic = blocks.get(v.m_StrGraphicPtr);
                if (!graphic || graphic->type != 0x31) continue;
                auto font = v.m_Font.value_or(v.m_Font16x.value_or({}));
                double fontH;
                int fkey = (int)font.m_Key;
                if (fkey > 0 && fkey <= (int)fontDefs.size()) fontH = fontDefs[fkey - 1].first * scale;
                else fontH = 0.8;  // {"h": 0.8/scale} * scale
                Entity& obj = add("text", lid(v.m_Layer.m_Class, v.m_Layer.m_Subclass));
                obj.x = (double)v.m_CoordsX * scale; obj.y = (double)v.m_CoordsY * scale; obj.height = fontH;
                obj.text = decodeBytes(std::string(data<BLK_0x31_SGRAPHIC>(*graphic->base).m_Value));
                obj.refdes = textOwners.count(key) ? textOwners[key] : "";
                obj.rotation = (double)v.m_Rotation / 1000;
                int align = (int)font.m_Alignment, reversal = (int)font.m_Reversal;
                const char* justify = align == 1 ? "RIGHT" : align == 2 ? "CENTER" : "LEFT";
                obj.prop("justify", Prop::S(justify));
                obj.prop("mirrored", Prop::B(reversal == 1 || reversal == 3));
                obj.prop("source_key", Prop::I(key));
            }
        }

        // components (iterate in block order to match the reference adapter's
        // entity ordering; fpByKey is an unordered lookup map)
        for (auto& br : blocks.order) {
            if (br.type != 0x2D) continue;
            uint32_t fpKey = br.key;
            std::string ref = refByFp[fpKey];
            if (ref.empty()) continue;
            auto& fp = data<BLK_0x2D_FOOTPRINT_INST>(*br.base);
            double x = (double)fp.m_CoordX * scale, y = (double)fp.m_CoordY * scale;
            double a, b, c, d;
            auto it = componentGeometry.find(ref);
            if (it != componentGeometry.end() && !it->second.empty()) {
                a = b = 1e300; c = d = -1e300;
                for (auto& bx : it->second) { a = std::min(a, bx[0]); b = std::min(b, bx[1]); c = std::max(c, bx[2]); d = std::max(d, bx[3]); }
            } else { a = x - 0.5; b = y - 0.5; c = x + 0.5; d = y + 0.5; }
            bool side = (int)fp.m_Layer != 0;
            std::string layer = ensure("COMPONENT/" + std::string(side ? "BOTTOM" : "TOP"), "component", !side, "#c8d8e4");
            Entity& obj = add("component", layer);
            obj.x = x; obj.y = y; obj.width = std::max(c - a, 0.001); obj.height = std::max(d - b, 0.001);
            obj.rotation = (double)fp.m_Rotation / 1000;
            obj.points = {{a, b}, {c, b}, {c, d}, {a, d}};
            obj.refdes = ref; obj.package = packageByFp.count(fpKey) ? packageByFp[fpKey] : "";
            obj.prop("source_key", Prop::I(fpKey));
            obj.prop("side", Prop::S(side ? "BOTTOM" : "TOP"));
            obj.prop("body", Prop::S("parsed child geometry bounding box"));
        }
    }
};

int kindCode(const std::string& k) {
    if (k == "polygon") return 0; if (k == "component") return 1; if (k == "track") return 2;
    if (k == "silk") return 3; if (k == "outline") return 4; if (k == "pad") return 5;
    if (k == "via") return 6; return 7;  // text
}
int shapeCode(const std::string& s) { return s == "circle" ? 1 : s == "oval" ? 2 : 0; }

}  // namespace

namespace ALLEGRO {

void exportScene(const BRD_DB& db, std::ostream& out) {
    Converter cv(db);
    cv.run();

    // sorted unique nets
    std::set<std::string> netSet;
    for (auto& e : cv.objects) if (!e.net.empty()) netSet.insert(e.net);
    std::vector<std::string> nets(netSet.begin(), netSet.end());
    std::unordered_map<std::string, int> netIndex;
    for (size_t i = 0; i < nets.size(); ++i) netIndex[nets[i]] = (int)i;

    // raw_by_type over exported blocks
    std::map<unsigned, int> byType;
    for (auto& br : cv.blocks.order) byType[br.type]++;

    // header JSON (small metadata; geometry follows as binary records)
    std::ostringstream h;
    h << "{\"schema\":\"viewbrd-scene-1\",\"units\":\"mm\",\"name\":\"Allegro\",\"layers\":[";
    for (size_t i = 0; i < cv.layers.size(); ++i) {
        auto& l = cv.layers[i];
        if (i) h << ',';
        h << "{\"id\":\"" << jsonEscape(l.id) << "\",\"name\":\"" << jsonEscape(l.name) << "\",\"color\":\""
          << jsonEscape(l.color) << "\",\"kind\":\"" << jsonEscape(l.kind) << "\",\"visible\":"
          << (l.visible ? "true" : "false") << ",\"role\":\"" << jsonEscape(l.role) << "\"}";
    }
    h << "],\"nets\":[";
    for (size_t i = 0; i < nets.size(); ++i) { if (i) h << ','; h << '"' << jsonEscape(nets[i]) << '"'; }
    h << "],\"notes\":[";
    bool first = true;
    for (auto& nc : cv.notes) { if (!first) h << ','; first = false; h << "[\"" << jsonEscape(nc.first) << "\"," << nc.second << ']'; }
    h << "],\"negative_layers\":[";
    for (size_t i = 0; i < cv.negativeLayers.size(); ++i) { if (i) h << ','; h << '"' << jsonEscape(cv.negativeLayers[i]) << '"'; }
    h << "],\"raw_blocks\":" << cv.blocks.order.size() << ",\"parser_blocks_total\":" << db.GetObjectCount()
      << ",\"coordinate_resolution_mm\":" << std::setprecision(17) << cv.scale << ",\"raw_by_type\":{";
    first = true;
    for (auto& tc : byType) { if (!first) h << ','; first = false; char b[16]; snprintf(b, sizeof b, "0x%02x", tc.first); h << '"' << b << "\":" << tc.second; }
    h << "}}";
    std::string header = h.str();

    out.write("VBSCENE1", 8);
    wU32(out, 1);  // version
    wU32(out, (uint32_t)header.size());
    out.write(header.data(), header.size());
    wU32(out, (uint32_t)cv.objects.size());

    for (auto& e : cv.objects) {
        std::ostringstream rec;
        wU8(rec, (uint8_t)kindCode(e.kind));
        wU32(rec, (uint32_t)cv.layerIndex[e.layer]);
        wI32(rec, e.net.empty() ? -1 : netIndex[e.net]);
        wU8(rec, (uint8_t)shapeCode(e.shape));
        wF64(rec, e.x); wF64(rec, e.y); wF64(rec, e.width); wF64(rec, e.height); wF64(rec, e.rotation); wF64(rec, e.drill);
        wStr(rec, e.refdes); wStr(rec, e.pin); wStr(rec, e.package); wStr(rec, e.text);
        wU32(rec, (uint32_t)e.properties.size());
        for (auto& kv : e.properties) {
            wStr(rec, kv.first);
            const Prop& p = kv.second;
            wU8(rec, (uint8_t)p.type);
            if (p.type == Prop::STR) wStr(rec, p.s);
            else if (p.type == Prop::INT) wI64(rec, p.i);
            else if (p.type == Prop::BOOL) wU8(rec, p.b ? 1 : 0);
            else wF64(rec, p.d);
        }
        wU32(rec, (uint32_t)e.points.size());
        for (auto& p : e.points) { wF64(rec, p.x); wF64(rec, p.y); }
        wU32(rec, (uint32_t)e.holes.size());
        for (auto& ring : e.holes) { wU32(rec, (uint32_t)ring.size()); for (auto& p : ring) { wF64(rec, p.x); wF64(rec, p.y); } }
        std::string payload = rec.str();
        wU32(out, (uint32_t)payload.size());
        out.write(payload.data(), payload.size());
    }
}

}  // namespace ALLEGRO