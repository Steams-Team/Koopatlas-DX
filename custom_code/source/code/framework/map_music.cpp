// map_music.cpp -- a world map can choose its music (Koopatlas DX's Music setting).
//
// Deluxe plays one world map song for every world: SndBgmMgr's map music starter
// (0x6080D540, called by CourseSelectSequenceMgr::startBgm_ 0x601E7F30 and two
// event paths) stops the old music, prepares SEQ_BGM_MAP (sound 0x01000B13; the
// masks 0x200 and 0x400 take sounds 0x01000210 / 0x01000211 instead) and turns on
// the tracks in its mask. startBgm_ picks the mask by world: W1 0x2, W2 0x4,
// W3 0x8, W4 0x10, W5 0x20 (0x40 on its second map), W6 0x80, W7 0x100,
// W8 0x200, W9 0x400.
//
// A map that has a point named "Fm<two hex digits>" asks for another world's part:
// Fm01-Fm09 = World 1-9's map music. Koopatlas DX writes that point (hidden, with
// no road to it) when the World Maker's Music is set. Other maps play as before.
//
// A point named "Fn<two decimal digits>" plays a custom song instead: CUSTOM_BGM_<nn>,
// added to Sound.bfsar with nsmbudx-music (code/framework/custom_music.cpp plays the same
// songs in levels). The starter's prepareBGM(scene 8, ...) reads the scene label table
// (BgmSceneLabels[8], SEQ_BGM_MAP); for that one call the entry names the custom song,
// and tracks 0-1 (beat and song) are turned on. A map without the song in the archive
// plays its own music.

#include "modbase/worldmap.h"
#include "modbase/log.h"
#include "nintendo/sead.h"
#include "audio/sound.h"

namespace {

const u32 cWorldMask[9] = { 0x2, 0x4, 0x8, 0x10, 0x20, 0x80, 0x100, 0x200, 0x400 };

s32 hexDigit(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

// The map's music choice (1-9), or 0 for the game's own.
s32 musicChoice(const ::worldmap::WorldMapData* map)
{
    if (!map)
        return 0;
    for (s32 i = 0; i < map->numPoints && i < (s32)::worldmap::cMaxPoints; i++) {
        const char* n = map->points[i].name.data;
        if (!n || n[0] != 'F' || n[1] != 'm')
            continue;
        s32 hi = hexDigit(n[2]), lo = hexDigit(n[3]);
        if (hi < 0 || lo < 0 || n[4] != 0)
            continue;
        s32 v = hi * 16 + lo;
        if (v >= 1 && v <= 9)
            return v;
    }
    return 0;
}

// The map's custom song (CUSTOM_BGM_<nn>, point Fn<nn>), or -1.
s32 customChoice(const ::worldmap::WorldMapData* map)
{
    if (!map)
        return -1;
    for (s32 i = 0; i < map->numPoints && i < (s32)::worldmap::cMaxPoints; i++) {
        const char* n = map->points[i].name.data;
        if (!n || n[0] != 'F' || n[1] != 'n' || n[4] != 0)
            continue;
        if (n[2] >= '0' && n[2] <= '9' && n[3] >= '0' && n[3] <= '9')
            return (n[2] - '0') * 10 + (n[3] - '0');
    }
    return -1;
}

constexpr u32 cMapScene = 8;            // BgmSceneLabels index the starter prepares for masks other than 0x200/0x400
constexpr u32 cInvalidItem = 0xFFFFFFFF;

} // namespace

namespace ModBase { namespace mapMusic {

void start_orig(void* bgm, u32 mask, float volume);

void start(void* bgm, u32 mask, float volume)
{
    u32 world = 0, variant = 0, point = 0;
    if (ModBase::worldmap::currentPosition(&world, &variant, &point)) {
        s32 song = customChoice(ModBase::worldmap::map(world, variant));
        if (song >= 0 && SoundSystem::instance) {
            static char label[16];                 // prepareBGM keeps the pointer (SndBgmMgr +0x14)
            for (s32 k = 0; k < 14; k++)
                label[k] = "CUSTOM_BGM_00"[k];
            label[11] = (char)('0' + song / 10);
            label[12] = (char)('0' + song % 10);
            if (SoundSystem::instance->GetItemId(label) != cInvalidItem) {
                BgmLabel& e = BgmSceneLabels[cMapScene];
                const char* saved = e.label;
                e.label = label;
                start_orig(bgm, 0x3, volume);      // mask 0x3: not 0x200/0x400, so scene 8; tracks 0-1 on
                e.label = saved;
                return;
            }
            ModBase::log("map music W", world + 1, ": no ", (const char*)label, " in Sound.bfsar; the map's own music plays");
        }
        s32 choice = musicChoice(ModBase::worldmap::map(world, variant));
        if (choice) {
            u32 want = cWorldMask[choice - 1];
            if (want != mask)
                ModBase::log("map music W", world + 1, ": World ", (u32)choice, "'s part");
            mask = want;
        }
    }
    start_orig(bgm, mask, volume);
}

} } // namespace ModBase::mapMusic
