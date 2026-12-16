/* GitHub Pages / Static Web Bridge for C-TeCH Energy Agent
 * 1. Shims window.claude.use("mcp")       -> Google Apps Script Web App (live hardware sync)
 * 2. Shims window.claude.use("dictation") -> Web Speech API (Chrome/Edge voice mic, EN + BM)
 * 3. Shims window.claude.use("sample")    -> Dr Ridz bilingual voice/chat command & telemetry engine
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
      const sheetIdx = m ? Number(m[1]) - 2 + rOffset : -1;
      const existing = sheetIdx >= 0 ? lastRelays[sheetIdx] || [] : [];
      return row.map((cell, cIdx) => {
        if (cell !== null && cell !== undefined) return cell;
        return m ? existing[3 + cIdx] ?? "" : "";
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

  // 1) MCP Google Sheets Bridge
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

  // 2) Web Speech API Dictation Shim (enables Dr Ridz microphone button in Chrome/Edge)
  function createDictationBridge() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return null;

    let rec = null;
    let isActive = false;
    let partialCb = () => {};
    let finalCb = () => {};
    let stateCb = () => {};

    return {
      onPartial(cb) { partialCb = cb; },
      onFinal(cb) { finalCb = cb; },
      onState(cb) { stateCb = cb; },
      active() { return isActive; },
      async start(opt) {
        if (isActive && rec) {
          try { rec.stop(); } catch (_e) {}
        }
        rec = new SR();
        rec.lang = opt?.language === "ms" ? "ms-MY" : "en-MY";
        rec.interimResults = true;
        rec.continuous = false;
        rec.maxAlternatives = 1;

        rec.onstart = () => {
          isActive = true;
          stateCb({ state: "listening", reason: "started" });
        };
        rec.onresult = (ev) => {
          let interim = "";
          let fin = "";
          for (let i = ev.resultIndex; i < ev.results.length; i++) {
            const txt = ev.results[i][0]?.transcript || "";
            if (ev.results[i].isFinal) fin += txt;
            else interim += txt;
          }
          if (interim) partialCb({ text: interim });
          if (fin) finalCb({ text: fin });
        };
        rec.onerror = (ev) => {
          isActive = false;
          const reason = ev.error === "not-allowed" ? "not_granted" : "unavailable";
          stateCb({ state: "idle", reason });
        };
        rec.onend = () => {
          const wasActive = isActive;
          isActive = false;
          if (wasActive) stateCb({ state: "idle", reason: "stopped" });
        };
        rec.start();
      },
      async stop() {
        if (rec && isActive) {
          try { rec.stop(); } catch (_e) {}
        }
        isActive = false;
      },
    };
  }

  // 3) Dr Ridz Bilingual Voice & Chat Command Engine (calls native C-TeCH TOOLS)
  async function drRidzLocalAI(msgs, opts) {
    const tools = opts?.tools || [];
    const onText = opts?.onText || (() => {});
    const tool = (name) => tools.find((t) => t.name === name);

    const lastUser = [...(msgs || [])].reverse().find((m) => m.role === "user");
    const rawQ = String(lastUser?.content || "").trim();
    const q = rawQ.toLowerCase();
    const bm =
      (document.documentElement.lang || "").startsWith("ms") ||
      /\b(hidup|matikan|tutup|buka|lampu|kipas|pintu|suhu|kuasa|voltan|berapa|semua|sekarang|laporan|jimat)\b/i.test(q);
    const L = (en, ms) => (bm ? ms : en);

    const reply = (text) => {
      onText({ text });
      return { text };
    };

    const isOff = /\b(off|turn off|switch off|shut|close|stop|matikan|padam|tutup|berhenti)\b/i.test(q);
    const isOn = /\b(on|turn on|switch on|start|open|unlock|hidupkan|hidup|buka|nyalakan|pasang)\b/i.test(q);

    // A) Door 2 Unlock (5s) -> R9
    if (/\b(door\s*(2|two|to)|pintu\s*(2|dua)|mag\s*lock\s*2|unlock\s*door|buka\s*pintu)\b/i.test(q)) {
      const t = tool("tukar_relay");
      if (t) {
        const res = await t.execute({
          perubahan: [{ relay: "R9", status: 1 }],
          sebab: "Dr Ridz voice unlock Door 2 (5s)",
        });
        return reply(
          L(
            `Unlocking **Door 2 (R9 · Mag Lock 2)** for 5 seconds. (${res?.keputusan || "done"})`,
            `Membuka kunci **Pintu 2 (R9 · Mag Lock 2)** selama 5 saat. (${res?.keputusan || "dilaksana"})`
          )
        );
      }
    }

    // B) All Off / Last Out (only when not targeting just lights or just fans)
    if (/\b(all off|everything off|turn off everything|turn off all|last out|matikan semua|tutup semua|keluar)\b/i.test(q) && !/\b(lights?|lampu|fans?|kipas)\b/i.test(q)) {
      const t = tool("tukar_relay");
      if (t) {
        await t.execute({
          perubahan: [
            { relay: "R1", status: 0 },
            { relay: "R2", status: 0 },
            { relay: "R3", status: 0 },
            { relay: "R6", status: 0 },
          ],
          sebab: "Dr Ridz voice all off",
        });
        return reply(
          L(
            "Switched **OFF** all active loads: **Downlight (R1)**, **LED Long Lamp (R2)**, **Electric Bulb (R3)**, and **12V DC Fan (R6)**.",
            "Semua beban telah dimatikan: **Downlight (R1)**, **Lampu Panjang LED (R2)**, **Mentol (R3)**, dan **Kipas DC 12V (R6)**."
          )
        );
      }
    }

    // C) Specific load switching (ON / OFF)
    if (isOn || isOff) {
      const targetState = isOff && !isOn ? 0 : 1;
      const changes = [];
      const labels = [];
      const add = (id, label) => {
        if (!changes.some((c) => c.relay === id)) {
          changes.push({ relay: id, status: targetState });
          labels.push(label);
        }
      };

      // Explicit relay IDs R1..R10
      const idMatches = q.match(/\br(10|[1-9])\b/gi) || [];
      idMatches.forEach((m) => add(m.toUpperCase(), m.toUpperCase()));

      if (/\b(down\s*-?\s*light|light\s*(1|one)|lampu\s*(1|satu))\b/i.test(q)) add("R1", "Downlight (R1)");
      if (/\b(long\s*(lamp|light)|led\s*(lamp|light|long)|lampu\s*panjang|light\s*(2|two)|lampu\s*(2|dua))\b/i.test(q)) add("R2", "LED Long Lamp (R2)");
      if (/\b((electric\s*|light\s*)?bulb|mentol|light\s*(3|three)|lampu\s*(3|tiga))\b/i.test(q)) add("R3", "Electric Bulb (R3)");
      if (/\b(all\s*lights?|semua\s*lampu|lights?|lampu)\b/i.test(q) && changes.length === 0) {
        add("R1", "Downlight (R1)");
        add("R2", "LED Long Lamp (R2)");
        add("R3", "Electric Bulb (R3)");
      }
      if (/\b(fans?|kipas)\b/i.test(q)) add("R6", "12V DC Fan (R6)");

      if (changes.length > 0) {
        const t = tool("tukar_relay");
        if (t) {
          const res = await t.execute({
            perubahan: changes,
            sebab: `Dr Ridz voice: ${rawQ.slice(0, 50)}`,
          });
          const word = targetState ? L("ON", "HIDUP") : L("OFF", "MATI");
          return reply(
            L(
              `Switched **${word}**: ${labels.map((x) => `**${x}**`).join(", ")}. (${res?.keputusan || "synced to Google Sheets"})`,
              `Berjaya **${word}**: ${labels.map((x) => `**${x}**`).join(", ")}. (${res?.keputusan || "disegerak ke Google Sheets"})`
            )
          );
        }
      }
    }

    // D) Live readings, energy, sensors, status, or report
    const readTool = tool("bacaan_terkini");
    const relayTool = tool("senarai_relay");
    const liveData = readTool ? await readTool.execute({}) : {};
    const relayData = relayTool ? await relayTool.execute({}) : {};

    const v = liveData?.voltan_V ?? liveData?.v ?? "--";
    const a = liveData?.arus_A ?? liveData?.a ?? "--";
    const p = liveData?.kuasa_W ?? liveData?.p ?? "--";
    const e = liveData?.tenaga_kWh ?? liveData?.e ?? "--";
    const f = liveData?.frekuensi_Hz ?? liveData?.f ?? "--";
    const pf = liveData?.faktor_kuasa ?? liveData?.pf ?? "--";
    const tc = liveData?.suhu_C ?? liveData?.tc ?? "--";
    const h = liveData?.kelembapan_pct ?? liveData?.h ?? "--";
    const l = liveData?.cahaya_pct ?? liveData?.l ?? "--";

    const list = Array.isArray(relayData) ? relayData : relayData?.relay || [];
    const activeRelays = list
      .filter((r) => Number(r.status) === 1)
      .map((r) => {
        const rid = r.id || r.relay || "";
        const rname = r.nama || r.name || "";
        return rid ? `${rid} (${rname})` : rname;
      });

    if (/\b(temp|humid|light|ldr|ir|sensor|room|suhu|kelembapan|cahaya|bilik|orang)\b/i.test(q)) {
      return reply(
        L(
          `Current room sensors:\n- **Temperature:** ${tc} °C\n- **Humidity:** ${h} %\n- **Light (LDR):** ${l} %\n- **Active loads:** ${activeRelays.length ? activeRelays.join(", ") : "None"}`,
          `Bacaan sensor bilik semasa:\n- **Suhu:** ${tc} °C\n- **Kelembapan:** ${h} %\n- **Cahaya (LDR):** ${l} %\n- **Beban aktif:** ${activeRelays.length ? activeRelays.join(", ") : "Tiada"}`
        )
      );
    }

    if (/\b(power|volt|current|energy|cost|usage|kwh|report|status|kuasa|voltan|arus|tenaga|kos|laporan|berapa|now|sekarang)\b/i.test(q)) {
      const rm = typeof e === "number" ? (e * 0.5068).toFixed(2) : "--";
      return reply(
        L(
          `Live Smart House status:\n- **AC Power:** ${p} W (${v} V, ${a} A, PF ${pf}, ${f} Hz)\n- **Energy:** ${e} kWh (est. **RM ${rm}** @ RM 0.5068/kWh)\n- **Room:** ${tc} °C, ${h}% RH, Light ${l}%\n- **Loads ON:** ${activeRelays.length ? activeRelays.join(", ") : "All OFF"}`,
          `Status langsung Smart House:\n- **Kuasa AC:** ${p} W (${v} V, ${a} A, PF ${pf}, ${f} Hz)\n- **Tenaga:** ${e} kWh (anggaran **RM ${rm}**)\n- **Bilik:** ${tc} °C, ${h}% RH, Cahaya ${l}%\n- **Beban ON:** ${activeRelays.length ? activeRelays.join(", ") : "Semua OFF"}`
        )
      );
    }

    return reply(
      L(
        `I'm **Dr Ridz** (Voice & Remote Mode). Try saying or typing:\n- **"Turn on downlight"** / **"Turn off all lights"**\n- **"Turn on fan"** / **"Turn off fan"**\n- **"Unlock door 2"**\n- **"What is the power and temperature now?"**`,
        `Saya **Dr Ridz** (Mod Suara & Kawalan Jauh). Cuba sebut atau taip:\n- **"Hidupkan lampu 1"** / **"Matikan semua lampu"**\n- **"Hidupkan kipas"** / **"Matikan kipas"**\n- **"Buka pintu 2"**\n- **"Berapa kuasa dan suhu sekarang?"**`
      )
    );
  }

  const dictBridge = createDictationBridge();

  window.claude = window.claude || {};
  window.claude.use = async (cap) => {
    if (cap === "mcp") return mcpBridge;
    if (cap === "dictation") return dictBridge;
    if (cap === "sample") return drRidzLocalAI;
    return null;
  };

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
