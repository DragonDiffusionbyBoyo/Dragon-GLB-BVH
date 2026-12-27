import { app } from "../../scripts/app.js";

const URL_BASE = "dragon_glbbvh/app/index.html";

app.registerExtension({
  name: "DragonDiffusion.GLBBVHStudio",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== "DragonGLBBVHStudio") return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = created?.apply(this, arguments);
      const frame = document.createElement("iframe");
      frame.src = URL_BASE;
      frame.style.cssText = "width:100%;height:100%;border:0;background:#15171b;";
      let popup = null;
      this.addWidget("button", "Open studio in its own tab", null, () => {
        popup = window.open(URL_BASE, "dragon_glb_bvh_" + this.id);
      }, { serialize: false });
      this.addDOMWidget("studio", "dragon_studio", frame, { serialize: false, getMinHeight: () => 560 });
      this.setSize([Math.max(this.size[0], 980), Math.max(this.size[1], 700)]);

      const onMessage = (e) => {
        if (e.origin !== location.origin || e.data?.type !== "dragon_baked") return;
        if (e.source !== frame.contentWindow && e.source !== popup) return;
        const w = this.widgets.find((x) => x.name === "baked_glb");
        if (w) { w.value = e.data.path; this.setDirtyCanvas(true, true); }
      };
      window.addEventListener("message", onMessage);
      const removed = this.onRemoved;
      this.onRemoved = function () {
        window.removeEventListener("message", onMessage);
        return removed?.apply(this, arguments);
      };
      return r;
    };
  },
});
