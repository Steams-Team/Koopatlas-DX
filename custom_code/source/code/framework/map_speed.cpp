// map_speed.cpp -- a world map path can have its own speed (Koopatlas's path speed).
//
// CourseSelectPlayer::initMove_ (0x601D55A4) starts each segment. It reads the move
// speed of the segment's AnimType (getAnmData_ 0x601C6BF0, +8), scales it by the climb
// ratio on up/down segments, and stores it at player +0xC8 (vstr s16 at 0x601D59FC).
// That one store is replaced by a call to mapSpeedStoreR4 (map_speed_asm.s), which
// stores speed * the path's factor instead.
//
// The player keeps the segment's ends as {world, variant, point index} at +0x408 (from)
// and +0x414 (to); the index is the row of WorldMapData::points (node lookup 0x601DFFE4:
// nodes[world * 2 + variant] + index * 0x68).
//
// routeWn.csv cannot carry the speed: the parser skips its third column with a fixed
// cursor += 3 (0x6017D4F4), so any text there breaks the next row. Instead a map lists
// its fast and slow paths as hidden points (no road to them):
//     Fv<d1><d2>    value = d1 * 64 + d2 = route row * 16 + speed code     e.g. Fv0A
// (digits 0-9 A-Z a-z _ -; point names are 4 characters). The route row is the path's
// 0-based row in routeWn.csv; the code indexes cSpeeds.
// Koopatlas DX writes these points from the World Maker's Speed field.

#include "modbase/worldmap.h"
#include "modbase/log.h"

namespace {

const float cSpeeds[16] = { 0.25f, 0.5f, 0.7f, 0.75f, 0.8f, 0.85f, 0.9f, 0.95f,
                            1.25f, 1.5f, 2.0f, 2.5f, 3.0f, 3.5f, 4.0f, 5.0f };

s32 digit64(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'A' && c <= 'Z') return c - 'A' + 10;
    if (c >= 'a' && c <= 'z') return c - 'a' + 36;
    if (c == '_') return 62;
    if (c == '-') return 63;
    return -1;
}

struct Location { s32 world, variant, index; };

const char* pointName(const ::worldmap::WorldMapData* map, s32 index)
{
    if (index < 0 || index >= map->numPoints || index >= (s32)::worldmap::cMaxPoints)
        return nullptr;
    return map->points[index].name.data;
}

// "R" + a + b == id?
bool isRoute(const char* id, const char* a, const char* b)
{
    if (!id || id[0] != 'R')
        return false;
    s32 k = 1;
    for (s32 i = 0; a[i]; i++, k++)
        if (id[k] != a[i])
            return false;
    for (s32 i = 0; b[i]; i++, k++)
        if (id[k] != b[i])
            return false;
    return id[k] == 0;
}

// The factor for route row `row` of the map, 1 when it has none.
float factorOf(const ::worldmap::WorldMapData* map, s32 row)
{
    for (s32 i = 0; i < map->numPoints && i < (s32)::worldmap::cMaxPoints; i++) {
        const char* n = map->points[i].name.data;
        if (!n || n[0] != 'F' || n[1] != 'v' || n[2] == 0 || n[3] == 0 || n[4] != 0)
            continue;
        s32 hi = digit64(n[2]), lo = digit64(n[3]);
        if (hi < 0 || lo < 0)
            continue;
        s32 v = hi * 64 + lo;
        if (v / 16 == row)
            return cSpeeds[v % 16];
    }
    return 1.0f;
}

} // namespace

namespace ModBase { namespace mapSpeed {

float scale(const u8* player, float speed)
{
    if (!player)
        return speed;
    const Location* from = (const Location*)(player + 0x408);
    const Location* to = (const Location*)(player + 0x414);
    if (from->world != to->world || from->variant != to->variant ||
        from->world < 0 || from->world >= (s32)::worldmap::cNumWorlds ||
        from->variant < 0 || from->variant >= (s32)::worldmap::cMaxVariants)
        return speed;
    if (!ModBase::worldmap::loaded(from->world, from->variant))
        return speed;
    const ::worldmap::WorldMapData* map = ModBase::worldmap::map(from->world, from->variant);
    if (!map)
        return speed;
    const char* a = pointName(map, from->index);
    const char* b = pointName(map, to->index);
    if (!a || !b)
        return speed;
    for (s32 r = 0; r < map->numRoutes && r < (s32)::worldmap::cMaxRoutes; r++) {
        const char* id = map->routes[r].id.data;
        if (isRoute(id, a, b) || isRoute(id, b, a))
            return speed * factorOf(map, r);
    }
    return speed;
}

} } // namespace ModBase::mapSpeed
