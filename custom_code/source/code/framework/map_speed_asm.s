.arm

@ CourseSelectPlayer::initMove_ 0x601D59FC: "vstr s16, [r4, #0xc8]" stores the segment's
@ move speed (r4 = player). It becomes "bl mapSpeedStoreR4", which stores
@ ModBase::mapSpeed::scale(player, s16) instead. r0-r3, r12 and s16 are kept
@ (the next instruction sets r0 itself; d8 is callee-saved in the C++ call).

.global mapSpeedStoreR4
mapSpeedStoreR4:
 stmfd sp!, {r0-r3, r10, r11, r12, lr}
 mov r0, r4
 vmov.f32 s0, s16
 bl _ZN7ModBase8mapSpeed5scaleEPKhf
 vstr s0, [r4, #0xc8]
 ldmfd sp!, {r0-r3, r10, r11, r12, pc}
