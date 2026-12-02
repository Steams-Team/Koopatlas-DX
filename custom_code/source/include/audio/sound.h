#pragma once

#include "nintendo/nn/atk.h"
#include "util/vec2.h"


class SoundSystem
{
public:
    nn::atk::SoundArchive* getSoundArchive();
    
    inline const char* GetItemLabel(u32 id) { return getSoundArchive()->GetItemLabel(id); }
    inline u32 GetItemId(char const* label) { return getSoundArchive()->GetItemId(label); }


    static SoundSystem* instance;


    // Game API: generated from symbols/ (addresses there); types are ABI-exact.
public:
    void* createInstance_helper_helper_8058AC(void*);  // 0x008058ac [hook]
    s32 createInstance_helper_helper_805A04();  // 0x00805a04 [hook]
    s32 createInstance_helper_helper_805A0C();  // 0x00805a0c [hook]
    s32 createInstance_helper_helper_805A14();  // 0x00805a14 [hook]
    s32 createInstance_helper_helper_805A1C();  // 0x00805a1c [hook]
    void* createInstance_helper();  // 0x00805a24 [hook]
    s32 createInstance();  // 0x00806f40 [hook]
    s32 getSoundArchivePlayer();  // 0x00809b54
    bool isBgmPlaying();  // 0x00807c28: the BGM handle (+0x40) still has a sound
    void* createInstance_helper_helper_9107C4();  // 0x009107c4
    s32 createInstance_helper_helper_910804(s32);  // 0x00910804 [hook]
    s32 createInstance_helper_helper_91080C(s32);  // 0x0091080c [hook]
    s32 createInstance_helper_helper_910814(s32);  // 0x00910814 [hook]
    s32 createInstance_helper_helper_91081C(s32);  // 0x0091081c [hook]
};


class SoundActor : public nn::atk::SoundActor
{
public:
    u32 _7C;
	u32 _80;
	u32 _84;
	u32 _88;


    // Game API: generated from symbols/ (addresses there); types are ABI-exact.
public:
    SoundActor() = default;  // keeps the implicit default constructor
    SoundActor(s32, void*);  // 0x00812804 C1/C2
    s32 vf0();  // 0x00812900 [hook]
    void vf1();  // 0x0081293c [hook]
    s32 vf8(s32, s32);  // 0x00812a30 [hook]
};


class BasicSoundActor : public SoundActor
{
public:
    void* playSound(const char* label, Vec2* screenPos, u32 unk);  // the handle, or nullptr


    // Game API: generated from symbols/ (addresses there); types are ABI-exact.
public:
    BasicSoundActor() = default;  // keeps the implicit default constructor
    BasicSoundActor(s32);  // 0x00810a64 C1/C2
    s32 vf0();  // 0x00024494 [hook]
    s32 vf10(s32, void*, s32, void*);  // 0x00812208
    void vf1();  // 0x008127f4 [hook]
};

// Both are dereived classes from BasicSoundActor
extern BasicSoundActor* GlobalBasicSoundActorA;
extern BasicSoundActor* GlobalBasicSoundActorB;


class MovingSoundActor : public SoundActor
{
public:
    class Handle : public sead::IDisposer
    {
    public:
        u32 _10;
        f32 _14;
    };

public:
    MovingSoundActor(u32 unk1, u32 unk2);
    void setPosition(const Vec2& position);

    u32 _8C;
    u32 _90;
    u32 _94;
    u32 _98;
    Handle handles[6];  // 9C
    u32 _12C;
    u32 _130;


    // Game API: generated from symbols/ (addresses there); types are ABI-exact.
public:
    MovingSoundActor(s32, s32);  // 0x0080f088 C1/C2
    u32 setPosition(void*);  // 0x0080f194 [hook]
};


// Background music. See reverse-engineering/FindingsI/AUDIO.md.

struct BgmLabel
{
    const char* label;  // sound label in Sound.bfsar, or nullptr
    u32 id;             // 0 in the binary
};

class SndBgmMgr
{
public:
    // scene 0x11 is course play; courseBgm is the area music id (1-28). Picks the
    // _FAST label when time left is under 100. Skips the restart if the label at
    // +0x14 is unchanged; otherwise fades the old music out over 50 frames.
    s32 prepareBGM(s32 scene, s32 courseBgm);  // 0x0080b558
    // Starts the prepared music (by sound type). Does nothing while BGM still plays.
    s32 startPreparedBGM(s32 delay);           // 0x0080b284
    // Track volumes for the state bits (riding Yoshi, Baby Yoshi chorus).
    void changeBgmTrack();                     // 0x0080bd4c

    static SndBgmMgr* instance;
    static u8 isNoHurryBgm;                    // 1: no _FAST music in this course

    u8 _0[0x10];
    s32 bgmIndex;              // 10  scene or course music id
    const char* label;         // 14  current BGM label
    const char* controlLabel;  // 18
    u32 soundType;             // 1C  1 SEQ, 2 STRM, 3 WSD
    u32 _20;
    s32 beatSamples;           // 24  2880000 / BPM (sound user param 0)
};

// The audio state of a scene: SndSceneMgr::onGameStateBit 0x00816d48 / offGameStateBit 0x00816f60.
class SndSceneMgr
{
public:
    enum StateBit : u16
    {
        Course     = 0x001,
        Star       = 0x004,
        Hurry      = 0x010,
        RideYoshi  = 0x200,   // PlayerMgr::startYoshiBGM
        BabyYoshi  = 0x400,   // ChibiYoshiMgr::startChibiYoshiBGM
    };
    enum BgmState : u8 { BgmNone = 0, BgmCourse = 1, BgmDummy = 2, BgmStar = 4, BgmSwitch = 8 };

    static SndSceneMgr* instance;

    u8 _0[0x14];
    u32 scene;      // 14  0x11 course play
    u16 stateBits;  // 18  StateBit
    u8 _1A;
    u8 bgmState;    // 1B  BgmState of the music now chosen
    u8 _1C[0x10];
    u8 pauseLevel;  // 2C  > 1 while the sound is paused
    u8 _2D[7];
    u8 hurry;       // 34  hurry-up started
};

// 30 entries each. Course tables are indexed by the area music id, 1-based.
extern BgmLabel BgmSceneLabels[30];           // scene music
extern BgmLabel BgmSceneControlLabels[30];    // SEQ_BGM_*_V beat maps for scenes
extern BgmLabel BgmCourseFastLabels[30];      // STRM_BGM_*_FAST
extern BgmLabel BgmCourseLabels[30];          // STRM_BGM_*
extern BgmLabel BgmCourseFastControlLabels[30];
extern BgmLabel BgmCourseControlLabels[30];


// Convenience

void mapPositionToScreen(Vec2& out, const Vec2& position);

inline void PlaySound(const char* label, const Vec2& position)
{
    Vec2 screenPos;
    mapPositionToScreen(screenPos, position);
    GlobalBasicSoundActorA->playSound(label, &screenPos, 0);
}
