"""Run the studio without ComfyUI:  python run_standalone.py [data_folder]"""
import importlib.util
import os
import sys

from aiohttp import web

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("dragon_pkg", os.path.join(here, "nodes.py"),
                                              submodule_search_locations=[here])
pkg = importlib.util.module_from_spec(spec)
sys.modules["dragon_pkg"] = pkg
from dragon_pkg.server import Dirs, register  # noqa: E402

data = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "data"))
routes = web.RouteTableDef()
register(routes, Dirs(os.path.join(data, "input"), os.path.join(data, "output"), os.path.join(data, "temp")))
app = web.Application(client_max_size=2 * 1024 ** 3)
app.add_routes(routes)
print(f"Data folder: {data}\nOpen http://127.0.0.1:8199/dragon_glbbvh/app/index.html")
web.run_app(app, host="127.0.0.1", port=8199, print=None)
