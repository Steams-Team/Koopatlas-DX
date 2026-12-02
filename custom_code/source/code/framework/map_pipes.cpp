// map_pipes.cpp -- newer style: pipe points that take Mario to another map (Newer's map exits).
//
// Only maps marked newer (hidden point Fy02, modbase/worldmap.h) are touched; on every other map
// every hook returns the game's own answer.
//
// How Deluxe moves Mario between maps (ledger F0349):
//   - Worlds 1-9 are walked into one another (routes through W?J? junctions); a world's two halves
//     (W5a/W5b, W8a/W8b) are joined by link points instead: Flag1 link1-link5, one point in each half.
//   - When a walk ends on a point, CourseSelectPlayer::checkChangeStateAtArrived_ (0x601D42EC) asks
//     CourseSelectRouteLib::checkLinkFlag (0x601D9D84). Yes: the player walks on "through" the point
//     (state at 0x60C8A9BC) and orders the scene change event (34; 35 in World 8).
//   - At its cut 70, 0x601CD574 asks CourseSelectRouteLib::getNextSceneInfo (0x601E0E04) for the
//     point to come out at (the point with the same link flag in the world's other half), puts Mario
//     and his followers there, stores it in the story save (+412 world, +416 variant, +420 point),
//     moves the camera, and walks him to that point's only neighbour (0x601E04F4). A landing point
//     without exactly one neighbour leaves that walk at {-1,-1,-1}: a crash.
//   - The warp-pipe menu (Flag3 dokan, F0317) instead flies Mario to a world's start; it cannot aim
//     at a point, and only the first dokan point of a map is ever used.
//
// A newer pipe is a point named Fw<two hex digits> (the pipe number, 00-ff). Its other end is the
// point with the same name on another map (any world or half; the other map must be newer style
// too). A pipe is the map node itself: a dead end or a node on a path (any number of routes), and a
// walk always ends on it (map_guards.cpp), as Koopatlas stops on its map-change nodes. A pipe
// without a valid partner, or whose partner has no route, is a plain point (logged once); a
// link-flagged point on a newer map whose other half has no partner is too, instead of the crash.
//
// The trip borrows the warp-pipe network's player states (CourseSelectPlayer, ledger F0350) and the
// link scene change:
//   1. arrival (0x601D42EC): Mario goes into the pipe (InDokan, 0x60C8AA28): he sinks 120 below the
//      point, his followers follow him in, then WaitInDokan waits for them;
//   2. WaitInDokan's next state, WaitWarpMenu (init 0x601C9630), would open the pipe menu (event 75):
//      on a pipe it orders the scene change (event 34/35) instead and idles;
//   3. cut 70 moves everyone to the partner (getNextSceneInfo answers it; for a partner with several
//      routes 0x601E04F4 answers its first neighbour, which cut 70 needs); Mario then rises out of it
//      (OutDokan, 0x60C8AA4C), his followers after him;
//   5. OutDokan would then walk him on to the point he came from: on a pipe he stands on it instead
//      (wait state), as Newer's maps leave him on the entrance node;
//   4. the pipe's height: the pipe states aim at 0x601E1000, a dokan point's position + 60 (the 3D
//      pipe model). A newer pipe is flat, so it answers the point's own position.
// checkLinkFlag still answers yes for a pipe (a walk-through trip), for any other caller.
//
// Deluxe (Switch) v1.0.0 only.

#include "modbase/worldmap.h"
#include "modbase/log.h"

namespace ModBase { namespace mapPipes {
bool checkLinkFlag_orig(const s32* pos);
bool checkLinkFlag(const s32* pos);
s32 nextSceneInfo_orig(const s32* pos, s32* out);
s32 nextSceneInfo(const s32* pos, s32* out);
s32 arrived_orig(u8* player);
s32 arrived(u8* player);
void waitMenuInit_orig(u8* player);
void waitMenuInit(u8* player);
s32 landing_orig(const s32* pos, s32* out);
s32 landing(const s32* pos, s32* out);
void outExec_orig(u8* player);
void outExec(u8* player);
void sceneCut_orig(u8* player, s32 arg);
void sceneCut(u8* player, s32 arg);
f32 pipeTop_orig(f32* out, const s32* pos);
f32 pipeTop(f32* out, const s32* pos);

// CourseSelectPlayer (symbols/level/worldmap_paths.sym)
extern u8 stateInDokan[];
extern u8 stateOutDokan[];
void changeState(u8* player, u8* state);
void orderEvent(u8* player, s32 event, s32 arg);
void toWait(u8* player);                        // stand still (wait state 0x60C8A8E4)
s32 direction(const s32* from, const s32* to);  // 0-5
} }

namespace {

using ModBase::worldmap::Style;

constexpr s32 cWorlds = (s32)::worldmap::cNumWorlds;
constexpr s32 cVariants = (s32)::worldmap::cMaxVariants;

// CourseSelectPlayer fields
constexpr u32 cPos = 0x50;          // f32[3], y up
constexpr u32 cAt = 0x408;          // MapPos: the point Mario is on
constexpr u32 cNext = 0x414;        // MapPos: the point he walks to
constexpr u32 cPipeWait = 0x120;    // InDokan/OutDokan frame counter; OutDokan ends after it reaches 0
constexpr u32 cMenuStep = 0x3F4;    // WaitWarpMenu's step: 0 menu, 1 backing out, else nothing
constexpr u32 cDir = 0x444;         // walk direction 0-5
constexpr f32 cSink = 120.0f;       // InDokan's depth below the pipe top (0x60AFC20C)
constexpr s32 cOpposite[6] = { 1, 0, 3, 2, 5, 4 };   // OutDokan turns its direction round (0x60AFD168)

s32 hexDigit(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

// "Fw<hh>" -> hh, else -1.
s32 pipeNumber(const char* n)
{
    if (!n || n[0] != 'F' || n[1] != 'w' || !n[2] || !n[3] || n[4])
        return -1;
    s32 hi = hexDigit(n[2]), lo = hexDigit(n[3]);
    return hi < 0 || lo < 0 ? -1 : hi * 16 + lo;
}

bool isNewer(s32 world, s32 variant)
{
    return world >= 0 && world < cWorlds && variant >= 0 && variant < cVariants &&
           ModBase::worldmap::style((u32)world, (u32)variant) == Style::Newer;
}

const char* pointName(const s32* pos)
{
    const ::worldmap::WorldMapData* m = ModBase::worldmap::map((u32)pos[0], (u32)pos[1]);
    if (!m || pos[2] < 0 || pos[2] >= m->numPoints || pos[2] >= (s32)::worldmap::cMaxPoints)
        return nullptr;
    return m->points[pos[2]].name.data;
}

// The pipe number of a point on a newer map, else -1.
s32 newerPipe(const s32* pos)
{
    return isNewer(pos[0], pos[1]) ? pipeNumber(pointName(pos)) : -1;
}

u32 sReported = 0;
s32 sReportedPipe[16];

// Log one line per pipe number, 16 at most.
bool reportPipe(s32 pipe)
{
    for (u32 i = 0; i < sReported; i++)
        if (sReportedPipe[i] == pipe)
            return false;
    if (sReported >= 16)
        return false;
    sReportedPipe[sReported++] = pipe;
    return true;
}

// The other end of pipe `pipe` (the first other point with its name on a newer map, worlds in
// order, a before b); false when there is none or it has no route.
bool partner(const s32* pos, s32 pipe, s32* out)
{
    for (s32 w = 0; w < cWorlds; w++)
        for (s32 v = 0; v < cVariants; v++) {
            if (!isNewer(w, v))
                continue;
            const ::worldmap::WorldMapData* m = ModBase::worldmap::map((u32)w, (u32)v);
            if (!m)
                continue;
            for (s32 i = 0; i < m->numPoints && i < (s32)::worldmap::cMaxPoints; i++) {
                if ((w == pos[0] && v == pos[1] && i == pos[2]) || pipeNumber(m->points[i].name.data) != pipe)
                    continue;
                s32 n = ModBase::worldmap::neighbourCount(w, v, i);
                if (n < 1) {
                    if (reportPipe(pipe))
                        ModBase::log("map pipes: pipe ", m->points[i].name.data, " in W", (u32)(w + 1), v ? "b" : "",
                                     " has no route; the pipe is closed");
                    return false;
                }
                out[0] = w;
                out[1] = v;
                out[2] = i;
                return true;
            }
        }
    if (reportPipe(pipe))
        ModBase::log("map pipes: pipe ", pointName(pos), " in W", (u32)(pos[0] + 1), pos[1] ? "b" : "",
                     " has no other end on a newer map; the pipe is closed");
    return false;
}

// Is this point an open newer pipe (a trip starts here)?
bool isTrip(const s32* pos)
{
    s32 pipe = newerPipe(pos);
    s32 to[3];
    return pipe >= 0 && partner(pos, pipe, to);
}

s32 sceneEvent(const s32* pos)
{
    return pos[0] == 7 ? 35 : 34;   // as the walk-through state (0x601D6EC8)
}

} // namespace

bool ModBase::mapPipes::checkLinkFlag(const s32* pos)
{
    bool link = checkLinkFlag_orig(pos);
    if (!isNewer(pos[0], pos[1]))
        return link;
    s32 pipe = pipeNumber(pointName(pos));
    s32 to[3] = { -1, -1, -1 };
    if (pipe >= 0)
        return partner(pos, pipe, to);
    // A link point: the game's own partner (the world's other half) must exist and be a dead end.
    if (link && (nextSceneInfo_orig(pos, to) != 1 || ModBase::worldmap::neighbourCount(to[0], to[1], to[2]) != 1)) {
        if (reportPipe(0x100 + pos[2]))
            ModBase::log("map pipes: link point ", pointName(pos), " in W", (u32)(pos[0] + 1), pos[1] ? "b" : "",
                         " has no dead-end partner in the other half; it is a plain point");
        return false;
    }
    return link;
}

s32 ModBase::mapPipes::nextSceneInfo(const s32* pos, s32* out)
{
    s32 pipe = newerPipe(pos);
    if (pipe >= 0 && partner(pos, pipe, out)) {
        ModBase::log("map pipes: ", pointName(pos), " W", (u32)(pos[0] + 1), pos[1] ? "b" : "", " -> W",
                     (u32)(out[0] + 1), out[1] ? "b" : "", " point ", (u32)out[2]);
        return 1;
    }
    return nextSceneInfo_orig(pos, out);
}

// 1. A walk ended on an open pipe: into it.
s32 ModBase::mapPipes::arrived(u8* player)
{
    if (!isTrip((s32*)(player + cAt)))
        return arrived_orig(player);
    changeState(player, stateInDokan);
    return 1;
}

// 2. Everyone is in the pipe: the scene change instead of the pipe menu. Step 2 leaves
// WaitWarpMenu's execute idle until cut 70 moves Mario on.
void ModBase::mapPipes::waitMenuInit(u8* player)
{
    const s32* at = (s32*)(player + cAt);
    if (!isTrip(at)) {
        waitMenuInit_orig(player);
        return;
    }
    *(s32*)(player + cMenuStep) = 2;
    orderEvent(player, sceneEvent(at), 0);
}

// 3. Cut 70 put Mario on the other end: start him under it and bring him up.
void ModBase::mapPipes::sceneCut(u8* player, s32 arg)
{
    s32* at = (s32*)(player + cAt);
    bool trip = isTrip(at);     // before the cut, Mario is on the pipe he went into
    sceneCut_orig(player, arg);
    s32* next = (s32*)(player + cNext);
    if (!trip || newerPipe(at) < 0 || landing(at, next) != 1)
        return;
    ((f32*)(player + cPos))[1] -= cSink;
    s32 dir = direction(at, next);
    *(s32*)(player + cDir) = (u32)dir < 6 ? cOpposite[dir] : dir;
    changeState(player, stateOutDokan);
}

// 4. A newer pipe's top is the point itself.
f32 ModBase::mapPipes::pipeTop(f32* out, const s32* pos)
{
    void* record = newerPipe(pos) >= 0 ? worldmapgame::pointRecord((s32*)pos) : nullptr;
    if (!record)
        return pipeTop_orig(out, pos);
    const f32* p = (const f32*)((u8*)record + 72);     // the point's position (as cut 70 reads it)
    for (u32 i = 0; i < 3; i++)
        out[i] = p[i];
    return out[1];
}

// 3. Cut 70's walk needs one neighbour: a pipe with several routes answers its first.
s32 ModBase::mapPipes::landing(const s32* pos, s32* out)
{
    s32 n = landing_orig(pos, out);
    void* record = n != 1 && newerPipe(pos) >= 0 ? worldmapgame::pointRecord((s32*)pos) : nullptr;
    for (u32 d = 0; record && d < 6; d++)
        if (const s32* next = (const s32*)worldmapgame::neighbour(record, d)) {
            out[0] = next[21];  // the neighbour's handle, as 0x601E04F4 reads it (+84, +88, +96)
            out[1] = next[22];
            out[2] = next[24];
            return 1;
        }
    return n;
}

// 5. Out of a pipe: stand on it instead of walking on.
void ModBase::mapPipes::outExec(u8* player)
{
    if (*(s32*)(player + cPipeWait) <= 0 && newerPipe((s32*)(player + cAt)) >= 0) {
        toWait(player);
        return;
    }
    outExec_orig(player);
}

bool ModBase::worldmap::isPipe(const s32* pos)
{
    return newerPipe(pos) >= 0;
}
