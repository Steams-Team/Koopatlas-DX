// worldmap.cpp -- see modbase/worldmap.h.

#include "modbase/worldmap.h"
#include "modbase/log.h"
#include "modbase/game/level/worldmap.h"   // CourseSelectMgr::instance, StorySave::instance

namespace {

bool sameName(const char* a, const char* b)
{
    while (*a && *a == *b)
        a++, b++;
    return *a == *b;
}

const char* variantSuffix(s32 variant)
{
    return variant == 1 ? "b" : variant == 0 ? "" : "?";
}

} // namespace

namespace ModBase { namespace worldmap { void load_orig(::worldmap::WorldMapData* map, s32 world, s32 variant); } }

namespace {

bool sLoaded[::worldmap::cNumWorlds * ::worldmap::cMaxVariants];
ModBase::worldmap::Style sStyle[::worldmap::cNumWorlds * ::worldmap::cMaxVariants];

// The style marker point Fy01 (wii) or Fy02 (newer); anything else is nsmbu.
ModBase::worldmap::Style readStyle(const ::worldmap::WorldMapData* map)
{
    for (s32 i = 0; i < map->numPoints && i < (s32)::worldmap::cMaxPoints; i++) {
        const char* n = map->points[i].name.data;
        if (!n || n[0] != 'F' || n[1] != 'y' || n[2] != '0' || !n[3] || n[4])
            continue;
        if (n[3] == '1') return ModBase::worldmap::Style::Wii;
        if (n[3] == '2') return ModBase::worldmap::Style::Newer;
    }
    return ModBase::worldmap::Style::Nsmbu;
}

const char* styleName(ModBase::worldmap::Style s)
{
    return s == ModBase::worldmap::Style::Wii ? "wii" : s == ModBase::worldmap::Style::Newer ? "newer" : "nsmbu";
}

} // namespace

namespace ModBase { namespace worldmap { void load(::worldmap::WorldMapData* map, s32 world, s32 variant); } }
void ModBase::worldmap::load(::worldmap::WorldMapData* map, s32 world, s32 variant)
{
    ModBase::worldmap::load_orig(map, world, variant);
    if (world >= 0 && world < (s32)::worldmap::cNumWorlds && variant >= 0 && variant < (s32)::worldmap::cMaxVariants) {
        sLoaded[world * 2 + variant] = true;
        sStyle[world * 2 + variant] = readStyle(map);
        if (sStyle[world * 2 + variant] != ModBase::worldmap::Style::Nsmbu)
            ModBase::log("worldmap W", (u32)(world + 1), variantSuffix(variant), ": style ",
                         styleName(sStyle[world * 2 + variant]));
    }
    // Variant 0 is the plain archive (CS_W1) or, when that is missing, 'a'.
    ModBase::log("worldmap W", (u32)(world + 1), variantSuffix(variant), ": ",
                 (u32)map->numPoints, " points, ", (u32)map->numRoutes, " routes");
    if ((u32)map->numPoints >= ::worldmap::cMaxPoints || (u32)map->numRoutes >= ::worldmap::cMaxRoutes)
        ModBase::log("worldmap W", (u32)(world + 1), variantSuffix(variant),
                     ": at the 256 point/route limit; later rows were dropped");
}

namespace ModBase {
namespace worldmap {

bool loaded(u32 world, u32 variant)
{
    return world < ::worldmap::cNumWorlds && variant < ::worldmap::cMaxVariants && sLoaded[world * 2 + variant];
}

Style style(u32 world, u32 variant)
{
    return loaded(world, variant) ? sStyle[world * 2 + variant] : Style::Nsmbu;
}

s32 neighbourCount(s32 world, s32 variant, s32 index)
{
    const ::worldmap::WorldMapData* m = loaded((u32)world, (u32)variant) ? map((u32)world, (u32)variant) : nullptr;
    if (!m || index < 0 || index >= m->numPoints || index >= (s32)::worldmap::cMaxPoints)
        return 0;
    s32 handle[3] = { world, variant, index };
    void* record = worldmapgame::pointRecord(handle);
    if (!record)
        return 0;
    s32 n = 0;
    for (u32 dir = 0; dir < 6; dir++)
        if (worldmapgame::neighbour(record, dir))
            n++;
    return n;
}

const ::worldmap::WorldMapData* map(u32 world, u32 variant)
{
    auto* mgr = (::worldmap::CourseSelectMgrView*)CourseSelectMgr::instance;
    if (!mgr || world >= ::worldmap::cNumWorlds || variant >= ::worldmap::cMaxVariants)
        return nullptr;
    return mgr->maps[world * 2 + variant];
}

const ::worldmap::MapPoint* findPoint(const ::worldmap::WorldMapData* map, const char* name)
{
    if (!map)
        return nullptr;
    for (s32 i = 0; i < map->numPoints && i < (s32)::worldmap::cMaxPoints; i++)
        if (map->points[i].name.data && sameName(map->points[i].name.data, name))
            return &map->points[i];
    return nullptr;
}

bool currentPosition(u32* world, u32* variant, u32* point)
{
    u8* save = (u8*)StorySave::instance;
    if (!save)
        return false;
    *world   = *(u32*)(save + ::worldmap::cSaveCurrentWorld);
    *variant = *(u32*)(save + ::worldmap::cSaveCurrentVariant);
    *point   = *(u32*)(save + ::worldmap::cSaveCurrentPoint);
    return true;
}

} // namespace worldmap
} // namespace ModBase
