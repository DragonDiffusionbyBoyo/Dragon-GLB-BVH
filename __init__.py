"""Dragon-GLB-BVH: audition BVH clips on a rigged GLB and bake them in."""
import folder_paths
from server import PromptServer

from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
from .server import Dirs, register

register(PromptServer.instance.routes, Dirs(folder_paths.get_input_directory(),
                                            folder_paths.get_output_directory(),
                                            folder_paths.get_temp_directory()))

WEB_DIRECTORY = "./web"
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
