/* GitHub Pages / Static Web Bridge for C-TeCH Energy Agent
 * Shims window.claude.use("mcp") directly to your Google Apps Script Web App URL
 * so the full C-TeCH Energy Agent runs LIVE from GitHub Pages anywhere in the world.
 */
(() => {
  "use strict";

  const APPS_SCRIPT_URL =
    "https://script.google.com/macros/s/AKfycbwa-eE1te9-_Hh2PGNcLlbVp1xWYr1ANWaTL8yTN2ST05CGhzIDh0O1kSdZeWm0iBy1/exec";

  let lastRelays = [];

  async function gsGet(range) {
    const res = await fetch(`${APPS_SCRIPT_URL}?range=${encodeURIComponent(range)}`, {
      cache: "no-store",
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || "GET failed");
    const vals = data.values || [];
    if (range.startsWith("Relay!")) lastRelays = vals;
    return { payload: { values: vals } };
  }

  async function gsUpdate(range, values) {
    const m = /^Relay!D(\d+):F(\d+)$/i.exec(range);
    const cleaned = (values || []).map((row, rOffset) => {
      const sheetIdx = m ? (Number(m[1]) - 2 + rOffset) : -1;
      const existing = sheetIdx >= 0 ? (lastRelays[sheetIdx] || []) : [];
      return row.map((cell, cIdx) => {
        if (cell !== null && cell !== undefined) return cell;
        return m ? (existing[3 + cIdx] ?? "") : "";
      });
    });
    const res = await fetch(APPS_SCRIPT_URL, {
      method: "POST",
      headers: { "Content-Type": "text/plain;charset=utf-8" },
      body: JSON.stringify({ action: "update", range, values: cleaned }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || "POST failed");
    return { payload: data };
  }

  const mcpBridge = {
    async callTool(_srv, toolName, args) {
      const range = args?.range || "";
      if (toolName === "get_values") return gsGet(range);
      if (toolName === "update_values") return gsUpdate(range, args?.values || []);
      return { payload: {} };
    },
    watchTool(_srv, toolName, args, cb, opts) {
      const ms = Math.max(3000, Number(opts?.refetchInterval || 5000));
      const id = setInterval(async () => {
        try {
          const result = await mcpBridge.callTool(_srv, toolName, args);
          cb({ type: "data", result });
        } catch (err) {
          cb({ type: "error", error: err });
        }
      }, ms);
      return () => clearInterval(id);
    },
  };

  window.claude = window.claude || {};
  window.claude.use = async (cap) => (cap === "mcp" ? mcpBridge : null);

  window.addEventListener("DOMContentLoaded", () => {
    const bar = document.createElement("div");
    bar.style.cssText =
      "position:fixed;bottom:10px;left:10px;z-index:260;display:flex;gap:6px;background:rgba(13,13,15,.94);border:1px solid #F26B1D;border-radius:8px;padding:6px 10px;font:700 11px ui-monospace,monospace;";
    bar.innerHTML = `
      <a href="../" style="background:#F26B1D;color:#140800;padding:6px 10px;border-radius:6px;text-decoration:none;">← MINI REMOTE</a>
      <button id="gh-enter" type="button" style="background:#1a1a1f;color:#EDE6DA;border:1px solid #3a3a42;padding:6px 10px;border-radius:6px;cursor:pointer;">QUICK ENTER</button>
    `;
    document.body.appendChild(bar);
    document.getElementById("gh-enter").addEventListener("click", () => {
      const lgn = document.getElementById("lgn");
      if (lgn) lgn.classList.add("gone");
    });
  });
})();
