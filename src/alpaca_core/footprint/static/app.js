(() => {
  const canvas = document.getElementById("chart");
  const ctx = canvas.getContext("2d");
  const state = {
    symbol: "SPY",
    mode: "demo",
    date: "2026-12-18",
    bar: "5m",
    range: 0.5,
    bin: "auto",
    view: "cluster",
    bands: true,
    replay: 1,
    playing: false,
    chart: null,
    error: null,
  };

  const $ = (id) => document.getElementById(id);
  $("date").value = state.date;

  function setActive(group, attr, value) {
    document.querySelectorAll(`#${group} button`).forEach((b) => {
      b.classList.toggle("active", b.dataset[attr] === value);
    });
  }

  document.getElementById("symbols").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-symbol]");
    if (!btn) return;
    state.symbol = btn.dataset.symbol;
    $("custom-symbol").value = "";
    setActive("symbols", "symbol", state.symbol);
    reload();
  });
  $("custom-symbol").addEventListener("change", () => {
    const v = $("custom-symbol").value.trim().toUpperCase();
    if (!v) return;
    state.symbol = v;
    setActive("symbols", "symbol", "");
    reload();
  });
  document.getElementById("modes").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-mode]");
    if (!btn) return;
    state.mode = btn.dataset.mode;
    setActive("modes", "mode", state.mode);
    if (state.mode === "live") startLive();
    else reload();
  });
  document.getElementById("bars").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-bar]");
    if (!btn) return;
    state.bar = btn.dataset.bar;
    setActive("bars", "bar", state.bar);
    reload();
  });
  document.getElementById("views").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-view]");
    if (!btn) return;
    state.view = btn.dataset.view;
    setActive("views", "view", state.view);
    draw();
  });
  $("date").addEventListener("change", () => { state.date = $("date").value; reload(); });
  $("range-size").addEventListener("change", () => { state.range = Number($("range-size").value) || 0.5; reload(); });
  $("bin").addEventListener("change", () => { state.bin = $("bin").value; reload(); });
  $("bands").addEventListener("change", () => { state.bands = $("bands").checked; draw(); });
  $("scrub").addEventListener("input", () => {
    state.replay = Number($("scrub").value) / 1000;
    state.playing = false;
    $("play").textContent = "Play";
    reload();
  });
  $("play").addEventListener("click", () => {
    state.playing = !state.playing;
    $("play").textContent = state.playing ? "Pause" : "Play";
    if (state.playing && state.replay >= 0.999) {
      state.replay = 0;
      $("scrub").value = 0;
    }
  });

  function untilParam(chart) {
    if (!chart || !chart.session_start || !chart.session_end || state.replay >= 0.999) return "";
    const a = Date.parse(chart.session_start);
    const b = Date.parse(chart.session_end);
    const t = new Date(a + (b - a) * state.replay).toISOString();
    return t;
  }

  async function startLive() {
    $("status").textContent = "starting live SIP stream…";
    const r = await fetch(`/api/live/start?symbol=${encodeURIComponent(state.symbol)}`, { method: "POST" });
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      state.error = body.detail || r.statusText;
      $("status").textContent = state.error;
      return;
    }
    reload();
  }

  async function reload() {
    const params = new URLSearchParams({
      symbol: state.symbol,
      mode: state.mode,
      date: state.date,
      bar: state.bar,
      range_size: String(state.range),
    });
    if (state.bin !== "auto") params.set("bin", state.bin);
    const until = untilParam(state.chart);
    if (until) params.set("until", until);
    $("status").textContent = `loading ${state.symbol} ${state.mode}…`;
    try {
      const r = await fetch(`/api/chart?${params}`);
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || r.statusText);
      state.chart = body;
      state.error = null;
      document.body.dataset.ready = "0";
      const last = body.last_time ? new Date(body.last_time) : null;
      $("clock").textContent = last ? last.toLocaleTimeString("en-US", { hour12: false, timeZone: "America/New_York" }) : "—";
      const live = body.live_status ? ` · ${body.live_status}` : "";
      $("status").textContent = `${body.symbol} ${body.mode} ${body.date} · ${body.bar_type} · bin $${Number(body.bin_size).toFixed(2)} · ${body.trade_count} prints${live}`;
      draw();
    } catch (err) {
      state.error = String(err.message || err);
      $("status").textContent = state.error;
    }
  }

  function resize() {
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    draw();
  }
  window.addEventListener("resize", resize);

  function fmtVol(v) {
    const n = Math.abs(v);
    if (n >= 1e6) return (v / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return (v / 1e3).toFixed(1) + "K";
    return String(Math.round(v));
  }
  function fmtPx(p) { return Number(p).toFixed(2); }
  function fmtDelta(v) {
    const n = Math.round(v);
    return (n > 0 ? "" : "") + n;
  }

  function priceRange(chart, bars) {
    let lo = Infinity, hi = -Infinity;
    for (const b of (bars || chart.bars)) { lo = Math.min(lo, b.low); hi = Math.max(hi, b.high); }
    const prof = chart.session_profile;
    if (state.view === "session" && prof && prof.levels.length) {
      lo = Math.min(lo, prof.levels[0].price);
      hi = Math.max(hi, prof.levels[prof.levels.length - 1].price + chart.bin_size);
    }
    if (chart.vwap && chart.vwap.length) {
      const offset = Math.max(0, chart.bars.length - (bars || chart.bars).length);
      const series = state.view === "session" ? chart.vwap : chart.vwap.slice(offset);
      for (const p of series) {
        lo = Math.min(lo, p.lower2);
        hi = Math.max(hi, p.upper2);
      }
    }
    if (!isFinite(lo) || !isFinite(hi) || hi <= lo) { lo = 0; hi = 1; }
    const pad = (hi - lo) * 0.04;
    return [lo - pad, hi + pad];
  }

  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#07080a";
    ctx.fillRect(0, 0, w, h);
    const chart = state.chart;
    if (!chart || !chart.bars.length) {
      ctx.fillStyle = "#8b93a3";
      ctx.font = "14px sans-serif";
      ctx.fillText(state.error || "No bars in this window", 24, 36);
      document.body.dataset.ready = state.error ? "error" : "0";
      return;
    }
    const statsH = 62;
    const axisW = 62;
    const leftProf = state.view === "session" || state.view === "profile" ? 118 : 0;
    const rightProf = state.view === "cluster" ? 118 : 86;
    const top = 22;
    const plot = {
      x: 8 + leftProf,
      y: top,
      w: Math.max(40, w - leftProf - rightProf - axisW - 16),
      h: Math.max(40, h - top - statsH - 8),
    };
    const bars = visibleBars(chart);
    const [lo, hi] = priceRange(chart, state.view === "session" ? chart.bars : bars);
    const yOf = (p) => plot.y + (hi - p) / (hi - lo) * plot.h;
    const slot = plot.w / Math.max(bars.length, 1);

    drawGrid(plot, lo, hi, yOf, axisW, w);
    if (state.view === "cluster") drawCluster(chart, bars, plot, slot, yOf);
    else if (state.view === "profile") drawProfileBars(chart, bars, plot, slot, yOf);
    else drawSession(chart, bars, plot, slot, yOf);

    if (leftProf) drawSessionProfile(chart.session_profile, 6, plot, yOf, leftProf - 10, "#e08a2c", chart.prior_profile);
    drawSessionProfile(
      chart.session_profile,
      plot.x + plot.w + 6,
      plot, yOf, rightProf - 8,
      state.view === "cluster" ? "#5b6cff" : "#3d7eff",
      null,
      true,
    );
    drawPriceAxis(plot, lo, hi, yOf, w - axisW);
    drawStats(chart, bars, plot, slot, h - statsH + 2);
    drawHeader(chart, bars, plot);
    document.body.dataset.ready = "1";
  }

  function visibleBars(chart) {
    if (state.view === "session" || chart.bars.length <= 22) return chart.bars;
    const n = state.view === "cluster" ? 16 : 18;
    return chart.bars.slice(-n);
  }

  function drawHeader(chart, bars, plot) {
    const last = bars[bars.length - 1];
    ctx.fillStyle = "#c5ccd8";
    ctx.font = "11px sans-serif";
    const d = last.delta;
    ctx.fillText(
      `${chart.symbol}  O ${fmtPx(last.open)}  H ${fmtPx(last.high)}  L ${fmtPx(last.low)}  C ${fmtPx(last.close)}  Δ ${fmtDelta(d)}  V ${fmtVol(last.volume)}`,
      plot.x, 14,
    );
  }

  function drawGrid(plot, lo, hi, yOf, axisW, width) {
    ctx.strokeStyle = "#161a21";
    ctx.lineWidth = 1;
    const steps = 8;
    ctx.font = "10px sans-serif";
    for (let i = 0; i <= steps; i++) {
      const p = lo + (hi - lo) * (i / steps);
      const y = yOf(p);
      ctx.beginPath();
      ctx.moveTo(plot.x, y);
      ctx.lineTo(plot.x + plot.w, y);
      ctx.stroke();
    }
  }

  function drawPriceAxis(plot, lo, hi, yOf, x) {
    ctx.fillStyle = "#9aa3b2";
    ctx.font = "10px sans-serif";
    const bin = (state.chart && state.chart.bin_size) || 0.1;
    const span = Math.max(hi - lo, bin);
    const skip = Math.max(1, Math.round((span / bin) / 9));
    let p = Math.ceil((lo + 1e-9) / bin) * bin;
    let i = 0;
    for (; p <= hi + 1e-9; p = Math.round((p + bin) * 1e8) / 1e8, i++) {
      if (i % skip) continue;
      ctx.fillText(fmtPx(p), x, yOf(p) + 3);
    }
  }

  function levelColor(delta, maxAbs, buyBias) {
    const a = 0.22 + 0.7 * Math.min(1, Math.abs(delta) / Math.max(maxAbs, 1));
    if (buyBias === "profile") {
      return delta >= 0 ? `rgba(47,191,113,${a})` : `rgba(180,76,255,${a})`;
    }
    return delta >= 0 ? `rgba(61,126,255,${a})` : `rgba(180,76,255,${a})`;
  }

  function drawCluster(chart, bars, plot, slot, yOf) {
    const bin = chart.bin_size;
    let maxAbs = 1;
    for (const b of bars) for (const lv of b.levels) maxAbs = Math.max(maxAbs, Math.abs(lv.delta));
    bars.forEach((bar, i) => {
      const x = plot.x + i * slot + 1;
      const bw = Math.max(2, slot - 2);
      // wick
      ctx.strokeStyle = bar.close >= bar.open ? "#3dcc7a" : "#e05a6a";
      ctx.beginPath();
      ctx.moveTo(x + bw / 2, yOf(bar.high));
      ctx.lineTo(x + bw / 2, yOf(bar.low));
      ctx.stroke();
      for (const lv of bar.levels) {
        const y1 = yOf(lv.price + bin);
        const y2 = yOf(lv.price);
        const top = Math.min(y1, y2);
        const ht = Math.max(1, Math.abs(y2 - y1) - 0.5);
        ctx.fillStyle = levelColor(lv.delta, maxAbs);
        ctx.fillRect(x, top, bw, ht);
        if (ht >= 11 && bw >= 26) {
          ctx.fillStyle = "#f2f5fb";
          ctx.font = `${Math.min(11, ht - 2)}px sans-serif`;
          ctx.textAlign = "center";
          ctx.fillText(fmtDelta(lv.delta), x + bw / 2, top + ht / 2 + 3);
          ctx.textAlign = "left";
        }
      }
      if (bar.poc != null) {
        ctx.strokeStyle = "rgba(245,208,0,0.35)";
        ctx.beginPath();
        ctx.moveTo(x, yOf(bar.poc + bin / 2));
        ctx.lineTo(x + bw, yOf(bar.poc + bin / 2));
        ctx.stroke();
      }
    });
    drawVwap(chart, bars, plot, slot, yOf);
  }

  function drawProfileBars(chart, bars, plot, slot, yOf) {
    const bin = chart.bin_size;
    bars.forEach((bar, i) => {
      const x = plot.x + i * slot;
      const candleW = Math.max(3, slot * 0.22);
      const histX = x + candleW + 2;
      const histW = Math.max(4, slot - candleW - 4);
      const up = bar.close >= bar.open;
      ctx.strokeStyle = up ? "#3dcc7a" : "#e05a6a";
      ctx.fillStyle = up ? "#1f8f52" : "#a33b48";
      ctx.beginPath();
      ctx.moveTo(x + candleW / 2, yOf(bar.high));
      ctx.lineTo(x + candleW / 2, yOf(bar.low));
      ctx.stroke();
      const yO = yOf(bar.open), yC = yOf(bar.close);
      ctx.fillRect(x, Math.min(yO, yC), candleW, Math.max(1, Math.abs(yC - yO)));
      const maxV = Math.max(...bar.levels.map((l) => l.volume), 1);
      for (const lv of bar.levels) {
        const y1 = yOf(lv.price + bin);
        const y2 = yOf(lv.price);
        const top = Math.min(y1, y2);
        const ht = Math.max(1, Math.abs(y2 - y1) - 0.4);
        const w = histW * (lv.volume / maxV);
        ctx.fillStyle = lv.delta >= 0 ? "rgba(47,191,113,0.85)" : "rgba(168,85,247,0.85)";
        ctx.fillRect(histX, top, w, ht);
      }
      if (bar.poc != null) {
        const y = yOf(bar.poc + bin / 2);
        ctx.strokeStyle = "#f5d000";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + slot - 2, y);
        ctx.stroke();
        ctx.lineWidth = 1;
      }
    });
  }

  function drawSession(chart, bars, plot, slot, yOf) {
    ctx.strokeStyle = "#d7dde8";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    bars.forEach((bar, i) => {
      const x = plot.x + i * slot + slot / 2;
      const y = yOf(bar.close);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.lineWidth = 1;
    const prof = chart.session_profile;
    if (prof && prof.poc != null) {
      if (prof.vah != null && prof.val != null) {
        const y1 = yOf(prof.vah + chart.bin_size);
        const y2 = yOf(prof.val);
        ctx.fillStyle = "rgba(47,191,113,0.08)";
        ctx.fillRect(plot.x, Math.min(y1, y2), plot.w, Math.abs(y2 - y1));
      }
      hline(plot, yOf(prof.poc + chart.bin_size / 2), "#f5d000", [4, 3]);
      if (prof.vah != null) hline(plot, yOf(prof.vah + chart.bin_size), "rgba(47,191,113,0.85)", [2, 3]);
      if (prof.val != null) hline(plot, yOf(prof.val), "rgba(47,191,113,0.85)", [2, 3]);
    }
    drawVwap(chart, bars, plot, slot, yOf);
  }

  function hline(plot, y, color, dash) {
    ctx.save();
    ctx.strokeStyle = color;
    ctx.setLineDash(dash || []);
    ctx.beginPath();
    ctx.moveTo(plot.x, y);
    ctx.lineTo(plot.x + plot.w, y);
    ctx.stroke();
    ctx.restore();
  }

  function drawVwap(chart, bars, plot, slot, yOf) {
    if (!chart.vwap || !chart.vwap.length) return;
    const offset = Math.max(0, chart.bars.length - bars.length);
    const series = chart.vwap.slice(offset, offset + bars.length);
    const n = Math.min(series.length, bars.length);
    const line = (key, color, width) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const x = plot.x + i * slot + slot / 2;
        const y = yOf(series[i][key]);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.lineWidth = 1;
    };
    if (state.bands) {
      line("upper2", "rgba(240,193,74,0.28)", 1);
      line("lower2", "rgba(240,193,74,0.28)", 1);
      line("upper1", "rgba(240,193,74,0.5)", 1);
      line("lower1", "rgba(240,193,74,0.5)", 1);
    }
    line("vwap", "#f0c14a", 1.6);
  }

  function drawSessionProfile(profile, x, plot, yOf, width, color, prior, highlightHvn) {
    if (prior && prior.levels && prior.levels.length) {
      paintProfile(prior, x, plot, yOf, width * 0.48, "rgba(155,89,208,0.75)", false);
      x += width * 0.5;
      width *= 0.5;
    }
    if (!profile || !profile.levels.length) return;
    paintProfile(profile, x, plot, yOf, width, color, highlightHvn);
    if (profile.poc != null) {
      const y = yOf(profile.poc);
      ctx.fillStyle = "#f5d000";
      ctx.font = "10px sans-serif";
      ctx.fillText(fmtPx(profile.poc), x, y - 2);
    }
  }

  function paintProfile(profile, x, plot, yOf, width, color, highlightHvn) {
    const maxV = Math.max(...profile.levels.map((l) => l.volume), 1);
    const binGuess = profile.levels.length > 1 ? Math.abs(profile.levels[1].price - profile.levels[0].price) : 0.05;
    for (const lv of profile.levels) {
      const y1 = yOf(lv.price + binGuess);
      const y2 = yOf(lv.price);
      const top = Math.min(y1, y2);
      const ht = Math.max(1, Math.abs(y2 - y1) - 0.3);
      const w = width * (lv.volume / maxV);
      const isPoc = profile.poc != null && Math.abs(lv.price - profile.poc) < 1e-9;
      const inVa = profile.val != null && profile.vah != null && lv.price + 1e-9 >= profile.val && lv.price - 1e-9 <= profile.vah;
      if (isPoc) ctx.fillStyle = "#f5d000";
      else if (highlightHvn && lv.volume >= maxV * 0.72) ctx.fillStyle = "#d7dde8";
      else if (inVa) ctx.fillStyle = color;
      else ctx.fillStyle = color.replace("0.75", "0.4").replace(")", ",0.45)").includes("rgba") ? color : color;
      if (!isPoc && !(highlightHvn && lv.volume >= maxV * 0.72)) {
        ctx.globalAlpha = inVa ? 0.9 : 0.45;
        ctx.fillStyle = color;
      }
      ctx.fillRect(x, top, w, ht);
      ctx.globalAlpha = 1;
    }
  }

  function drawStats(chart, bars, plot, slot, y) {
    const rows = [
      ["V", (b) => fmtVol(b.volume), "#c5ccd8"],
      ["ΔV", (b) => fmtDelta(b.delta), null],
      ["Δ%", (b) => String(Math.round(b.delta_pct)), null],
    ];
    ctx.font = "10px sans-serif";
    rows.forEach((row, ri) => {
      const yy = y + ri * 18;
      ctx.fillStyle = "#8b93a3";
      ctx.fillText(row[0], 6, yy + 12);
      bars.forEach((bar, i) => {
        const x = plot.x + i * slot;
        const val = row[1](bar);
        if (row[0] === "V") ctx.fillStyle = "rgba(90,110,180,0.25)";
        else ctx.fillStyle = bar.delta >= 0 ? "rgba(61,126,255,0.35)" : "rgba(180,76,255,0.35)";
        ctx.fillRect(x + 1, yy, Math.max(2, slot - 2), 16);
        if (slot >= 22) {
          ctx.fillStyle = row[2] || (bar.delta >= 0 ? "#d6e4ff" : "#f0d6ff");
          ctx.textAlign = "center";
          ctx.fillText(val, x + slot / 2, yy + 12);
          ctx.textAlign = "left";
        }
      });
    });
  }

  setInterval(() => {
    if (state.playing) {
      state.replay = Math.min(1, state.replay + 0.012);
      $("scrub").value = Math.round(state.replay * 1000);
      if (state.replay >= 1) {
        state.playing = false;
        $("play").textContent = "Play";
      }
      reload();
    } else if (state.mode === "live") {
      reload();
    }
  }, 700);

  // URL overrides so screenshot tooling can open a specific view.
  const q = new URLSearchParams(location.search);
  if (q.get("symbol")) state.symbol = q.get("symbol").toUpperCase();
  if (q.get("mode")) state.mode = q.get("mode");
  if (q.get("view")) state.view = q.get("view");
  if (q.get("bar")) state.bar = q.get("bar");
  if (q.get("bin")) { state.bin = q.get("bin"); $("bin").value = state.bin; }
  if (q.get("range")) { state.range = Number(q.get("range")) || state.range; $("range-size").value = state.range; }
  if (q.get("date")) { state.date = q.get("date"); $("date").value = state.date; }
  setActive("symbols", "symbol", state.symbol);
  setActive("modes", "mode", state.mode);
  setActive("views", "view", state.view);
  setActive("bars", "bar", state.bar);

  resize();
  reload();
})();
