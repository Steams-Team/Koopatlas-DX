// course_slots.cpp -- more levels per world than the save keeps clears for (Koopatlas DX's slot hook).
//
// The save keeps a clear flag (and the star coins) only for some courses of each world:
// CourseSlot_getIndex(world 0-8, course, ura) (0x6040E5B0) maps a course to its entry in
// the 123-entry clear table (normal exits) or the 82-entry one (secret exits), or -1. Every
// ClearFlagHolder and StarCoinHolder read, set and erase goes through it (ledger F0301,
// F0332, F0337). World 1 tracks normal courses 0-4 only, so a sixth level (W106, course 5)
// is never recorded as cleared and the paths it opens stay shut.
//
// A world that needs more asks for it in its own archive: a point named "Fq<two hex
// digits>" (hidden, no road to it; Koopatlas DX writes it) marks that course number as one
// the map uses although the save does not track it. Each marked course then borrows another
// course's entry, planned once for all worlds (the game parses every map at boot):
//
//  1. a course the same world tracks but no point of its maps (both variants) uses, in this
//     order: 57 (W?X0), 12+world (W?S0), 19 (ghost house), 20, 21 (towers), 22 (castle),
//     36 (airship), 41, 42 (W8 castle / Bowser), the normal courses 0-11, then the enemy
//     courses 31-33, 54-56;
//  2. the same order again, now taking courses whose points open nothing on that exit
//     (MapPoint::numUnlockPaths/numUnlockNodes of the exit both 0): their own clear only
//     coloured the level. Never the start (37) or a castle (22, 23, 41, 42);
//  3. what is still missing borrows unused entries (rule 1) of the other worlds, from
//     World 9 down to World 1.
//
// A point named "Fr<two hex digits>" says that course's entry may be lent although a point
// uses its number: Koopatlas DX writes it for placeholders the game's code needs but the
// player never reaches (a hidden W1S0, map enemies standing on hidden points). Enemy courses
// are lent only that way (the map enemies record their battles there). Toad houses (23-30,
// 46-53) are never lent: the game erases house entries on its own (reviveTargetKinokoHouse
// 0x603F75FC walks every house course of worlds 1-7). A lending course answers -1 for that
// exit, so world totals (calcGoalNumWorld_) count each entry once. Normal and secret entries
// are planned separately. Without any Fq point every course maps as before. Koopatlas DX's
// kdx/rules.py (slot_plan, global_slot_plan) computes the same plan.

#include "modbase/worldmap.h"
#include "modbase/log.h"

namespace {

constexpr s32 cCourses = (s32)::worldmap::cMaxCourses;     // 58 per world
constexpr s32 cWorlds = (s32)::worldmap::cNumWorlds;

s32 hexDigit(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

// 0x6040D864: point name -> 0-based course number in its world, -1 for none.
s32 courseIndex(const char* n)
{
    if (!n || n[0] != 'W' || !n[1] || !n[2] || !n[3] || n[4])
        return -1;
    s32 v = hexDigit(n[3]);
    if (v < 0) v = 0;
    switch (n[2]) {
    case '0': return v - 1;
    case 'S': { s32 w = n[1] - '1'; return (w >= 0 && w < 5) ? 12 + w : 12; }
    case 'A': return 36;
    case 'B': return v + 41;
    case 'C': return v + 22;
    case 'G': return 19;
    case 'K': return v > 7 ? v + 38 : v + 23;
    case 'M': return 37;
    case 'T': return v + 20;
    case 'W': return 34;
    case 'X': return 57;
    default:  return -1;
    }
}

// "F<kind><hex><hex>" -> the course, else -1. Kind 'q': needs an entry; 'r': may lend its entry.
s32 markedCourse(const char* n, char kind)
{
    if (!n || n[0] != 'F' || n[1] != kind || !n[2] || !n[3] || n[4])
        return -1;
    s32 hi = hexDigit(n[2]), lo = hexDigit(n[3]);
    if (hi < 0 || lo < 0)
        return -1;
    s32 c = hi * 16 + lo;
    return c < cCourses ? c : -1;
}

bool isHouse(s32 c)  { return (c >= 23 && c <= 30) || (c >= 46 && c <= 53); }
bool isEnemy(s32 c)  { return (c >= 31 && c <= 33) || (c >= 54 && c <= 56); }
bool isCastle(s32 c) { return c == 22 || c == 23 || c == 41 || c == 42; }

struct World
{
    bool have;                    // a map of this world was loaded
    bool any;                     // it has Fq points
    bool used[cCourses];          // a point uses the course number
    bool opens[2][cCourses];      // [ura]: a point of the course opens something on that exit
    bool marked[cCourses];        // Fq
    bool allowed[cCourses];       // Fb
    bool lent[2][cCourses];       // entry already given away
};

// pass 1: unused (or Fb); pass 2: used but silent on that exit
bool lendable(const World& w, s32 b, s32 u, s32 pass)
{
    if (b < 0 || b >= cCourses || isHouse(b) || b == 37 || w.marked[b] || w.lent[u][b])
        return false;
    if (w.allowed[b])
        return pass == 1;
    if (isEnemy(b))
        return false;
    if (pass == 1)
        return !w.used[b];
    return w.used[b] && !w.opens[u][b] && !isCastle(b);
}

struct Target { s8 world; s8 course; };   // world -1: own entry; -2: none (lent out)

struct Plan
{
    bool valid;
    const void* maps[cWorlds][2];
    s32 points[cWorlds][2];
    Target to[cWorlds][2][cCourses];
};

Plan sPlan;
World sWorlds[cWorlds];

const s8 cOrder[] = { 57, -1, 19, 20, 21, 22, 36, 41, 42, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11,
                      31, 32, 33, 54, 55, 56 };
constexpr s32 cOrderLen = (s32)(sizeof(cOrder) / sizeof(cOrder[0]));

s32 orderCourse(s32 k, s32 world) { return cOrder[k] < 0 ? 12 + world : cOrder[k]; }

void readWorld(s32 world, World& w)
{
    for (s32 c = 0; c < cCourses; c++) {
        w.used[c] = w.marked[c] = w.allowed[c] = false;
        w.opens[0][c] = w.opens[1][c] = w.lent[0][c] = w.lent[1][c] = false;
    }
    w.have = w.any = false;
    for (u32 v = 0; v < ::worldmap::cMaxVariants; v++) {
        const ::worldmap::WorldMapData* m =
            ModBase::worldmap::loaded((u32)world, v) ? ModBase::worldmap::map((u32)world, v) : nullptr;
        sPlan.maps[world][v] = m;
        sPlan.points[world][v] = m ? m->numPoints : -1;
        if (!m)
            continue;
        w.have = true;
        for (s32 i = 0; i < m->numPoints && i < (s32)::worldmap::cMaxPoints; i++) {
            const ::worldmap::MapPoint& pt = m->points[i];
            const char* n = pt.name.data;
            s32 c = courseIndex(n);
            if (c >= 0 && c < cCourses) {
                w.used[c] = true;
                for (s32 u = 0; u < 2; u++)
                    if (pt.numUnlockPaths[u] > 0 || pt.numUnlockNodes[u] > 0)
                        w.opens[u][c] = true;
            }
            c = markedCourse(n, 'q');
            if (c >= 0) {
                w.marked[c] = true;
                w.any = true;
            }
            c = markedCourse(n, 'r');
            if (c >= 0)
                w.allowed[c] = true;
        }
    }
}

void makePlan(s32 (*orig)(u32, u32, s32))
{
    bool any = false;
    for (s32 w = 0; w < cWorlds; w++) {
        readWorld(w, sWorlds[w]);
        any = any || sWorlds[w].any;
        for (s32 u = 0; u < 2; u++)
            for (s32 c = 0; c < cCourses; c++)
                sPlan.to[w][u][c] = { -1, -1 };
    }
    sPlan.valid = true;
    if (!any)
        return;
    for (s32 u = 0; u < 2; u++) {
        // 1-2: each world's own entries
        for (s32 w = 0; w < cWorlds; w++) {
            World& W = sWorlds[w];
            for (s32 c = 0; c < cCourses && W.any; c++) {
                if (!W.marked[c] || orig((u32)w, (u32)c, u) >= 0)
                    continue;
                for (s32 pass = 1; pass <= 2 && sPlan.to[w][u][c].world < 0; pass++)
                    for (s32 k = 0; k < cOrderLen; k++) {
                        s32 b = orderCourse(k, w);
                        if (lendable(W, b, u, pass) && orig((u32)w, (u32)b, u) >= 0) {
                            sPlan.to[w][u][c] = { (s8)w, (s8)b };
                            sPlan.to[w][u][b] = { -2, -2 };
                            W.lent[u][b] = true;
                            break;
                        }
                    }
            }
        }
        // 3: the other worlds' unused entries, World 9 down to World 1
        for (s32 w = 0; w < cWorlds; w++) {
            World& W = sWorlds[w];
            for (s32 c = 0; c < cCourses && W.any; c++) {
                if (!W.marked[c] || orig((u32)w, (u32)c, u) >= 0 || sPlan.to[w][u][c].world >= 0)
                    continue;
                for (s32 d = cWorlds - 1; d >= 0 && sPlan.to[w][u][c].world < 0; d--) {
                    if (d == w || !sWorlds[d].have)
                        continue;
                    for (s32 k = 0; k < cOrderLen; k++) {
                        s32 b = orderCourse(k, d);
                        if (lendable(sWorlds[d], b, u, 1) && orig((u32)d, (u32)b, u) >= 0) {
                            sPlan.to[w][u][c] = { (s8)d, (s8)b };
                            sPlan.to[d][u][b] = { -2, -2 };
                            sWorlds[d].lent[u][b] = true;
                            break;
                        }
                    }
                }
                if (sPlan.to[w][u][c].world < 0)
                    ModBase::log("course slots W", (u32)(w + 1), ": no free entry left for course ", (u32)c,
                                 u ? " (secret exit)" : "");
            }
        }
    }
    for (s32 w = 0; w < cWorlds; w++)
        for (s32 u = 0; u < 2; u++)
            for (s32 c = 0; c < cCourses; c++) {
                const Target& t = sPlan.to[w][u][c];
                if (t.world >= 0)
                    ModBase::log("course slots W", (u32)(w + 1), ": course ", (u32)c, u ? " secret exit" : "",
                                 " keeps its clear in W", (u32)(t.world + 1), " course ", (u32)t.course, "'s entry");
            }
}

bool planFresh()
{
    if (!sPlan.valid)
        return false;
    for (s32 w = 0; w < cWorlds; w++)
        for (u32 v = 0; v < ::worldmap::cMaxVariants; v++) {
            const ::worldmap::WorldMapData* m =
                ModBase::worldmap::loaded((u32)w, v) ? ModBase::worldmap::map((u32)w, v) : nullptr;
            if (sPlan.maps[w][v] != m || sPlan.points[w][v] != (m ? m->numPoints : -1))
                return false;
        }
    return true;
}

} // namespace

namespace ModBase { namespace courseSlots {

s32 getIndex_orig(u32 world, u32 course, s32 ura);

s32 getIndex(u32 world, u32 course, s32 ura)
{
    // until every world map is parsed (boot), courses map as in the game: the plan needs all of them
    if (world >= (u32)cWorlds || course >= (u32)cCourses || !ModBase::worldmap::loaded(world, 0)
        || !ModBase::worldmap::loaded(cWorlds - 1, 0))
        return getIndex_orig(world, course, ura);
    if (!planFresh())
        makePlan(getIndex_orig);
    const Target& t = sPlan.to[world][ura ? 1 : 0][course];
    if (t.world == -2)
        return -1;
    if (t.world >= 0)
        return getIndex_orig((u32)t.world, (u32)t.course, ura);
    return getIndex_orig(world, course, ura);
}

} } // namespace ModBase::courseSlots
