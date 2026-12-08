/* core.js —— 公共工具：状态、设置、页签、Markdown 渲染 */

const $ = (id) => document.getElementById(id);
const LS_KEY = "ugnote_studio_v2";

const ST = {
  messages: [],
  turns: 0,
  started: false,
  running: false,
  attached: [],       // [{name, dataUrl}]
  settings: {},
  logs: [],
  memories: [],
  currentLog: null,
  lastLogRefs: [],    // 上一次聊天实际参考了哪几篇旧日记
  lastLogTotal: 0,
};

const hooks = { chat: null, plan: null, memory: null, logs: null, export: null };

/* ---------------- 设置持久化 ---------------- */
const SFIELDS = ["base", "key", "model", "mode", "density", "notebook", "section",
                 "wx_persona", "wx_gap_min", "wx_gap_max", "wx_digest_hour", "wx_digest_min",
                 "wx_debounce", "wx_asr_base", "wx_asr_key", "wx_asr_model", "auth_age"];
const SBOOLS = ["useLogs", "wx_proactive", "autoSum"];   // 勾选框类的设置
const SBOOL_DEFAULT = { useLogs: true, wx_proactive: false, autoSum: true };   // 自动整理默认开着
let _saveTimer = null;

function applySettingsToUI() {
  SFIELDS.forEach((f) => {
    if (ST.settings[f] !== undefined && $(f)) $(f).value = ST.settings[f];
  });
  SBOOLS.forEach((f) => {
    if (!$(f)) return;
    const dflt = SBOOL_DEFAULT[f] === true;
    const raw = ST.settings[f];
    let on;
    if (raw === undefined) on = dflt;
    else if (typeof raw === "string") on = !/^(false|0|no|off|)$/i.test(raw.trim());
    else on = !!raw;
    $(f).checked = on;
  });
  if ($("base") && !$("base").value) $("base").value = "https://api.deepseek.com/v1";
  if ($("model") && !$("model").value) $("model").value = "deepseek-flash";
  if ($("wx_gap_min") && !$("wx_gap_min").value) $("wx_gap_min").value = "2";
  if ($("wx_gap_max") && !$("wx_gap_max").value) $("wx_gap_max").value = "6";
  if ($("wx_digest_hour") && !$("wx_digest_hour").value) $("wx_digest_hour").value = "22";
  if ($("wx_digest_min") && !$("wx_digest_min").value) $("wx_digest_min").value = "0";
  if ($("auth_age") && !$("auth_age").value) $("auth_age").value = "30";
  // 下拉框空着会显示成第一项（「不等」），实际默认是 4 秒，别让显示和后台不一致
  if ($("wx_debounce") && !$("wx_debounce").value) {
    $("wx_debounce").value = "4";
  } else if ($("wx_debounce") && ["0", "2", "4", "6", "10"].indexOf($("wx_debounce").value) < 0) {
    $("wx_debounce").value = "4";
  }
}

function loadSettings() {
  // 只认服务端那一份，浏览器本地缓存不再参与（免得旧密钥、旧配置回魂）
  ST.settings = {};
  try { localStorage.removeItem(LS_KEY); } catch (e) {}
  applySettingsToUI();
  syncSettings();        // 从服务端拉一份（换电脑 / 换手机都靠这个）
}

/* 服务端配置是唯一权威：任何设备、任何浏览器打开，都拿同一套密钥 */
function syncSettings() {
  fetch("/api/settings", { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      if (!d || !d.ok || !d.settings) return;
      const srv = d.settings;
      if (!Object.keys(srv).length) {          // 服务端是空的：本地这份也不作数（可能是上一个版本的残留密钥）
        ST.settings = {};
        try { localStorage.removeItem(LS_KEY); } catch (e) {}
        applySettingsToUI();
        window.dispatchEvent(new CustomEvent("ugnote:settings", { detail: { field: "" } }));
        return;
      }
      ST.settings = Object.assign({}, ST.settings, srv);
      try { localStorage.setItem(LS_KEY, JSON.stringify(ST.settings)); } catch (e) {}
      applySettingsToUI();
    })
    .catch(() => {});
}

function pushSettings() {
  fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings: ST.settings }),
  })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => { if (d && d.ok && d.settings) ST.settings = d.settings; })
    .catch(() => {});
}

function saveSettings(field) {
  SFIELDS.forEach((f) => {
    if (!$(f)) return;
    let v = $(f).value;
    // 手机上粘贴密钥极容易带换行和空格，存之前削掉
    if (f === "base" || f === "key" || f === "model" || f === "wx_asr_base"
        || f === "wx_asr_key" || f === "wx_asr_model") {
      const t = cleanField(v);
      if (t !== v) $(f).value = t;
      v = t;
    }
    // 提炼时间这两格：不管从哪进来，存之前都压回合法范围
    if (f === "wx_digest_hour" || f === "wx_digest_min") {
      v = cleanTimePart(v, f === "wx_digest_hour" ? 23 : 59,
                        f === "wx_digest_hour" ? 22 : 0);
      if ($(f).value !== v) $(f).value = v;
    }
    ST.settings[f] = v;
  });
  SBOOLS.forEach((f) => { if ($(f)) ST.settings[f] = $(f).checked; });
  try { localStorage.setItem(LS_KEY, JSON.stringify(ST.settings)); } catch (e) {}
  clearTimeout(_saveTimer);
  _saveTimer = setTimeout(pushSettings, 500);   // 攒一下再发，别每敲一个键就打服务端
  // 告诉访谈页：配置变了，重开一轮（只认影响访谈的那几项）
  window.dispatchEvent(new CustomEvent("ugnote:settings", { detail: { field: field || "" } }));
}

/* ---------------- 登录 ---------------- */
function showAuth() {
  const m = $("authMask");
  if (!m) return;
  m.hidden = false;
  setTimeout(() => $("authPwd").focus(), 30);
}
function hideAuth() {
  const m = $("authMask");
  if (m) m.hidden = true;
}

async function doLogin() {
  const pwd = $("authPwd").value.trim();
  if (!pwd) return;
  $("authBtn").disabled = true;
  hideBar("authBar");
  try {
    const r = await api("/api/login", "POST", { password: pwd });
    if (!r.ok) throw new Error(r.error || "密码不对");
    hideAuth();
    location.reload();
  } catch (e) {
    showBar("authBar", e.message || "密码不对", "err");
  } finally {
    $("authBtn").disabled = false;
  }
}

/* 时间格子：只收两位数字，离开就算好范围，别让人真塞一串 999999 */
function cleanTimePart(v, max, dflt) {
  const digits = String(v === undefined || v === null ? "" : v).replace(/[^0-9]/g, "");
  if (!digits) return String(dflt);
  let n = parseInt(digits.slice(0, 2), 10);
  if (isNaN(n)) n = dflt;
  if (n > max) n = max;
  return String(n);
}

function bindTimePart(id, max, dflt) {
  const el = $(id);
  if (!el) return;
  el.addEventListener("input", () => {
    // 一个个敲的时候只做清洗，不强行改数，免得打字被打断
    const digits = el.value.replace(/[^0-9]/g, "").slice(0, 2);
    if (digits !== el.value) el.value = digits;
  });
  el.addEventListener("blur", () => {
    el.value = cleanTimePart(el.value, max, dflt);
    saveSettings(id);
  });
}

/* ---------------- 请求 ---------------- */
async function api(path, method, body) {
  const opt = { method: method || "GET" };
  if (body !== undefined) {
    opt.headers = { "Content-Type": "application/json" };
    opt.body = JSON.stringify(body);
  }
  const res = await fetch(path, opt);
  if (res.status === 401) {
    showAuth();
    throw new Error("需要登录");
  }
  return res.json();
}

/* 上游报错常常是一整坨 JSON，挑成人话再给人看 */
function prettyErr(msg) {
  const s = String(msg || "");
  if (/401|Authentication Fails|invalid.*api[\s_-]?key|incorrect api key/i.test(s))
    return "密钥不对或已失效（401）。去平台后台重新复制一条，注意两头别多带空格。";
  if (/402|Insufficient Balance|余额不足/i.test(s))
    return "账户余额不足（402），充点钱再试。";
  if (/429|rate limit|too many requests/i.test(s))
    return "请求太频繁（429），等半分钟再试。";
  if (/404|model.*not.*exist|does not exist/i.test(s))
    return "模型名不对（404）。检查有没有拼错，一般填 deepseek-flash。";
  if (/timeout|timed out|超时|ECONNREFUSED|getaddrinfo|Failed to fetch/i.test(s))
    return "连不上服务器。检查网络，和「API 地址」有没有填错。";
  return s.replace(/\s+/g, " ").replace(/^\s*接口返回\s*\d+：/, "").slice(0, 220);
}

/* 手机上复制密钥常带换行、全角空格、看不见的零宽字符，一律削干净 */
function cleanField(v) {
  return String(v || "").replace(/[\s\u00a0\u200b-\u200d\u2028\u2029\ufeff]+/g, "");
}

async function aiChat(messages, temperature, opts) {
  const useLogs = opts && opts.useLogs !== undefined
    ? !!opts.useLogs : ST.settings.useLogs !== false;
  const r = await api("/api/chat", "POST", {
    base: cleanField($("base").value),
    key: cleanField($("key").value),
    model: cleanField($("model").value),
    useLogs,
    messages,
    temperature: temperature === undefined ? 0.8 : temperature,
  });
  if (!r.ok) throw new Error(prettyErr(r.error || "调用失败"));
  ST.lastLogRefs = r.logRefs || [];
  ST.lastLogTotal = r.logTotal || 0;
  return r.content;
}

/* ---------------- 提示条 ---------------- */
function showBar(id, text, type) {
  const el = $(id);
  if (!el) return;
  el.className = "msgbar show " + (type || "");
  el.textContent = text;
  // 错误/提醒还是浮在上面，6 秒自己收掉，别一直压着消息
  if (type === "err" || type === "warn" || type === "ok") {
    clearTimeout(el._t);
    el._t = setTimeout(() => { if ($(id) === el) el.className = "msgbar"; }, 6000);
  }
}
function hideBar(id) {
  const el = $(id);
  if (el) el.className = "msgbar";
}

function setStatus(on, text) {
  // H5 没有侧栏那颗小圆点，缺了就跳过，别把整段 catch 弄崩
  const dot = $("dot");
  if (dot) dot.className = "dot" + (on ? " on" : "");
  const t = $("statusText");
  if (t) t.textContent = text;
}

/* ---------------- 页签 ---------------- */
function switchTab(name) {
  document.querySelectorAll(".tab").forEach((t) => {
    t.classList.toggle("active", t.dataset.tab === name);
  });
  document.querySelectorAll(".pane").forEach((p) => {
    p.classList.toggle("active", p.id === "tab-" + name);
  });
  if (hooks[name]) hooks[name]();
}

/* ---------------- 时间格式 ---------------- */
function fmtTime(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/* ---------------- Markdown 渲染（够用版） ---------------- */
function esc(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function inlineMd(s) {
  // 先把图片抠出来占位，_assets/ 相对路径换成可访问的 /media/
  const imgs = [];
  s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (m, alt, src) => {
    let u = src.trim();
    if (!/^(data:|https?:|blob:|\/media\/)/i.test(u)) {
      u = "/media/" + u.replace(/^\.?\//, "");
    }
    imgs.push(`<img src="${u}" alt="${esc(alt)}" loading="lazy">`);
    return "\u0000" + (imgs.length - 1) + "\u0000";
  });

  let t = esc(s);
  t = t.replace(/`([^`]+)`/g, "<code>$1</code>");
  t = t.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  t = t.replace(/(?<!\*)\*([^*]+)\*(?!\*)/g, "<em>$1</em>");
  t = t.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  t = t.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank">$1</a>');
  t = t.replace(/\u0000(\d+)\u0000/g, (m, i) => imgs[Number(i)] || "");
  return t;
}

function mdToHtml(md) {
  const lines = (md || "").replace(/\r\n/g, "\n").split("\n");
  const out = [];
  let list = null;
  let i = 0, n = lines.length;

  const closeList = () => {
    if (list) { out.push(`</${list}>`); list = null; }
  };

  while (i < n) {
    const line = lines[i];
    if (!line.trim()) { closeList(); i++; continue; }

    if (line.trim().startsWith("```")) {
      closeList();
      i++;
      const buf = [];
      while (i < n && !lines[i].trim().startsWith("```")) { buf.push(lines[i]); i++; }
      i++;
      out.push("<pre><code>" + esc(buf.join("\n")) + "</code></pre>");
      continue;
    }

    const h = line.match(/^(#{1,6})\s+(.*)$/);
    if (h) {
      closeList();
      const lv = h[1].length;
      out.push(`<h${lv}>${inlineMd(h[2].trim())}</h${lv}>`);
      i++;
      continue;
    }

    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      closeList(); out.push("<hr>"); i++; continue;
    }

    const task = line.match(/^\s*[-*+]\s+\[([ xX])\]\s+(.*)$/);
    const li = line.match(/^\s*[-*+]\s+(.*)$/);
    const oli = line.match(/^\s*(\d+)[.)]\s+(.*)$/);

    if (task || li || oli) {
      const want = oli ? "ol" : "ul";
      if (list !== want) { closeList(); out.push(`<${want}>`); list = want; }
      if (task) {
        const mark = task[1].toLowerCase() === "x" ? "☑" : "☐";
        out.push(`<li>${mark} ${inlineMd(task[2].trim())}</li>`);
      } else if (oli) {
        out.push(`<li>${inlineMd(oli[2].trim())}</li>`);
      } else {
        out.push(`<li>${inlineMd(li[1].trim())}</li>`);
      }
      i++;
      continue;
    }

    closeList();
    const buf = [line.trim()];
    i++;
    while (i < n) {
      const nx = lines[i];
      if (!nx.trim() || /^(#{1,6})\s+/.test(nx) || nx.trim().startsWith("```") ||
          /^\s*[-*+]\s+/.test(nx) || /^\s*\d+[.)]\s+/.test(nx) ||
          /^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(nx)) break;
      buf.push(nx.trim());
      i++;
    }
    out.push("<p>" + inlineMd(buf.join(" ")) + "</p>");
  }
  closeList();
  return out.join("\n");
}

/* ---------------- 全屏（把浏览器上方地址栏收掉） ---------------- */
function fsEl() {
  return document.fullscreenElement || document.webkitFullscreenElement || document.msFullscreenElement || null;
}
function fsSupported() {
  const d = document.documentElement;
  return !!(d.requestFullscreen || d.webkitRequestFullscreen || d.msRequestFullscreen);
}
function isStandalone() {
  return (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
    window.navigator.standalone === true;
}
/* 能不能锁方向：不能锁的浏览器一进全屏就跟着重力乱转，那种就别自动全屏了 */
function canLockOrientation() {
  try {
    return !!(screen.orientation && screen.orientation.lock);
  } catch (e) {
    return false;
  }
}
/* 全屏后把方向拉回竖屏（能锁就锁，锁不上就尽量补几次） */
function lockPortraitNow() {
  try {
    const o = screen.orientation || screen.msOrientation || screen.mozOrientation;
    if (o && o.lock) o.lock("portrait").catch(() => {});
  } catch (e) {}
}
function enterFs() {
  const d = document.documentElement;
  const fn = d.requestFullscreen || d.webkitRequestFullscreen || d.msRequestFullscreen;
  if (!fn) return Promise.resolve(false);
  const lockPortrait = () => {
    // 全屏后别被系统转成横屏：锁竖屏，并且过一会儿再补两次（刚进全屏时锁常被拒）
    lockPortraitNow();
    setTimeout(lockPortraitNow, 260);
    setTimeout(lockPortraitNow, 900);
  };
  try {
    const r = fn.call(d, { navigationUI: "hide" });
    if (r && r.then) {
      return r.then(() => { lockPortrait(); return true; }).catch(() => false);
    }
    lockPortrait();
    return Promise.resolve(true);
  } catch (e) {
    return Promise.resolve(false);
  }
}
function exitFs() {
  const fn = document.exitFullscreen || document.webkitExitFullscreen || document.msExitFullscreen;
  if (!fn) return Promise.resolve(false);
  try {
    const r = fn.call(document);
    if (r && r.then) return r.then(() => true).catch(() => false);
    return Promise.resolve(true);
  } catch (e) {
    return Promise.resolve(false);
  }
}
function syncFsBtn() {
  const b = document.getElementById("btnFs");
  if (!b) return;
  const on = !!fsEl();
  b.classList.toggle("on", on);
  b.title = on ? "退出全屏" : "全屏";
  if (!fsSupported() || isStandalone()) b.style.display = "none";
}
function initFullscreen() {
  const b = document.getElementById("btnFs");
  if (b) {
    b.addEventListener("click", () => {
      if (fsEl()) exitFs();
      else enterFs();
    });
  }
  document.addEventListener("fullscreenchange", syncFsBtn);
  document.addEventListener("webkitfullscreenchange", syncFsBtn);
  // 只在用户自己点了全屏按钮之后才可能横过来，那就一直盯着拉回竖屏
  const keepPortrait = () => { if (fsEl()) lockPortraitNow(); };
  document.addEventListener("fullscreenchange", keepPortrait);
  document.addEventListener("webkitfullscreenchange", keepPortrait);
  if (screen.orientation && screen.orientation.addEventListener) {
    screen.orientation.addEventListener("change", keepPortrait);
  } else {
    window.addEventListener("orientationchange", keepPortrait);
  }
  syncFsBtn();
  // 不再自动全屏：进文章/进编辑都不抢全屏，免得手机跟着重力横过来
}

/* 跳到「设置 · AI 与微信接入」，并滚到 AI 接口那张卡 */
function showCfgPane() {
  switchTab("export");
  document.querySelectorAll(".set-tab").forEach((x) => {
    x.classList.toggle("on", x.dataset.pane === "pane-ai");
  });
  document.querySelectorAll(".set-pane").forEach((p) => {
    p.classList.toggle("active", p.id === "pane-ai");
  });
  const blk = $("aiCfgBlock");
  if (!blk) return;
  // 回到「设置」页顶部：二级页签在，AI 接口卡就在页签正下方
  ["content", "tab-export"].forEach((id) => {
    const e = $(id);
    if (e) e.scrollTop = 0;
  });
  blk.classList.add("flash");
  setTimeout(() => blk.classList.remove("flash"), 1400);
  setTimeout(() => {
    const b = $("base");
    if (b) b.focus({ preventScroll: true });
  }, 320);
}

/* ---------------- 开发者来信 ---------------- */
const LETTERS = {
  l1: {
    to: "致：懒得写日记的你",
    title: "开发者的来信",
    body: [
      "先说明一下：这封信不卖东西，也不推销自己。就想跟你把一件事说清楚——我为什么做这个本子。",
      "起因挺土的：我写不下去日记。",
      "不是没话说。是打开备忘录，光标一闪一闪，脑子跟着就空了。最后憋出两行「今天还行」，保存，关掉，第二天再也没打开过。",
      "可那天的日子并没少过。饭桌上随口说的一句、半夜突然冒出来的念头、跟人吵完架以后没说出口的那半句——这些都是真的活过的痕迹，可当场不记，过后就散干净了，连自己都觉得那天像白过了。",
      "后来想明白了：我缺的不是毅力，是一个不用正襟危坐的地方。",
      "所以这个本子从头到尾只干一件事：接住你的话。你随口说，它替你收着；说得七零八落不打紧，说一半忘了也不打紧，今天说三句、下个月一句不说，都行。等你想看的那天，它已经把这一天、这一阵子，捡成一篇能读的东西了。",
      "不用排版，不用起标题，不用凑够三百字。你只管说，剩下的交给它。它不打卡、不排名，也不问你为什么断了半个月——问了你也未必答得上来，我懂。",
      "要是以后有那么一天，你翻到一个很久没打开的本子，看见自己上个月随口说的一句话，忽然想「原来那天我是这么过来的」——那我写这堆代码就没白写。"
    ]
  }
};

function openLetter(key) {
  const item = LETTERS[key];
  const box = $("modalLetter");
  if (!item || !box) return;
  const to = $("letterTo"), title = $("letterTitle"), body = $("letterBody");
  if (to) to.textContent = item.to;
  if (title) title.textContent = item.title;
  if (body) {
    body.innerHTML = "";
    item.body.forEach((p) => {
      const el = document.createElement("p");
      el.textContent = p;
      body.appendChild(el);
    });
    body.parentNode.scrollTop = 0;
    body.parentNode.parentNode.scrollTop = 0;
  }
  box.classList.add("open");
  const letter = box.querySelector(".letter");
  if (letter) letter.scrollTop = 0;
}

/* ---------------- 初始化 ---------------- */
function initCore() {
  loadSettings();

  initFullscreen();

  document.querySelectorAll(".tab").forEach((t) => {
    t.addEventListener("click", () => switchTab(t.dataset.tab));
  });

  // 弹窗：data-open / data-close / 点背景 / Esc
  document.querySelectorAll("[data-open]").forEach((b) => {
    b.addEventListener("click", () => {
      const m = document.getElementById(b.getAttribute("data-open"));
      if (!m) return;
      m.classList.add("open");
      const body = m.querySelector(".modal-body");
      if (body) body.scrollTop = 0;
    });
  });
  document.querySelectorAll("[data-close]").forEach((b) => {
    b.addEventListener("click", () => {
      const m = document.getElementById(b.getAttribute("data-close"));
      if (m) m.classList.remove("open");
    });
  });
  document.querySelectorAll(".overlay").forEach((o) => {
    o.addEventListener("click", (e) => {
      if (e.target === o) o.classList.remove("open");
    });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    document.querySelectorAll(".overlay.open").forEach((o) => o.classList.remove("open"));
  });

  // 支持与服务里的收款码：缩略是干净方码，点开看带品牌底的原图
  document.addEventListener("click", (e) => {
    const s = e.target && e.target.closest ? e.target.closest(".qr-shot") : null;
    if (!s) return;
    e.preventDefault();
    const full = s.dataset.full || s.currentSrc || s.src;
    if (typeof window.openImgView === "function") window.openImgView(full);
  });

  // 开发者来信：点「读一读」弹信封
  document.querySelectorAll("[data-letter]").forEach((b) => {
    b.addEventListener("click", () => openLetter(b.getAttribute("data-letter")));
  });

  // 设置页的三个二级页签
  document.querySelectorAll(".set-tab").forEach((t) => {
    t.addEventListener("click", () => {
      document.querySelectorAll(".set-tab").forEach((x) => {
        x.classList.toggle("on", x === t);
      });
      document.querySelectorAll(".set-pane").forEach((p) => {
        p.classList.toggle("active", p.id === t.dataset.pane);
      });
      const c = document.querySelector(".content");
      if (c) c.scrollTop = 0;
    });
  });

  // 访谈右上角那颗「接口设置」：不再弹窗，直接跳到设置里 AI 那一栏
  const cfgJump = $("btnCfgJump");
  if (cfgJump) cfgJump.addEventListener("click", () => {
    showCfgPane();
  });

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll(".chip").forEach((c) => c.classList.remove("sel"));
      chip.classList.add("sel");
      $("base").value = chip.dataset.base || "";
      if (chip.dataset.model) $("model").value = chip.dataset.model;
      saveSettings();
    });
  });

  // 语音转写的服务商选项：点一下把接口地址和模型名都填好，只用自己填 Key
  const asrChips = document.querySelectorAll(".achip");
  const asrSel = (base) => {
    asrChips.forEach((c) => c.classList.toggle("sel", (c.dataset.base || "") === (base || "")));
  };
  asrChips.forEach((chip) => {
    chip.addEventListener("click", () => {
      asrChips.forEach((c) => c.classList.remove("sel"));
      chip.classList.add("sel");
      $("wx_asr_base").value = chip.dataset.base || "";
      $("wx_asr_model").value = chip.dataset.model || "";
      saveSettings();
    });
  });
  // 配置反填完之后把当前选中的那颗亮起来
  setTimeout(() => asrSel(($("wx_asr_base") || {}).value || ""), 600);

  SFIELDS.forEach((f) => {
    const el = $(f);
    if (el) el.addEventListener("change", () => saveSettings(f));
  });
  SBOOLS.forEach((f) => {
    const el = $(f);
    if (el) el.addEventListener("change", () => saveSettings(f));
  });
  bindTimePart("wx_digest_hour", 23, 22);
  bindTimePart("wx_digest_min", 59, 0);

  fetch("/api/health").then((r) => {
    if (!r.ok) return;
    setStatus(true, "本地服务正常");
    return r.json().then((d) => {
      // 版本号以服务端为准，别让界面死写一个 1.3 让人以为没更新
      const v = $("sideVer");
      if (v && d && d.version) {
        v.textContent = "版本 v" + d.version + " · 单人本地版";
        if (d.build) v.title = "构建 " + d.build;
      }
    });
  }).catch(() => setStatus(false, "服务未响应"));

  // 输入条：打字时「＋」变「发送」，点「＋」展开工具行
  const cmp = $("composer");
  const ta = $("input");
  if (cmp && ta) {
    const sync = () => {
      const has = !!ta.value.trim();
      cmp.classList.toggle("has-text", has);
      ta.style.height = "auto";                       // 像微信那样跟着字长高
      // border-box 下 height 不含上下边框，少算 2px 就会一直挂着一条竖滚动条
      const need = ta.scrollHeight + 2;
      ta.style.height = Math.min(132, Math.max(40, need)) + "px";
      ta.style.overflowY = need > 132 ? "auto" : "hidden";
    };
    ta.addEventListener("input", sync);
    ta.addEventListener("change", sync);
    // 代码里改 value（发出去之后清空）不会触发 input 事件，得给外面留个口子收回去
    window.syncComposer = sync;
    sync();
    const plus = $("btnPlus");
    if (plus) plus.addEventListener("click", () => {
      cmp.classList.toggle("open");
      if (!cmp.classList.contains("open")) ta.blur();
    });
    // 电脑上默认把工具行摊开，手机上收起来
    if (!document.body.classList.contains("as-h5")) cmp.classList.add("open");

    /* 输入状态监控：键盘弹起来就藏页签、输入条贴底。
       关键是「键盘收起来但焦点还在」也要还原 —— 用可视区高度回落来判断 */
    const isH5 = document.body.classList.contains("as-h5");
    const vv = window.visualViewport;
    let baseH = 0;
    let focusAt = 0;

    const setTyping = (on) => {
      if (!isH5) return;
      document.body.classList.toggle("typing", !!on);
      if (on) {
        const flow = document.querySelector(".chat-flow");
        if (flow) flow.scrollTop = flow.scrollHeight;
      }
    };

    const keyboardUp = () => {
      if (!vv || !baseH) return false;
      return vv.height < baseH - 100;         // 可视区明显变矮 = 键盘在
    };

    const check = () => {
      if (!vv || !baseH) return;
      if (Date.now() - focusAt < 500) return;     // 刚聚焦，键盘还在弹，先别判断
      const typing = document.body.classList.contains("typing");
      if (keyboardUp()) {
        if (!typing) setTyping(true);             // 又点起来了，页签重新收
        return;
      }
      if (typing) setTyping(false);               // 高度回到基线 = 键盘收了
    };

    ta.addEventListener("focus", () => {
      baseH = vv ? vv.height : 0;
      focusAt = Date.now();
      setTyping(true);
    });
    ta.addEventListener("blur", () => {
      // 别立刻还原：手指点「发送」时若先失焦，页签一冒出来输入条就整体下沉，
      // 那一下点击会扑空。留 160ms 让点击走完，期间又聚焦回来就不算失焦
      setTimeout(() => {
        if (document.activeElement !== ta) setTyping(false);
      }, 160);
    });

    if (vv) {
      vv.addEventListener("resize", check);
      vv.addEventListener("scroll", check);
    }
    // 有的输入法收/弹键盘不发事件，兜一下
    setInterval(check, 400);
  }

  $("authBtn").addEventListener("click", doLogin);
  $("authPwd").addEventListener("keydown", (e) => { if (e.key === "Enter") doLogin(); });

  // 有 cookie 就直接进，没有就弹密码
  api("/api/session").then((s) => {
    if (s.authRequired && !s.authed) showAuth();
    else hideAuth();
    // 把认证结果摊出来给 tour.js 看：判定落定之前，别急着弹新手引导
    window.__ugnoteSession = { required: !!(s.authRequired), authed: !!(s.authed) };
    window.__ugnoteAuthSettled = true;
  }).catch(() => {
    showAuth();
    window.__ugnoteSession = { required: true, authed: false };
    window.__ugnoteAuthSettled = true;
  });

  // 页面开着就每 10 分钟跟服务端打个照面，把登录有效期往后推。
  // 这样"多久不用才重输"由设置里的天数说了算，而不是从登录那一刻硬算。
  setInterval(() => {
    if (document.hidden) return;
    fetch("/api/session", { cache: "no-store" }).catch(() => {});
  }, 10 * 60 * 1000);
}

document.addEventListener("DOMContentLoaded", initCore);
