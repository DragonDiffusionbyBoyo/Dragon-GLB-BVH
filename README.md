# Dragon-GLB-BVH
[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/E1E01W3X6E)

Load a rigged (Mixamo) GLB, try BVH clips on it, and bake the keepers into a copy of the file.

https://youtu.be/JX8UsjBDY3c

## Install
Unzip so that you have `ComfyUI/custom_nodes/Dragon-GLB-BVH/`, then restart ComfyUI.
It needs only numpy and Pillow, which ComfyUI already has.
Add the node **Dragon Diffusion > 3D > Dragon GLB + BVH Studio**.

Without ComfyUI: `python run_standalone.py` (needs aiohttp as well).

## Files
| What | Where |
|---|---|
| Characters | `ComfyUI/input/dragon_glb/` |
| BVH clips (subfolders are fine) | `ComfyUI/input/dragon_bvh/` |
| Baked output | `ComfyUI/output/dragon_glb/` |

## Use
1. Pick a character, then a BVH.
2. Set In and Out. For walks and runs, press **Find best loop**.
3. Name it (`walk`, `idle`, `run`), tick **Looped** if it cycles, **Add to bake list**.
4. **Bake into GLB copy**. Mesh and textures are copied byte for byte; only animation is added.
   The node's `baked_glb` box fills in with the new path.

## Godot
A looped clip `walk` is written as `walk-loop`. Godot 4 sets it to loop and drops the suffix,
so your code calls `play("walk")`.

"In place" suits code that moves the character itself. "Keep travel" puts the movement in the hips bone.

## Limits
- Draco or meshopt compressed GLBs are not supported.
- Rotation retargeting only, no foot IK, so expect a little foot sliding on some clips.
- If a BVH uses odd bone names, set them in **Bone map**; it is remembered for that skeleton.
- The preview mesh is deliberately rough on heavy models. The bake is unaffected.

three.js (MIT) is bundled in `viewer/vendor`.
