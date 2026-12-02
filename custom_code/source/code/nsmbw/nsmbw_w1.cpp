// nsmbw_w1.cpp -- World 1 changes for the Koopatlas DX port of New Super Mario Bros. Wii.
//
// Built only by patches/nsmbw-w1 (build.py merges it into a copy of source/). Every hook here is a
// no-op unless the map is marked wii style (hidden point Fy01, modbase/worldmap.h), so this build is
// safe for other worlds too. Hooks: hooks/nsmbw/nsmbw_w1.hks.
//
// The path guards that used to live here (path step, walk stops, walk end, level entry) are generic
// safety and are now the framework's code/framework/map_guards.cpp.
//
// Deluxe (Switch) v1.0.0 only.

#include "core/types.h"
#include "modbase/log.h"
#include "modbase/worldmap.h"

namespace nsmbwgame {
s32 courseNo(s32* handle);                           // the point's course number (-1: none)
s32 courseCleared(u32 world, u32 course);            // normal exit cleared
}

namespace NsmbwW1 {
s32 profileId_orig(s32 world, s32 slot);
s32 profileId(s32 world, s32 slot);
s32 checkMovable_orig(void* mgr, s32* handle, u32 dir, s32 a4);
s32 checkMovable(void* mgr, s32* handle, u32 dir, s32 a4);
}

namespace {

constexpr s32 cGoomba = 899;    // CourseSelectW2Kuribo (World 2's map Goomba)

bool isWii(s32 world, s32 variant)
{
    return world >= 0 && variant >= 0 &&
           ModBase::worldmap::style((u32)world, (u32)variant) == ModBase::worldmap::Style::Wii;
}

// Connect record (104 bytes): +8 name.
const char* recordName(void* r)
{
    if (r == nullptr)
        return "-";
    const char* s = *(const char**)((u8*)r + 8);
    return s ? s : "?";
}

} // namespace

// EnemyMgr::getProfileID(world, slot) (sub_6021EE50): the map enemy profile of a world's slot. On a wii
// World 1, slot 1 is World 2's Goomba instead of the Piranha Plant (886). It starts on the point flagged
// W1PakkunA, as the Piranha did; its model (kuribo) is in cobPack.pack, which every world loads.
s32 NsmbwW1::profileId(s32 world, s32 slot)
{
    s32 id = profileId_orig(world, slot);
    if (world == 0 && slot == 1 && (isWii(0, 0) || isWii(0, 1)))
        return cGoomba;
    return id;
}

// Diagnostics (RouteMgr::checkMovable) on wii maps: a refused walk from a level point, once per point and
// direction.
s32 NsmbwW1::checkMovable(void* mgr, s32* handle, u32 dir, s32 a4)
{
    s32 ok = checkMovable_orig(mgr, handle, dir, a4);
    static u32 seen[32];
    static u32 nseen = 0;
    if (ok || dir >= 6 || nseen >= 32 || !isWii(handle[0], handle[1]))
        return ok;
    void* point = worldmapgame::pointRecord(handle);
    void* next = point ? worldmapgame::neighbour(point, dir) : nullptr;
    const char* name = recordName(point);
    if (next == nullptr || name[0] != 'W')
        return ok;
    u32 key = ((u32)handle[2] << 8) | dir;
    for (u32 i = 0; i < nseen; i++)
        if (seen[i] == key)
            return ok;
    seen[nseen++] = key;
    s32 course = nsmbwgame::courseNo(handle);
    ModBase::log("nsmbw-w1: refused: ", name, " direction ", dir, " towards ", recordName(next), "; its course ",
                 course, course >= 0 ? (nsmbwgame::courseCleared((u32)handle[0], (u32)course) ? " cleared" : " not cleared") : "");
    return ok;
}

// Course slots: the framework's course_slots.cpp hooks sub_6040E5B0 (point Fq05 -> course 57's entry).
