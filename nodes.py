import os


class DragonGLBBVHStudio:
    """Holds the studio viewer; outputs the path of the last baked GLB."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"baked_glb": ("STRING", {"default": ""})}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("glb_path",)
    FUNCTION = "run"
    CATEGORY = "Dragon Diffusion/3D"

    def run(self, baked_glb):
        if not os.path.isfile(baked_glb):
            raise ValueError("Nothing baked yet: use the studio, press Bake, then queue.")
        return (baked_glb,)

    @classmethod
    def IS_CHANGED(cls, baked_glb):
        return os.path.getmtime(baked_glb) if os.path.isfile(baked_glb) else ""


NODE_CLASS_MAPPINGS = {"DragonGLBBVHStudio": DragonGLBBVHStudio}
NODE_DISPLAY_NAME_MAPPINGS = {"DragonGLBBVHStudio": "Dragon GLB + BVH Studio"}
