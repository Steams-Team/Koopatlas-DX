// modbase/worldmap.h -- read the world maps the game parsed, at runtime.
//
// The game parses every CS_W<n> archive (worlds 1-9, variants a/b) at boot.
// This part logs one line per map as it loads:
//
//   [ModBase] worldmap W1: 72 points, 134 routes
//
// so a custom world can be checked in the Ryujinx log before walking it, and
// gives typed access to the parsed data (game/worldmap.h):
//
//   const worldmap::WorldMapData* w1 = ModBase::worldmap::map(0, 0);
//   const worldmap::MapPoint* p = ModBase::worldmap::findPoint(w1, "W101");
//
// Make and check the archives with scripts/worldmap/wmtool.py; the format and
// every limit are in docs/WORLDMAP.md.
//
// Deluxe (Switch) v1.0.0 only.

#pragma once

#include "game/worldmap.h"

namespace ModBase {
namespace worldmap {

// world 0-8, variant 0-1; null if that map was not loaded.
const ::worldmap::WorldMapData* map(u32 world, u32 variant);

// True once WorldMapData::load has parsed that map (before that, map() may point at an
// object whose tables are not filled in yet).
bool loaded(u32 world, u32 variant);

const ::worldmap::MapPoint* findPoint(const ::worldmap::WorldMapData* map, const char* name);

// A map's style, chosen by a hidden point the map export writes (no road to it):
//   none or Fy00  nsmbu  vanilla behaviour
//   Fy01          wii    for a Wii port's own code (patches/); the framework adds nothing
//   Fy02          newer  pipe points between maps (code/framework/map_pipes.cpp)
// Read when the map loads; Nsmbu for a map not loaded.
enum class Style : u8 { Nsmbu = 0, Wii = 1, Newer = 2 };
Style style(u32 world, u32 variant);

// Neighbours (0-6) of point `index` in the game's runtime point table, or 0.
s32 neighbourCount(s32 world, s32 variant, s32 index);

// Is this point {world, variant, index} a newer pipe (Fw<hh> on a newer map,
// code/framework/map_pipes.cpp)? A walk always ends on one.
bool isPipe(const s32* pos);

// The player's place on the world map, from the story save. False before a
// save exists.
bool currentPosition(u32* world, u32* variant, u32* point);

} // namespace worldmap
} // namespace ModBase

// The game's world-map path lookups (symbols/level/worldmap_paths.sym).
namespace worldmapgame {
// Point handle {world, variant, index} -> runtime point record (104 bytes; F0272).
void* pointRecord(s32* handle);
// CourseSelectConnectPnt::GetLink: the record's neighbour in direction 0-5 (>= 6 reads 0), NULL when none.
void* neighbour(void* record, u32 dir);
// Does a walk end at this point (W yes, K no, F by flags and neighbour count; F0276).
s32 isWalkStop(s32 a1, s32* handle);
}
