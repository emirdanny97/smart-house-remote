(() => {
  "use strict";

  const state = {
    downlight: 0,
    lamp: 0,
    bulb: 0,
    fan: 0,
  };

  let unlockCountdownTimer = null;

  const $ = (id) => document.getElementById(id);

  function updateClock() {
    const now = new Date();
    $("clock").textContent = now.toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    });
  }

  function setPill(el, label, online) {
    el.textContent = `${label}: ${online ? "ONLINE" : "OFFLINE"}`;
    el.className = `pill ${online ? "pill-ok" : "pill-off"}`;
  }

  function setControlBtn(key, on) {
    state[key] = on ? 1 : 0;
    const btn = $(`ctrl-${key}`);
    if (!btn) return;
    btn.classList.toggle("is-on", !!on);
    const label = btn.querySelector(".ctrl-state");
    if (label) label.textContent = on ? "ON" : "OFF";
  }

  function setDoorBadge(el, unlocked) {
    el.textContent = unlocked ? "UNLOCKED" : "LOCKED";
    el.className = `door-badge ${unlocked ? "unlocked" : "locked"}`;
  }

  function render(data) {
    const esp = data.esp32 || {};
    const ac = data.ac || {};
    const sheets = data.sheets || {};

    setPill($("pill-esp"), "ESP32", !!esp.online);
    setPill($("pill-ac"), "KWS-303L", !!ac.online);

    const shPill = $("pill-sheets");
    if (shPill) {
      if (sheets.connected) {
        shPill.textContent = "SHEETS: SYNCED";
        shPill.className = "pill pill-ok";
      } else {
        shPill.textContent = "SHEETS: LOCAL";
        shPill.className = "pill pill-local";
      }
      shPill.title = sheets.error || "Google Sheet bidirectional sync";
    }

    // AC Power (TAXNELE KWS-303L)
    $("ac-v").textContent = Number(ac.voltage || 0).toFixed(1);
    $("ac-a").textContent = Number(ac.current || 0).toFixed(2);
    $("ac-w").textContent = Number(ac.power || 0).toFixed(1);
    $("ac-kwh").textContent = Number(ac.energy_kwh || 0).toFixed(3);
    $("ac-hz").textContent = Number(ac.frequency || 0).toFixed(1);
    $("ac-pf").textContent = Number(ac.power_factor || 0).toFixed(2);

    const acRelay = $("ac-relay");
    if (ac.online) {
      const on = Number(ac.relay_state) === 1;
      acRelay.textContent = on ? "RELAY ON" : "RELAY OFF";
      acRelay.className = `tag ${on ? "tag-on" : "tag-off"}`;
    } else {
      acRelay.textContent = "RELAY --";
      acRelay.className = "tag tag-off";
    }

    const acErr = $("ac-err");
    if (ac.error) {
      acErr.textContent = ac.error;
      acErr.classList.remove("hidden");
    } else {
      acErr.classList.add("hidden");
    }

    // DC Bus & Environment (ESP32)
    $("dc-v").textContent = Number(esp.dc_v || 0).toFixed(2);
    $("dc-a").textContent = Number(esp.dc_a || 0).toFixed(2);
    $("dc-w").textContent = Number(esp.dc_w || 0).toFixed(1);
    $("env-temp").textContent = Number(esp.temp || 0).toFixed(1);
    $("env-hum").textContent = Number(esp.hum || 0).toFixed(0);
    $("env-ldr").textContent = String(esp.ldr ?? 0);

    const irTag = $("ir-tag");
    const irActive = Number(esp.ir) === 1;
    irTag.textContent = irActive ? "IR: DETECTED" : "IR: CLEAR";
    irTag.className = `tag ${irActive ? "tag-alert" : "tag-off"}`;

    const espErr = $("esp-err");
    if (esp.error) {
      espErr.textContent = esp.error;
      espErr.classList.remove("hidden");
    } else {
      espErr.classList.add("hidden");
    }

    // Outputs & Doors
    setControlBtn("downlight", Number(esp.downlight) === 1);
    setControlBtn("lamp", Number(esp.lamp) === 1);
    setControlBtn("bulb", Number(esp.bulb) === 1);
    setControlBtn("fan", Number(esp.fan) === 1);

    setDoorBadge($("door1-badge"), Number(esp.door1) === 1);
    setDoorBadge($("door2-badge"), Number(esp.door2) === 1);
  }

  async function fetchState() {
    try {
      const res = await fetch("/api/state", { cache: "no-store" });
      if (!res.ok) return;
      render(await res.json());
    } catch (_err) {
      setPill($("pill-esp"), "ESP32", false);
      setPill($("pill-ac"), "KWS-303L", false);
    }
  }

  async function sendControl(nextState) {
    try {
      const res = await fetch("/api/control", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(nextState),
      });
      const data = await res.json();
      if (data.esp32) {
        setControlBtn("downlight", Number(data.esp32.downlight) === 1);
        setControlBtn("lamp", Number(data.esp32.lamp) === 1);
        setControlBtn("bulb", Number(data.esp32.bulb) === 1);
        setControlBtn("fan", Number(data.esp32.fan) === 1);
      }
    } catch (_err) {}
  }

  async function unlockDoor2() {
    const btn = $("btn-unlock-d2");
    try {
      await fetch("/api/unlock_door2", { method: "POST" });
    } catch (_err) {}

    if (unlockCountdownTimer) clearInterval(unlockCountdownTimer);
    let left = 5;
    btn.classList.add("active");
    btn.textContent = `DOOR 2 UNLOCKED (${left}s)`;
    setDoorBadge($("door2-badge"), true);

    unlockCountdownTimer = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        clearInterval(unlockCountdownTimer);
        unlockCountdownTimer = null;
        btn.classList.remove("active");
        btn.textContent = "UNLOCK DOOR 2 (5s)";
      } else {
        btn.textContent = `DOOR 2 UNLOCKED (${left}s)`;
      }
    }, 1000);
  }

  document.querySelectorAll(".ctrl-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.key;
      const next = { ...state, [key]: state[key] ? 0 : 1 };
      setControlBtn(key, next[key]);
      sendControl(next);
    });
  });

  $("btn-all-off").addEventListener("click", () => {
    const next = { downlight: 0, lamp: 0, bulb: 0, fan: 0 };
    Object.keys(next).forEach((k) => setControlBtn(k, 0));
    sendControl(next);
  });

  $("btn-unlock-d2").addEventListener("click", unlockDoor2);

  updateClock();
  setInterval(updateClock, 1000);
  fetchState();
  setInterval(fetchState, 1000);
})();
