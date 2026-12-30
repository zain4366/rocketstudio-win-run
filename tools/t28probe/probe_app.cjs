// which browser switches give the installed app's WebView2 a WebGPU adapter on a machine without a graphics card
const { spawn, execSync } = require("child_process"); const { chromium } = require(process.env.PLAYWRIGHT_CORE);
const exe = process.argv[2]; const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sets = { none: "", unsafe: "--enable-unsafe-webgpu", unsafe_block: "--enable-unsafe-webgpu --ignore-gpu-blocklist", swift: "--enable-unsafe-webgpu --use-webgpu-adapter=swiftshader --enable-unsafe-swiftshader --ignore-gpu-blocklist",
  swift_vk: "--enable-unsafe-webgpu --use-webgpu-adapter=swiftshader --enable-unsafe-swiftshader --ignore-gpu-blocklist --enable-features=Vulkan --use-angle=swiftshader",
  warp: "--enable-unsafe-webgpu --ignore-gpu-blocklist --use-angle=d3d11-warp", d3d12: "--enable-unsafe-webgpu --use-webgpu-adapter=d3d12 --ignore-gpu-blocklist", d3d11: "--enable-unsafe-webgpu --use-webgpu-adapter=d3d11 --ignore-gpu-blocklist --use-angle=d3d11-warp",
  allow: "--enable-unsafe-webgpu --ignore-gpu-blocklist --enable-dawn-features=allow_unsafe_apis --use-webgpu-power-preference=default-low-power" };
(async () => {
  for (const how of ["EXTRA", "WEBVIEW2"]) for (const [k, v] of Object.entries(sets)) {
    if (how === "WEBVIEW2" && !["swift", "unsafe_block"].includes(k)) continue;
    const port = 9400 + Math.floor(Math.random() * 500), env = { ...process.env, ROCKETSTUDIO_EXTRA_BROWSER_ARGS: `--remote-debugging-port=${port}${how === "EXTRA" ? " " + v : ""}` };
    if (how === "WEBVIEW2") env.WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = v; else delete env.WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS;
    const p = spawn(exe, [], { env, stdio: "ignore" }); let out = "no page";
    try {
      let b = null; for (let i = 0; i < 40 && !b; i++) { try { b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`, { timeout: 4000 }); } catch (_) { await sleep(1000); } }
      let page = null; for (let i = 0; i < 60 && !page; i++) { for (const c of b.contexts()) for (const q of c.pages()) if (/^http:\/\/127/.test(q.url())) page = q; await sleep(500); }
      await sleep(2500);
      out = JSON.stringify(await page.evaluate(async () => { const r = { ua: navigator.userAgent.split(" ").slice(-2).join(" "), gpu: !!navigator.gpu };
        for (const [n, o] of [["default", {}], ["fallback", { forceFallbackAdapter: true }], ["compat", { featureLevel: "compatibility" }]]) { try { const a = await navigator.gpu.requestAdapter(o); r[n] = a ? { vendor: a.info.vendor, arch: a.info.architecture, dev: a.info.device, desc: a.info.description, fb: a.info.isFallbackAdapter, buf: a.limits.maxStorageBufferBindingSize } : null; if (a) { try { const d = await a.requestDevice(); r[n].device = !!d; } catch (e) { r[n].device = String(e); } } } catch (e) { r[n] = String(e); } }
        const g = document.createElement("canvas").getContext("webgl2"), x = g && g.getExtension("WEBGL_debug_renderer_info"); r.webgl = g ? g.getParameter(x ? x.UNMASKED_RENDERER_WEBGL : g.RENDERER) : null; return r; }));
      if (k === "none" || k === "swift") { try { const c = await b.newBrowserCDPSession(); const i = await c.send("SystemInfo.getInfo"); out += " | " + JSON.stringify({ devices: i.gpu.devices, feature: i.gpu.featureStatus, cmd: i.commandLine }).slice(0, 2500); } catch (e) { out += " | " + e.message.slice(0, 200); } }
      await b.close();
    } catch (e) { out = "ERR " + e.message.slice(0, 300); }
    console.log(`${how} ${k}: ${out}`);
    try { execSync(`taskkill /T /F /PID ${p.pid}`, { stdio: "ignore" }); } catch (_) { /* gone */ }
    await sleep(3000);
  }
  process.exit(0);
})();
