/* Omni-Scanner Lab — pannello del banco. JS semplice, nessun framework, nessuna richiesta esterna. */
(function () {
  "use strict";

  // ---------- testi (IT predefinito, EN) ----------
  const T = {
    it: {
      sim: "SIMULAZIONE", modbus: "Modbus TCP", lang: "Lingua", theme: "Tema", light: "Chiaro", dark: "Scuro",
      devices: "Dispositivi", device: "Dispositivo", status: "Stato", forcings: "Forzature", requests: "Richieste",
      actions: "Azioni", none: "Nessuna", open: "Apri", reset: "Reset", disconnect: "Scollega", reconnect: "Ricollega",
      export: "Esporta banco", resetAll: "Reset di tutto il banco", back: "Banco", session: "Sessione",
      lastEvents: "ultimi eventi", noEvents: "Ancora nessun evento.", loading: "Carico lo stato…",
      stale: "Il banco non risponde. Riprovo.", notFound: "Dispositivo non presente nel banco.",
      count_one: "{n} dispositivo", count_other: "{n} dispositivi", running: "{n} in marcia",
      reads_one: "{n} lettura", reads_other: "{n} letture", writes_one: "{n} scrittura", writes_other: "{n} scritture",
      rej_one: "{n} rifiutata", rej_other: "{n} rifiutate",
      stopped: "Ferma", waiting: "In attesa", starting: "In avvio", runningS: "In marcia", failed: "Guasto",
      offline: "Scollegata", inSecs: "tra {s} s",
      confirmTitle: "Reset di tutto il banco", confirmText: "Tutti i dispositivi tornano ai valori iniziali: forzature e anomalie armate si tolgono.",
      cancel: "Annulla", doReset: "Fai il reset",
      areaCmd: "Comando dal client", areaCmdSub: "Quello che il client scrive nel dispositivo.",
      areaState: "Stato simulato", areaStateSub: "Quello che calcola il simulatore.",
      areaTests: "Prove", areaTestsSub: "Anomalie, forzature e collegamento.",
      phase: "Fase", set: "Imposta", raw: "grezzo", limits: "limiti", faultsT: "Anomalie", force: "Forza", model: "Modello",
      unforce: "Togli", followsModel: "Segue il modello", clientReads: "Il client legge {v}, il modello è {m}",
      resetDev: "Reset dispositivo", armedNote: "Guasto memorizzato: si toglie solo con il reset.",
      offlineBanner: "Scollegata: il client non riceve risposta (timeout). Il modello continua a funzionare.",
      map: "Mappa dei punti", mapSub: "Offset a base zero; la notazione 00001 / 10001 / 30001 / 40001 è secondaria.",
      pPoint: "Punto", pTable: "Tabella", pOffset: "Offset", pNotation: "Notazione", pType: "Tipo", pUnit: "Unità",
      pScale: "Scala", pAccess: "Client", pModel: "Modello", pRead: "Letto dal client", forcedTag: "forzato",
      r: "Sola lettura", rw: "Lettura e scrittura",
      devEvents: "Eventi del dispositivo",
      ago_now: "ora", ago_s: "{n} s fa", ago_m: "{n} min fa", ago_h: "{n} h fa",
      src_client: "client", src_panel: "pannello", src_sim: "simulatore", src_system: "sistema",
      tbl_coil: "Coil", tbl_discrete: "Discrete input", tbl_holding: "Holding", tbl_input: "Input register",
      ev_read: "Lettura {tb} {range} → {vals}", ev_write: "Scrittura {tb} {off} ← {vals}",
      ev_reject: "Rifiutata: scrittura {tb} {off} ← {vals} ({err})",
      ev_start_pending: "Avvio in corso, ritardo {d} s", ev_started: "In marcia", ev_start_cancelled: "Avvio annullato",
      ev_start_failed: "Mancata partenza: guasto acceso", ev_start_blocked: "Partenza bloccata dal guasto memorizzato",
      ev_stopped: "Ferma", ev_waiting: "Marcia accettata, richiesta 0: in attesa", ev_speed_changed: "Velocità effettiva {v}",
      ev_fault_armed: "Anomalia armata: {f}", ev_fault_disarmed: "Anomalia tolta: {f}",
      ev_forced: "Forzato {k}: {v}", ev_unforced: "Forzatura tolta: {k}", ev_online: "Ricollegata", ev_offline: "Scollegata",
      ev_reset: "Reset",
      err_illegal_value: "valore fuori limite", err_illegal_address: "indirizzo non presente", err_read_only: "sola lettura",
      outOfRange: "fuori limite {lo}–{hi} {u}", notNumber: "Scrivi un numero", genericErr: "Operazione rifiutata",
      boolOn: "Acceso", boolOff: "Spento", clientOffline: "Il banco non è raggiungibile",
      stopCmd: "Stop", runCmd: "Marcia", noteDelay: "Il pannello scrive come se fosse il client.",
      fault_desc_fail_to_start: "Alla scadenza del ritardo la pompa non parte: feedback a 0 e guasto acceso fino al reset.",
      st_run_fb: ["Fermo", "In marcia"], st_fault: ["Assente", "Acceso"],
    },
    en: {
      sim: "SIMULATION", modbus: "Modbus TCP", lang: "Language", theme: "Theme", light: "Light", dark: "Dark",
      devices: "Devices", device: "Device", status: "Status", forcings: "Overrides", requests: "Requests",
      actions: "Actions", none: "None", open: "Open", reset: "Reset", disconnect: "Disconnect", reconnect: "Reconnect",
      export: "Export bench", resetAll: "Reset the whole bench", back: "Bench", session: "Session",
      lastEvents: "latest events", noEvents: "No events yet.", loading: "Loading state…",
      stale: "The bench does not answer. Retrying.", notFound: "Device not found on the bench.",
      count_one: "{n} device", count_other: "{n} devices", running: "{n} running",
      reads_one: "{n} read", reads_other: "{n} reads", writes_one: "{n} write", writes_other: "{n} writes",
      rej_one: "{n} rejected", rej_other: "{n} rejected",
      stopped: "Stopped", waiting: "Waiting", starting: "Starting", runningS: "Running", failed: "Fault",
      offline: "Disconnected", inSecs: "in {s} s",
      confirmTitle: "Reset the whole bench", confirmText: "All devices go back to their initial values: overrides and armed faults are removed.",
      cancel: "Cancel", doReset: "Reset",
      areaCmd: "Command from the client", areaCmdSub: "What the client writes to the device.",
      areaState: "Simulated state", areaStateSub: "What the simulator calculates.",
      areaTests: "Tests", areaTestsSub: "Faults, overrides and connection.",
      phase: "Phase", set: "Set", raw: "raw", limits: "limits", faultsT: "Faults", force: "Override", model: "Model",
      unforce: "Remove", followsModel: "Follows the model", clientReads: "The client reads {v}, the model is {m}",
      resetDev: "Reset device", armedNote: "Latched fault: only a reset clears it.",
      offlineBanner: "Disconnected: the client gets no answer (timeout). The model keeps running.",
      map: "Point map", mapSub: "Zero-based offsets; the 00001 / 10001 / 30001 / 40001 notation is secondary.",
      pPoint: "Point", pTable: "Table", pOffset: "Offset", pNotation: "Notation", pType: "Type", pUnit: "Unit",
      pScale: "Scale", pAccess: "Client", pModel: "Model", pRead: "Read by client", forcedTag: "overridden",
      r: "Read only", rw: "Read and write",
      devEvents: "Device events",
      ago_now: "now", ago_s: "{n} s ago", ago_m: "{n} min ago", ago_h: "{n} h ago",
      src_client: "client", src_panel: "panel", src_sim: "simulator", src_system: "system",
      tbl_coil: "Coil", tbl_discrete: "Discrete input", tbl_holding: "Holding", tbl_input: "Input register",
      ev_read: "Read {tb} {range} → {vals}", ev_write: "Write {tb} {off} ← {vals}",
      ev_reject: "Rejected: write {tb} {off} ← {vals} ({err})",
      ev_start_pending: "Starting, delay {d} s", ev_started: "Running", ev_start_cancelled: "Start cancelled",
      ev_start_failed: "Failure to start: fault on", ev_start_blocked: "Start blocked by the latched fault",
      ev_stopped: "Stopped", ev_waiting: "Run accepted, request 0: waiting", ev_speed_changed: "Actual speed {v}",
      ev_fault_armed: "Fault armed: {f}", ev_fault_disarmed: "Fault removed: {f}",
      ev_forced: "Overridden {k}: {v}", ev_unforced: "Override removed: {k}", ev_online: "Reconnected", ev_offline: "Disconnected",
      ev_reset: "Reset",
      err_illegal_value: "value out of range", err_illegal_address: "address not mapped", err_read_only: "read only",
      outOfRange: "out of range {lo}–{hi} {u}", notNumber: "Enter a number", genericErr: "Operation rejected",
      boolOn: "On", boolOff: "Off", clientOffline: "The bench cannot be reached",
      stopCmd: "Stop", runCmd: "Run", noteDelay: "The panel writes as if it were the client.",
      fault_desc_fail_to_start: "When the start delay ends the pump does not start: feedback stays at 0 and the fault turns on until you reset.",
      st_run_fb: ["Stopped", "Running"], st_fault: ["None", "On"],
    },
  };

  // ---------- stato dell'applicazione ----------
  const store = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* ignora */ } };
  let lang = store("omni-lab.lang") === "en" ? "en" : "it";
  let theme = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  let S = null;          // ultima istantanea
  let EV = [];           // ultimi eventi
  let stale = false;     // ultima richiesta fallita
  const drafts = {};     // testo scritto nei campi e non ancora inviato
  const errors = {};     // errori vicino ai campi
  let dialogAction = null;

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const t = (key, vars) => {
    let s = (T[lang][key] !== undefined ? T[lang][key] : T.it[key]);
    if (s === undefined) return key;
    if (vars) for (const k in vars) s = s.split("{" + k + "}").join(vars[k]);
    return s;
  };
  const tn = (key, n) => t(key + (n === 1 ? "_one" : "_other"), { n });
  const L = (o) => (o && (o[lang] || o.it || Object.values(o)[0])) || "";
  const locale = () => (lang === "it" ? "it-IT" : "en-US");
  const num = (v, dec) => Number(v).toLocaleString(locale(), { minimumFractionDigits: dec, maximumFractionDigits: dec });

  // ---------- valori e indirizzi ----------
  const hasScale = (p) => p.type !== "bool" && (p.unit || p.scale !== 1);
  const pctText = (raw, p) => num(raw * p.scale, p.decimals);
  const valueText = (raw, p) => (hasScale(p) ? pctText(raw, p) + (p.unit ? " " + p.unit : "") : String(raw));
  const BASE = { coil: 0, discrete: 10000, input: 30000, holding: 40000 };
  const notation = (p) => String(BASE[p.table] + p.offset + 1).padStart(5, "0");
  const parseNum = (s) => {
    s = String(s).trim().replace(",", ".");
    return /^-?\d+(\.\d+)?$/.test(s) ? Number(s) : NaN;
  };
  const toRaw = (txt, p) => {
    const v = parseNum(txt);
    return Number.isFinite(v) ? Math.round(v / p.scale) : NaN;
  };
  const getDev = (id) => (S ? S.devices.find((d) => d.unit_id === id) : null);
  const getPoint = (d, key) => d.points.find((p) => p.key === key);
  const forceable = (p) => p.role === "feedback" || p.role === "status";

  function statusOf(d) {
    if (!d.online) return { cls: "off", label: t("offline"), row: "is-off" };
    switch (d.phase) {
      case "running": return { cls: "ok", label: t("runningS"), row: "" };
      case "starting": return { cls: "warn", label: t("starting"), row: "" };
      case "waiting": return { cls: "info", label: t("waiting"), row: "" };
      case "failed": return { cls: "bad", label: t("failed"), row: "is-fault" };
      default: return { cls: "", label: t("stopped"), row: "" };
    }
  }
  const secs = (v) => num(v, 1);

  // ---------- icone (SVG in linea) ----------
  const SVG = (inner, extra) => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extra || ""}>${inner}</svg>`;
  const ICON_BACK = SVG('<path d="M10 3 5 8l5 5"/>');
  const ICON_DL = SVG('<path d="M8 2v8M4.5 6.5 8 10l3.5-3.5M3 13h10"/>');
  const ICON_WARN = SVG('<path d="M8 2.5 14 13H2L8 2.5Z"/><path d="M8 6.5v3M8 11.3v.2"/>');

  // ---------- componenti ----------
  function seg(label, options, current, attrs, wide) {
    const i = Math.max(0, options.findIndex((o) => o.v === current));
    return `<div class="seg${wide ? " wide" : ""}" data-n="${options.length}" data-i="${i}" role="group" aria-label="${esc(label)}">` +
      options.map((o) => `<button type="button" aria-pressed="${o.v === current}" data-val="${esc(o.v)}" ${attrs}>${esc(o.label)}</button>`).join("") + `</div>`;
  }
  const pill = (cls, text, big) => `<span class="pill ${cls}${big ? " big" : ""}">${esc(text)}</span>`;

  function chrome() {
    const bench = S ? L(S.bench.name) : "";
    const mb = S ? `${S.bench.modbus.host}:${S.bench.modbus.port}` : "";
    return `<a class="brand" href="#/" aria-label="Omni-Scanner Lab">
      <svg viewBox="0 0 28 28" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="14" cy="14" r="10"/><circle cx="14" cy="14" r="3.2" fill="currentColor" stroke="none"/><path d="M14 4v4M14 20v4M4 14h4M20 14h4"/></svg>
      <span class="brand-text"><span class="brand-title">Omni-Scanner Lab</span><span class="brand-bench">${esc(bench)}</span></span></a>
      <span class="sim-badge" role="status">${esc(t("sim"))}</span>
      <div class="endpoint"><span class="lbl">${esc(t("modbus"))}</span><code>${esc(mb)}</code></div>
      <div class="spacer"></div>
      <div class="tools">
        ${seg(t("lang"), [{ v: "it", label: "IT" }, { v: "en", label: "EN" }], lang, 'data-act="lang"')}
        ${seg(t("theme"), [{ v: "light", label: t("light") }, { v: "dark", label: t("dark") }], theme, 'data-act="theme"')}
      </div>`;
  }

  // ---------- eventi ----------
  function ago(e) {
    const d = Math.max(0, S.session.t - e.t);
    if (d < 1) return t("ago_now");
    if (d < 60) return t("ago_s", { n: Math.floor(d) });
    if (d < 3600) return t("ago_m", { n: Math.floor(d / 60) });
    return t("ago_h", { n: Math.floor(d / 3600) });
  }
  function errText(kind) {
    return t("err_" + kind) !== "err_" + kind ? t("err_" + kind) : kind;
  }
  function evText(e) {
    const d = e.data || {};
    const tb = d.table ? t("tbl_" + d.table).toLowerCase() : "";
    const vals = (d.values || []).join(", ");
    const dev = getDev(e.unit_id);
    const pointName = (key) => {
      const p = dev && key ? getPoint(dev, key) : null;
      return p ? L(p.name) : key;
    };
    switch (e.kind) {
      case "read": {
        const range = d.count > 1 ? `${d.offset}–${d.offset + d.count - 1}` : String(d.offset);
        return t("ev_read", { tb, range, vals }) + (d.repeat > 1 ? ` (×${d.repeat})` : "");
      }
      case "write": return t("ev_write", { tb, off: d.offset, vals });
      case "reject": return t("ev_reject", { tb, off: d.offset, vals, err: errText(d.error) });
      case "start_pending": return t("ev_start_pending", { d: secs(d.delay_s) });
      case "speed_changed": {
        const p = dev ? getPoint(dev, d.key) : null;
        return t("ev_speed_changed", { v: p ? valueText(d.values[0], p) : vals });
      }
      case "fault_armed":
      case "fault_disarmed": {
        const f = dev ? dev.faults.find((x) => x.key === d.fault) : null;
        return t("ev_" + e.kind, { f: f ? L(f.name) : d.fault });
      }
      case "forced": {
        const p = dev ? getPoint(dev, d.key) : null;
        return t("ev_forced", { k: pointName(d.key), v: p ? valueText(d.values[0], p) : vals });
      }
      case "unforced": return t("ev_unforced", { k: pointName(d.key) });
      default: return T[lang]["ev_" + e.kind] !== undefined ? t("ev_" + e.kind) : e.kind;
    }
  }
  function eventsList(unit, max) {
    const list = EV.filter((e) => unit === null || e.unit_id === unit).slice(-max).reverse();
    if (!list.length) return `<p class="empty">${esc(t("noEvents"))}</p>`;
    return `<ul class="events">` + list.map((e) => {
      const dev = getDev(e.unit_id);
      const who = unit === null ? `<b>${esc(dev ? dev.name : "ID " + e.unit_id)}</b>` : "";
      return `<li class="${e.kind === "reject" ? "reject" : ""}"><span class="when">${esc(ago(e))}</span><span class="what">` +
        `<span class="who"><span class="src ${esc(e.source)}">${esc(t("src_" + e.source))}</span>${who}</span>${esc(evText(e))}</span></li>`;
    }).join("") + `</ul>`;
  }

  // ---------- vista Banco ----------
  function viewBench() {
    const devs = S.devices;
    const running = devs.filter((d) => d.online && d.phase === "running").length;
    const rows = devs.map((d) => {
      const st = statusOf(d);
      const forced = d.forced.map((k) => { const p = getPoint(d, k); return `<span class="chip forced">${esc(p ? L(p.name) : k)}</span>`; }).join("");
      const cd = d.online && d.phase === "starting" ? `<span class="countdown">${esc(t("inSecs", { s: secs(d.pending_s) }))}</span>` : "";
      const rq = d.requests;
      return `<tr class="${st.row}"><td><a class="name" href="#/device/${d.unit_id}">${esc(d.name)}</a>
        <div class="meta"><span class="chip mono">ID ${d.unit_id}</span><span>${esc(t("modbus"))}</span><span>${esc(L(d.profile_name))}</span></div></td>
        <td><div class="state">${pill(st.cls, st.label)}${cd}</div></td>
        <td>${forced ? `<div class="chips">${forced}</div>` : `<span class="faint">${esc(t("none"))}</span>`}</td>
        <td><div class="count">${esc(tn("reads", rq.reads))}<br>${esc(tn("writes", rq.writes))}${rq.rejected ? " · " + esc(tn("rej", rq.rejected)) : ""}</div></td>
        <td><div class="acts"><a class="btn small" href="#/device/${d.unit_id}">${esc(t("open"))}</a>
          <button type="button" class="btn small ghost" data-act="reset1" data-unit="${d.unit_id}">${esc(t("reset"))}</button>
          <button type="button" class="btn small ${d.online ? "ghost" : ""}" data-act="online" data-unit="${d.unit_id}" data-val="${d.online ? "0" : "1"}">${esc(d.online ? t("disconnect") : t("reconnect"))}</button></div></td></tr>`;
    }).join("");
    return `<div class="page-head"><div class="titles"><h1>${esc(t("devices"))}</h1>
      <p class="sub">${esc(tn("count", devs.length))}, ${esc(t("running", { n: running }))}</p></div>
      <div class="page-actions"><a class="btn" href="/api/bench/export" download="banco.json">${ICON_DL}${esc(t("export"))}</a>
      <button type="button" class="btn danger" data-act="resetall">${esc(t("resetAll"))}</button></div></div>
      <div class="layout with-side">
        <section class="card" aria-label="${esc(t("devices"))}"><div class="tablewrap"><table class="devtable">
          <thead><tr><th scope="col">${esc(t("device"))}</th><th scope="col">${esc(t("status"))}</th><th scope="col">${esc(t("forcings"))}</th><th scope="col">${esc(t("requests"))}</th><th scope="col"><span class="sr">${esc(t("actions"))}</span></th></tr></thead>
          <tbody>${rows}</tbody></table></div></section>
        <section class="card" aria-label="${esc(t("session"))}"><div class="card-head"><h2>${esc(t("session"))}</h2><span class="muted small-t">${esc(t("lastEvents"))}</span></div>
          <div class="gap12"></div>${eventsList(null, 40)}</section></div>`;
  }

  // ---------- vista Dispositivo ----------
  function errLine(k) { return errors[k] ? `<div class="errmsg" role="alert">${esc(errors[k])}</div>` : ""; }

  function cmdField(d, p) {
    const k = `p:${d.unit_id}:${p.key}`;
    const head = `<div class="label">${esc(L(p.name))} <span class="addr">${esc(p.table)} ${notation(p)}</span></div>`;
    if (p.type === "bool") {
      const names = p.key === "run_cmd" ? [t("stopCmd"), t("runCmd")] : ["0", "1"];
      return `<div class="field">${head}<div class="row">${seg(L(p.name), [{ v: "0", label: names[0] }, { v: "1", label: names[1] }],
        String(p.model), `data-act="cmd" data-unit="${d.unit_id}" data-key="${p.key}"`, true)}<span class="raw">${esc(t("raw"))} <code>${p.model}</code></span></div>${errLine(k)}</div>`;
    }
    const shown = k in drafts ? drafts[k] : pctText(p.model, p);
    const lim = `${num(p.min * p.scale, p.decimals)}–${num(p.max * p.scale, p.decimals)} ${p.unit}`.trim();
    return `<div class="field">${head}<div class="row">
      <input class="input${errors[k] ? " err" : ""}" type="text" inputmode="decimal" autocomplete="off" spellcheck="false" value="${esc(shown)}"
        data-input="${k}" data-act-enter="setnum" data-unit="${d.unit_id}" data-key="${p.key}" aria-label="${esc(L(p.name))}${p.unit ? " (" + esc(p.unit) + ")" : ""}">
      <span class="unit">${esc(p.unit)}</span>
      <button type="button" class="btn primary small" data-act="setnum" data-unit="${d.unit_id}" data-key="${p.key}">${esc(t("set"))}</button></div>
      ${errLine(k)}<div class="raw">${esc(t("raw"))} <code>${p.model}</code> · ${esc(t("limits"))} ${esc(lim)}</div></div>`;
  }

  function stateRow(d, p) {
    const addr = `<small>${esc(p.table)} ${notation(p)}</small>`;
    if (p.type === "bool") {
      const names = T[lang]["st_" + p.key] || [t("boolOff"), t("boolOn")];
      const on = p.model === 1;
      const cls = on ? (p.key === "fault" ? "bad" : "ok") : "off";
      return `<div class="kv"><div class="k">${esc(L(p.name))}${addr}</div><div class="v">${pill(cls, names[on ? 1 : 0])}</div></div>`;
    }
    return `<div class="kv"><div class="k">${esc(L(p.name))}${addr}</div><div class="v"><span class="big-num">${esc(pctText(p.model, p))}<small>${esc(p.unit)}</small></span>
      <div class="raw">${esc(t("raw"))} <code>${p.model}</code></div></div></div>`;
  }

  function forceRow(d, p) {
    const k = `f:${d.unit_id}:${p.key}`;
    const note = p.forced ? t("clientReads", { v: valueText(p.value, p), m: valueText(p.model, p) }) : t("followsModel");
    let ctl;
    if (p.type === "bool") {
      ctl = seg(t("force") + " " + L(p.name), [{ v: "null", label: t("model") }, { v: "0", label: "0" }, { v: "1", label: "1" }],
        p.forced ? String(p.value) : "null", `data-act="force" data-unit="${d.unit_id}" data-key="${p.key}"`);
    } else {
      ctl = `<input class="input${errors[k] ? " err" : ""}" type="text" inputmode="decimal" autocomplete="off" spellcheck="false" placeholder="${esc(p.unit)}"
        value="${esc(k in drafts ? drafts[k] : p.forced ? pctText(p.value, p) : "")}" data-input="${k}" data-act-enter="forcenum" data-unit="${d.unit_id}" data-key="${p.key}"
        aria-label="${esc(t("force") + " " + L(p.name) + (p.unit ? " (" + p.unit + ")" : ""))}">
        <button type="button" class="btn small" data-act="forcenum" data-unit="${d.unit_id}" data-key="${p.key}">${esc(t("force"))}</button>` +
        (p.forced ? `<button type="button" class="btn small ghost" data-act="force" data-val="null" data-unit="${d.unit_id}" data-key="${p.key}">${esc(t("unforce"))}</button>` : "");
    }
    return `<div class="force${p.forced ? " on" : ""}"><div class="n">${esc(L(p.name))}<small>${esc(note)}</small></div><div class="row">${ctl}</div>${errLine(k) ? `<div class="span2">${errLine(k)}</div>` : ""}</div>`;
  }

  function pointRow(p) {
    const diff = p.forced && p.value !== p.model;
    const cell = (raw) => hasScale(p) ? `<span class="val">${esc(valueText(raw, p))}<small>${raw}</small></span>` : `<span class="val">${raw}</span>`;
    return `<tr class="${p.forced ? "forced" : ""}"><td class="pn">${esc(L(p.name))}<small>${esc(p.key)}</small></td>
      <td class="tbl">${esc(t("tbl_" + p.table))}</td><td class="r val">${p.offset}</td><td class="val">${notation(p)}</td>
      <td>${esc(p.type)}</td><td>${p.unit ? esc(p.unit) : '<span class="faint">—</span>'}</td><td class="r val">${esc(num(p.scale, p.scale < 1 ? 2 : 0))}</td>
      <td>${esc(t(p.access))}</td><td class="r">${cell(p.model)}</td>
      <td class="r${diff ? " diff" : ""}">${cell(p.value)}${diff ? `<span class="val"><small>${esc(t("forcedTag"))}</small></span>` : ""}</td></tr>`;
  }

  function viewDevice(id) {
    const d = getDev(id);
    if (!d) return `<div class="page-head"><div class="titles"><a class="crumb" href="#/">${ICON_BACK}${esc(t("back"))}</a><h1>${esc(t("notFound"))}</h1></div></div>`;
    const st = statusOf(d);
    const cmds = d.points.filter((p) => p.role === "command").map((p) => cmdField(d, p)).join("");
    const states = d.points.filter(forceable).map((p) => stateRow(d, p)).join("");
    const cd = d.online && d.phase === "starting" ? `<span class="countdown">${esc(t("inSecs", { s: secs(d.pending_s) }))}</span>` : "";
    const faults = d.faults.map((f) => `<div class="field"><button type="button" class="switch" role="switch" aria-checked="${f.armed}" data-act="arm" data-unit="${d.unit_id}" data-key="${f.key}">
      <span class="track"></span><span class="t">${esc(L(f.name))}</span></button>
      ${(T[lang]["fault_desc_" + f.key] || (f.description && f.description[lang])) ? `<p class="hint">${esc(T[lang]["fault_desc_" + f.key] ? t("fault_desc_" + f.key) : f.description[lang])}</p>` : ""}</div>`).join("");
    const forces = d.points.filter(forceable).map((p) => forceRow(d, p)).join("");
    return `<div class="page-head"><div class="titles"><a class="crumb" href="#/">${ICON_BACK}${esc(t("back"))}</a><h1>${esc(d.name)}</h1>
      <p class="sub"><span class="mono">ID ${d.unit_id}</span> · ${esc(t("modbus"))} · ${esc(L(d.profile_name))}</p></div>${pill(st.cls, st.label, true)}</div>
      ${d.online ? "" : `<div class="banner" role="status">${ICON_WARN}<span>${esc(t("offlineBanner"))}</span></div>`}
      <div class="areas">
        <section class="card area" aria-labelledby="a1"><div class="card-head"><h2 id="a1">${esc(t("areaCmd"))}</h2></div><p class="card-sub">${esc(t("areaCmdSub"))}</p>
          <div class="card-body">${cmds}<p class="hint sec-gap">${esc(t("noteDelay"))}</p></div></section>
        <section class="card area" aria-labelledby="a2"><div class="card-head"><h2 id="a2">${esc(t("areaState"))}</h2></div><p class="card-sub">${esc(t("areaStateSub"))}</p>
          <div class="card-body"><div class="kv"><div class="k">${esc(t("phase"))}</div><div class="v phase">${cd}${pill(st.cls, st.label)}</div></div>${states}</div></section>
        <section class="card area" aria-labelledby="a3"><div class="card-head"><h2 id="a3">${esc(t("areaTests"))}</h2></div><p class="card-sub">${esc(t("areaTestsSub"))}</p>
          <div class="card-body">${faults}${d.latched_fault ? `<p class="hint">${esc(t("armedNote"))}</p>` : ""}<hr class="divider">
            <div class="label gap8">${esc(t("forcings"))}</div><div class="forcelist">${forces}</div></div>
          <div class="card-foot"><button type="button" class="btn" data-act="reset1" data-unit="${d.unit_id}">${esc(t("resetDev"))}</button>
            <button type="button" class="btn ${d.online ? "danger" : ""}" data-act="online" data-unit="${d.unit_id}" data-val="${d.online ? "0" : "1"}">${esc(d.online ? t("disconnect") : t("reconnect"))}</button></div></section>
      </div>
      <section class="card sec-gap" aria-labelledby="mp"><div class="card-head"><h2 id="mp">${esc(t("map"))}</h2></div><p class="card-sub">${esc(t("mapSub"))}</p>
        <div class="card-body flush"><div class="tablewrap"><table class="points"><thead><tr>
          <th scope="col">${esc(t("pPoint"))}</th><th scope="col">${esc(t("pTable"))}</th><th scope="col" class="r">${esc(t("pOffset"))}</th><th scope="col">${esc(t("pNotation"))}</th>
          <th scope="col">${esc(t("pType"))}</th><th scope="col">${esc(t("pUnit"))}</th><th scope="col" class="r">${esc(t("pScale"))}</th><th scope="col">${esc(t("pAccess"))}</th>
          <th scope="col" class="r">${esc(t("pModel"))}</th><th scope="col" class="r">${esc(t("pRead"))}</th></tr></thead>
          <tbody>${d.points.map(pointRow).join("")}</tbody></table></div></div></section>
      <section class="card sec-gap" aria-label="${esc(t("devEvents"))}"><div class="card-head"><h2>${esc(t("devEvents"))}</h2></div><div class="gap12"></div>${eventsList(d.unit_id, 30)}</section>`;
  }

  // ---------- disegno con aggiornamento sul posto (mantiene focus, scorrimento e animazioni) ----------
  function syncAttrs(f, to) {
    for (const a of Array.from(f.attributes)) if (!to.hasAttribute(a.name)) f.removeAttribute(a.name);
    for (const a of Array.from(to.attributes)) if (f.getAttribute(a.name) !== a.value) f.setAttribute(a.name, a.value);
  }
  function morph(from, to) {
    const fc = Array.from(from.childNodes), tc = Array.from(to.childNodes);
    for (let i = 0; i < Math.max(fc.length, tc.length); i++) {
      const f = fc[i], n = tc[i];
      if (!n) { from.removeChild(f); continue; }
      if (!f) { from.appendChild(n); continue; }
      if (f.nodeType !== n.nodeType || f.nodeName !== n.nodeName) { from.replaceChild(n, f); continue; }
      if (n.nodeType === 3) { if (f.nodeValue !== n.nodeValue) f.nodeValue = n.nodeValue; continue; }
      syncAttrs(f, n);
      if (f.nodeName === "INPUT") {
        if (f !== document.activeElement && f.value !== (n.getAttribute("value") || "")) f.value = n.getAttribute("value") || "";
      } else morph(f, n);
    }
  }
  function patch(el, html) {
    const tpl = document.createElement(el.tagName);
    tpl.innerHTML = html;
    morph(el, tpl);
  }

  function route() {
    const m = /^#\/device\/(\d+)$/.exec(location.hash);
    return m ? Number(m[1]) : null;
  }
  function render() {
    document.documentElement.lang = lang;
    document.documentElement.dataset.theme = theme;
    document.title = "Omni-Scanner Lab — " + (S ? L(S.bench.name) : "");
    patch($("chrome"), chrome());
    if (!S) { patch($("view"), `<p class="loading">${esc(t("loading"))}</p>`); return; }
    const id = route();
    const banner = stale ? `<div class="banner bad" role="alert">${ICON_WARN}<span>${esc(t("stale"))}</span></div>` : "";
    patch($("view"), banner + (id === null ? viewBench() : viewDevice(id)));
  }

  // ---------- rete ----------
  async function api(method, path, body) {
    const opt = { method, cache: "no-store", headers: {} };
    if (method === "POST") {
      opt.headers = { "Content-Type": "application/json", "X-Omni-Lab": "1" };
      opt.body = JSON.stringify(body || {});
    }
    const r = await fetch(path, opt);
    let j = null;
    try { j = await r.json(); } catch (e) { /* corpo vuoto */ }
    if (!r.ok) { const err = new Error((j && j.message) || String(r.status)); err.kind = j && j.error; throw err; }
    return j;
  }
  let timer = null;
  async function poll() {
    clearTimeout(timer);
    try {
      const [st, ev] = await Promise.all([api("GET", "/api/state"), api("GET", "/api/events?after=0")]);
      S = st; EV = ev; stale = false;
    } catch (e) { stale = true; }
    render();
    timer = setTimeout(poll, 500);
  }

  function toast(msg) {
    const el = $("toast");
    el.textContent = msg; el.hidden = false;
    clearTimeout(toast.t);
    toast.t = setTimeout(() => { el.hidden = true; }, 4000);
  }
  // errore del server -> testo vicino al campo (key) o avviso
  function failure(e, key, p) {
    let msg;
    if (!e.kind) msg = t("clientOffline");
    else if (e.kind === "illegal_value" && p && hasScale(p)) {
      msg = t("outOfRange", { lo: num(p.min * p.scale, p.decimals), hi: num(p.max * p.scale, p.decimals), u: p.unit }).trim();
    } else if (e.kind === "illegal_value" || e.kind === "read_only" || e.kind === "illegal_address") msg = errText(e.kind);
    else msg = lang === "it" ? e.message : t("genericErr");
    if (key) errors[key] = msg; else toast(msg);
  }
  async function run(path, body, key, p) {
    try {
      await api("POST", path, body);
      if (key) { delete errors[key]; delete drafts[key]; }
    } catch (e) { failure(e, key, p); }
    poll();
  }

  // ---------- azioni ----------
  function confirmDialog(title, text, okLabel, action) {
    const dlg = $("dlg");
    dialogAction = action;
    dlg.innerHTML = `<div class="dlg"><h2>${esc(title)}</h2><p>${esc(text)}</p><div class="dlg-acts">
      <button type="button" class="btn ghost" data-act="dlg-cancel">${esc(t("cancel"))}</button>
      <button type="button" class="btn danger" data-act="dlg-ok">${esc(okLabel)}</button></div></div>`;
    if (!dlg.open) dlg.showModal();
  }
  function closeDialog() { const dlg = $("dlg"); if (dlg.open) dlg.close(); dialogAction = null; }

  function onAct(el) {
    const act = el.dataset.act, unit = Number(el.dataset.unit), key = el.dataset.key;
    const d = getDev(unit), p = d && key ? getPoint(d, key) : null;
    const draftOf = (k, fallback) => (k in drafts ? drafts[k] : fallback);
    switch (act) {
      case "lang": lang = el.dataset.val; save("omni-lab.lang", lang); render(); break;
      case "theme": theme = el.dataset.val; save("omni-lab.theme", theme); render(); break;
      case "cmd": run(`/api/devices/${unit}/points/${key}`, { value: Number(el.dataset.val) }, `p:${unit}:${key}`, p); break;
      case "setnum": {
        const k = `p:${unit}:${key}`;
        const raw = toRaw(draftOf(k, pctText(p.model, p)), p);
        if (Number.isNaN(raw)) { errors[k] = t("notNumber"); render(); break; }
        run(`/api/devices/${unit}/points/${key}`, { value: raw }, k, p);
        break;
      }
      case "arm": run(`/api/devices/${unit}/faults/${key}`, { armed: el.getAttribute("aria-checked") !== "true" }); break;
      case "force": {
        const v = el.dataset.val === "null" ? null : Number(el.dataset.val);
        run(`/api/devices/${unit}/force/${key}`, { value: v }, `f:${unit}:${key}`, p);
        if (v === null) delete drafts[`f:${unit}:${key}`];
        break;
      }
      case "forcenum": {
        const k = `f:${unit}:${key}`;
        const raw = toRaw(draftOf(k, ""), p);
        if (Number.isNaN(raw)) { errors[k] = t("notNumber"); render(); break; }
        run(`/api/devices/${unit}/force/${key}`, { value: raw }, k, p);
        break;
      }
      case "online": run(`/api/devices/${unit}/online`, { online: el.dataset.val === "1" }); break;
      case "reset1": run(`/api/devices/${unit}/reset`, {}); break;
      case "resetall": confirmDialog(t("confirmTitle"), t("confirmText"), t("doReset"), () => run("/api/reset", {})); break;
      case "dlg-ok": { const a = dialogAction; closeDialog(); if (a) a(); break; }
      case "dlg-cancel": closeDialog(); break;
    }
  }

  document.addEventListener("click", (ev) => {
    const el = ev.target.closest("[data-act]");
    if (el && !el.disabled) onAct(el);
  });
  document.addEventListener("input", (ev) => {
    const k = ev.target.dataset && ev.target.dataset.input;
    if (!k) return;
    drafts[k] = ev.target.value;
    delete errors[k];
    render();
  });
  document.addEventListener("keydown", (ev) => {
    const el = ev.target;
    if (ev.key === "Enter" && el.dataset && el.dataset.actEnter) {
      ev.preventDefault();
      onAct({ dataset: Object.assign({}, el.dataset, { act: el.dataset.actEnter }), getAttribute: () => null });
    }
  });
  $("dlg").addEventListener("close", () => { dialogAction = null; });
  window.addEventListener("hashchange", () => { window.scrollTo(0, 0); render(); });

  render();
  poll();
})();
