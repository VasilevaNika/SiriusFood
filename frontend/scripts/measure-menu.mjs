/* Measure time until the first menu card can paint via Chrome DevTools Protocol. */
import { spawn } from "node:child_process";
import { mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";

const origin = process.env.BENCH_ORIGIN ?? "http://localhost:3000";
const chrome = process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const profile = await mkdtemp(join(tmpdir(), "sirius-menu-bench-"));
const processChrome = spawn(chrome, [
  "--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  "--no-first-run", "--disable-background-networking", "about:blank",
], { stdio: "ignore" });
const results = { "/menu": [], "/menu-csr": [] };

try {
  let port;
  for (let i = 0; i < 100 && !port; i++) {
    try { port = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]; }
    catch { await wait(100); }
  }
  if (!port) throw new Error("Chrome did not expose a DevTools port");
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(targets.find((target) => target.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  let next = 0;
  const pending = new Map();
  socket.addEventListener("message", ({ data }) => {
    const reply = JSON.parse(data);
    const handler = pending.get(reply.id);
    if (!handler) return;
    pending.delete(reply.id);
    if (reply.error) handler.reject(new Error(reply.error.message));
    else handler.resolve(reply.result);
  });
  function call(method, params = {}) {
    const id = ++next;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }

  try {
    await call("Page.enable");
    await call("Network.enable");
    await call("Network.setCacheDisabled", { cacheDisabled: true });
    await call("Page.addScriptToEvaluateOnNewDocument", {
      source: `(() => {
        const observer = new MutationObserver(() => {
          const card = document.querySelector("[data-menu-grid] article");
          if (!card || card.offsetWidth === 0) return;
          observer.disconnect();
          requestAnimationFrame(() => requestAnimationFrame(() => {
            window.menuFirstCardMs = performance.now();
          }));
        });
        observer.observe(document, { childList: true, subtree: true, attributes: true });
      })()`,
    });
    // Warm both routes once, then alternate to reduce order bias.
    for (let run = 0; run < 4; run++) {
      for (const route of Object.keys(results)) {
        await call("Page.navigate", { url: "about:blank" });
        await call("Page.navigate", { url: origin + route });
        let ms;
        for (let i = 0; i < 200 && typeof ms !== "number"; i++) {
          await wait(50);
          try {
            const { result } = await call("Runtime.evaluate", {
              expression: `location.pathname === ${JSON.stringify(route)} && window.menuFirstCardMs`,
              returnByValue: true,
            });
            ms = result.value;
          } catch { /* navigation can discard the previous execution context */ }
        }
        if (typeof ms !== "number") throw new Error(`No visible menu card on ${route}`);
        if (run > 0) results[route].push(Number(ms.toFixed(1)));
      }
    }
    console.log(JSON.stringify(results, null, 2));
  } finally {
    socket.close();
  }
} finally {
  processChrome.kill();
}
