# Game shaders (View > Shading)

**View > Shading > Game shaders** draws the 3D view with the world's own shader programs instead of the simple
one-light renderer. Every material's Maxwell (NVN) vertex and pixel program is taken from the shader archive inside the
world archive (`Wii_UBER.Nin_NX_NVN.bfsha` next to `output.bfres`), translated to GLSL 4.50 and bound the way NVN binds
it, so the light maps, bake maps, normal and specular maps, route edges and water look the way the game draws them.

- **Which program:** the shading model the material names (`nw4f_cs_shader`, `nw4f_cs_route_shader`,
  `nw4f_cs_water_shader`, ...) and, inside it, the program whose option key matches the material's shader options. The
  `gsys_renderstate` and alpha-test options come from the material's render state, as the engine sets them (leaves are
  "mask" with the alpha test on even where their stored options say otherwise).
- **Binding:** NVN uniform slot *s* is Maxwell constant buffer *s* + 3 (ShaderOption, Material, MdlEnvView, MdlMtx,
  Shp); samplers are found through the program's reflection (`cTexMap0`, `cBakeMap0`, `cLightMap0`, ...) and the
  shading model's symbol table. Shapes on a bone get the bone's world matrix in MdlMtx, so skeletal animations move them;
  texture-matrix animations feed the material block.
- **Light maps** (`lmDifCSW1a`, `lmSpcCSW1a`, ...): the copies in the BFRES are grey placeholders; the game makes the
  real ones at run time, so they are baked from `Env/env_pack.szs` (`CS_All.bagllmap` and the `CS_W*.baglenv` lights)
  for the camera's current angle. This needs the romfs folder chosen in the ROMFS dialog; without it the placeholders
  are used and the world looks darker.
- **Things the game renders at run time that the editor does not:** the route mask (the reveal ramp that a route's
  animation slides along it) reads as fully open, so every route shows; the shadow map reads as fully lit; the water's
  reflection target reflects the water's own colour.
- **Translator** (View > Shading > Translator): *Built-in* (the default, pure Python, below) or *Ryujinx.ShaderTools*,
  the emulator's own command-line translator. Koopatlas DX does not include or download it: point *Set
  Ryujinx.ShaderTools path…* at the `Ryujinx.ShaderTools.exe` from your own Ryujinx / Ryubing build (or set
  `KDX_SHADERTOOLS`). Both give the same picture (W1 and W3 differ by at most 1/255 per pixel). Translations are cached
  in `%LOCALAPPDATA%\KoopatlasDX\cache\shaders`.
- **Needs OpenGL 4.5.** The 3D view asks for a 4.5 context when the driver offers one. Without it, without a shader
  archive, or for a material whose program does not compile, the simple renderer is used (View > Shading > Shader status
  says why). Every material of W1 (68) and W3 (86) is drawn with its own program.

The translator is Yaz0loom-DX's (`kdx/shader/`: `decoder.py`, `translator.py`, `maxwell_tables.py`, `bfsha.py`,
`aamp.py`, plus the light-map baker in `lightmaps.py`), built on Ryujinx / Ryubing (MIT, see
`kdx/shader/LICENSE-Ryujinx.txt`): `maxwell_tables.py` is generated from Ryujinx's `InstTable.cs` / `InstDecoders.cs`,
and the instruction semantics follow Ryujinx's emitters. The output uses the same GLSL interface as
Ryujinx.ShaderTools, which is why both translators bind the same way.
