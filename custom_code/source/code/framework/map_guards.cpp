// map_guards.cpp -- world-map reads the game does without checking, made safe for custom maps.
//
// Each guard acts only where the game would read through a null pointer and crash; on data the
// game handles (every vanilla map) it calls the original and changes nothing. They are on for
// every style: ported maps (Wii and Newer) were the ones that hit them, and a custom map of any
// style can. Found with the NSMBW World 1 port (ledger F0274-F0277, F0281).
//
//   path step   CourseSelectPlayer::getMoveNextPoint_ (0x601D84D4) steps to the neighbour in `dir`
//               without checking it (crash main+0x1D8500). No neighbour: stay on the point and
//               return 6 ("the walk ends here"), which every caller handles.
//   walk stops  Mario's walk-length loop (0x601C6F7C) asks isWalkStop (0x601C6D90) at each point and
//               keeps going through bends; after a guarded step it must end there, or it would step
//               from the same bend for ever.
//   walk end    CourseSelectPlayer::calcCameraPoint_ (0x601C6C14) reads the neighbour unchecked
//               (crash main+0x1C6C54). No neighbour: the end stays {-1,-1,-1}, which 0x601C6F34
//               already reads as "the current point".
//   level entry WorldMgr::onAreaChange (0x6040D310) enters LevelInfo +0x1E (area) at +0x1F
//               (entrance) without checking the course has that area (crash main+0x40D33C).
//               A missing area falls back to the course's first one at its default entrance.
//
// Each case is logged (16 lines at most: a stuck caller would flood the log).
//
// Deluxe (Switch) v1.0.0 only.

#include "modbase/worldmap.h"
#include "modbase/log.h"
#include "level/level.h"

namespace ModBase { namespace mapGuards {
s32 pathStep_orig(void* self, s32* cur, u32 dir, s32* out);
s32 pathStep(void* self, s32* cur, u32 dir, s32* out);
s32 walkStops(s32 a1, s32* handle);
s32 walkEnd_orig(s32* actor, s32* handle, u32 dir);
s32 walkEnd(s32* actor, s32* handle, u32 dir);
s32 levelEntry_orig(u8* info);
s32 levelEntry(u8* info);
} }

namespace {

bool sStepFailed = false;   // the last path step had no neighbour to go to
u32 sReported = 0;

bool report()
{
    if (sReported >= 16)
        return false;
    sReported++;
    return true;
}

bool hasNeighbour(s32* handle, u32 dir)
{
    void* point = worldmapgame::pointRecord(handle);
    return point && worldmapgame::neighbour(point, dir);
}

} // namespace

s32 ModBase::mapGuards::pathStep(void* self, s32* cur, u32 dir, s32* out)
{
    sStepFailed = false;
    if (!hasNeighbour(cur, dir)) {
        out[0] = cur[0];
        out[1] = cur[1];
        out[2] = cur[2];
        sStepFailed = true;
        if (report())
            ModBase::log("map guard: no neighbour in direction ", dir, " at point W", (u32)(cur[0] + 1),
                         " variant ", (u32)cur[1], " index ", (u32)cur[2], "; the walk stops there");
        return 6;
    }
    return pathStep_orig(self, cur, dir, out);
}

s32 ModBase::mapGuards::walkStops(s32 a1, s32* handle)
{
    if (sStepFailed) {
        sStepFailed = false;
        return 1;
    }
    if (ModBase::worldmap::isPipe(handle))
        return 1;   // a newer pipe is a stop even between two routes (map_pipes.cpp)
    return worldmapgame::isWalkStop(a1, handle);
}

// actor +1156/+1160/+1164 (words 289-291): where the walk from `handle` in `dir` ends.
s32 ModBase::mapGuards::walkEnd(s32* actor, s32* handle, u32 dir)
{
    if (!hasNeighbour(handle, dir)) {
        actor[289] = actor[290] = actor[291] = -1;
        if (report())
            ModBase::log("map guard: walk end: no neighbour in direction ", dir, " at point W", (u32)(handle[0] + 1),
                         " variant ", (u32)handle[1], " index ", (u32)handle[2], "; the walk ends there");
        return -1;
    }
    return walkEnd_orig(actor, handle, dir);
}

s32 ModBase::mapGuards::levelEntry(u8* info)
{
    Level* level = Level::instance;
    if (level && !level->getArea(info[0x1E])) {
        u32 want = info[0x1E], entrance = info[0x1F];
        for (u32 a = 0; a < 4; a++)
            if (level->getArea(a)) {
                info[0x1E] = (u8)a;
                info[0x1F] = 255;
                break;
            }
        ModBase::log("map guard: level entry: the course has no area ", want, " (entrance ", entrance, "); area ",
                     (u32)info[0x1E], " at its default entrance instead");
    }
    return levelEntry_orig(info);
}
