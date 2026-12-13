/* Local Raspberry Pi Bridge for C-TeCH Energy Agent
 * 1. Shims window.claude.use("mcp") -> Flask /api/sheet/get & /api/sheet/update
 *    (which drives real ESP32 + TAXNELE KWS-303L + bidirectional Google Sheet sync).
 * 2. Adds a 7-inch touchscreen navigation bar back to the compact HMI + live
 *    12V DC Bus & Door 1 / Door 2 status + 5s Unlock Door 2 button.
 */
(() => {
  "use strict";

  async function apiGet(range) {
    const res = await fetch(`/api/sheet/get?range=${encodeURIComponent(range)}`, {
      cache: "no-store",
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    return { payload: { values: data.values || [] } };
  }

  async function apiUpdate(range, values) {
    const res = await fetch("/api/sheet/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ range, values }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    return { payload: data };
  }

  const mcpBridge = {
    async callTool(_srv, toolName, args) {
      const range = args?.range || "";
      if (toolName === "get_values") {
        return apiGet(range);
      }
      if (toolName === "update_values") {
        return apiUpdate(range, args?.values || []);
      }
      return { payload: {} };
    },
    watchTool(_srv, toolName, args, cb, opts) {
      const ms = Math.max(1500, Number(opts?.refetchInterval || 4000));
      const poll = async () => {
        try {
          const result = await mcpBridge.callTool(_srv, toolName, args);
          cb({ type: "data", result });
        } catch (err) {
          cb({ type: "error", error: err });
        }
      };
      const id = setInterval(poll, ms);
      return () => clearInterval(id);
    },
  };

  window.claude = window.claude || {};
  window.claude.use = async (cap) => {
    if (cap === "mcp") return mcpBridge;
    return null;
  };

  // Inject 7-inch touchscreen quick-bar + Door/12V DC strip once DOM is ready
  window.addEventListener("DOMContentLoaded", () => {
    const style = document.createElement("style");
    style.textContent = `
      #sh-bar {
        position: fixed;
        bottom: 10px;
        left: 10px;
        z-index: 260;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 6px;
        background: rgba(13, 13, 15, 0.94);
        border: 1px solid #F26B1D;
        border-radius: 8px;
        padding: 6px 10px;
        font: 700 11px 'JetBrains Mono', ui-monospace, monospace;
        color: #EDE6DA;
        box-shadow: 0 6px 20px rgba(0,0,0,0.6);
      }
      #sh-bar a, #sh-bar button {
        background: #1a1a1f;
        color: #EDE6DA;
        border: 1px solid #3a3a42;
        border-radius: 6px;
        padding: 6px 10px;
        text-decoration: none;
        font: 700 11px 'JetBrains Mono', ui-monospace, monospace;
        cursor: pointer;
        touch-action: manipulation;
      }
      #sh-bar a.primary { background: #F26B1D; color: #140800; border-color: #F26B1D; }
      #sh-bar button.unlock { border-color: #f59e0b; color: #fbbf24; }
      #sh-bar .chip { padding: 3px 7px; border-radius: 5px; background: #141418; border: 1px solid #2b2b30; }
      #sh-bar .chip.open { border-color: #f59e0b; color: #fbbf24; }
    `;
    document.head.appendChild(style);

    const bar = document.createElement("div");
    bar.id = "sh-bar";
    bar.innerHTML = `
      <a class="primary" href="/">← 7" TOUCH HMI</a>
      <span id="sh-dc" class="chip">DC --V --A</span>
      <span id="sh-d1" class="chip">D1: LOCK</span>
      <span id="sh-d2" class="chip">D2: LOCK</span>
      <button id="sh-unlock" class="unlock" type="button">UNLOCK D2 (5s)</button>
      <button id="sh-kiosk-enter" type="button" title="Skip login on local touchscreen">QUICK ENTER</button>
    `;
    document.body.appendChild(bar);

    const unlockBtn = document.getElementById("sh-unlock");
    unlockBtn.addEventListener("click", async () => {
      unlockBtn.textContent = "UNLOCKING...";
      try {
        await fetch("/api/unlock_door2", { method: "POST" });
      } catch (_e) {}
      setTimeout(() => {
        unlockBtn.textContent = "UNLOCK D2 (5s)";
      }, 5000);
    });

    // Quick-enter button for 7-inch kiosk touchscreen (hides lamp login overlay)
    const enterBtn = document.getElementById("sh-kiosk-enter");
    enterBtn.addEventListener("click", () => {
      const lgn = document.getElementById("lgn");
      if (lgn) lgn.classList.add("gone");
      enterBtn.style.display = "none";
    });

    async function pollHardwareBar() {
      try {
        const res = await fetch("/api/state", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const esp = data.esp32 || {};
        document.getElementById("sh-dc").textContent =
          `DC ${Number(esp.dc_v || 0).toFixed(1)}V ${Number(esp.dc_a || 0).toFixed(2)}A`;
        const d1 = document.getElementById("sh-d1");
        const d2 = document.getElementById("sh-d2");
        const d1Open = Number(esp.door1) === 1;
        const d2Open = Number(esp.door2) === 1;
        d1.textContent = `D1: ${d1Open ? "OPEN" : "LOCK"}`;
        d1.className = `chip${d1Open ? " open" : ""}`;
        d2.textContent = `D2: ${d2Open ? "OPEN" : "LOCK"}`;
        d2.className = `chip${d2Open ? " open" : ""}`;
      } catch (_e) {}
    }

    pollHardwareBar();
    setInterval(pollHardwareBar, 2000);
  });
})();
