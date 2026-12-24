/* memory.js —— 记忆星图：自动记忆的展示、清单、增删改 */

const CAT_ICON = {
  身份: "🧬", 工作: "💼", 健康: "❤️", 习惯: "🔁", 偏好: "🍜",
  关系: "👥", 目标: "🎯", 资产: "💰", 其他: "📌",
};
const CAT_COLOR = {
  身份: "#a78bfa", 工作: "#60a5fa", 健康: "#f87171", 习惯: "#34d399", 偏好: "#fbbf24",
  关系: "#f472b6", 目标: "#facc15", 资产: "#22d3ee", 其他: "#94a3b8",
};
/* 落叶图：本地资源包 static/leaves/，不依赖外网 */
const CAT_LEAF = {
  身份: "identity", 工作: "work", 健康: "health", 习惯: "habit", 偏好: "prefer",
  关系: "relate", 目标: "goal", 资产: "asset", 其他: "other",
};
function memLeaf(m) {
  const k = CAT_LEAF[m.category] || "other";
  return "/static/leaves/" + k + ".png";
}

/* 关键词决定的图标：让每条记忆点的图标不一样 */
const ICON_RULES = [
  [/nas|群晖|绿联|docker|容器|服务器|软路由|pt站|下载|emby|影视库/i, "🖥️"],
  [/猫|宠物|铲屎/i, "🐱"],
  [/草缸|鱼缸|水草|养鱼/i, "🐠"],
  [/脂肪肝|尿酸|结石|痛风|体检|指标|背|痤疮/i, "🩺"],
  [/减脂|体重|健身|减肥|体脂/i, "⚖️"],
  [/老婆|妻子|邓邓|结婚|领证|老公/i, "💍"],
  [/广州|番禺|东莞|郑州|住|搬家/i, "📍"],
  [/欠薪|公司|老板|上班|工资/i, "🏢"],
  [/前端|后端|代码|开发|vue|java|数据库|程序|脚本|接口/i, "💻"],
  [/游戏|gta|怪物猎人|steam|手柄|ps5|switch/i, "🎮"],
  [/桌游|3d打印|开店|生意|副业|temu|创业|淘宝/i, "🎲"],
  [/长隆|旅游|年卡|出片|拍照/i, "🎡"],
  [/预算|存款|收入|花钱|理财|房贷/i, "💰"],
  [/目标|打算|计划|准备|想学|想买/i, "🎯"],
  [/熬夜|作息|失眠|晚睡|早起/i, "🌙"],
  [/吃|餐|饮食|口味|做饭|奶茶/i, "🍜"],
  [/喝|酒|咖啡|茶/i, "☕"],
  [/车|开车|驾照|打车|地铁|高铁|飞机|航班/i, "🚗"],
];

function memIcon(m) {
  const text = m.text || "";
  for (const [re, ic] of ICON_RULES) {
    if (re.test(text)) return ic;
  }
  return CAT_ICON[m.category] || "📌";
}

function memColor(m) {
  return CAT_COLOR[m.category] || CAT_COLOR["其他"];
}

/* 位置由 id 稳定哈希决定；留出边距，叶子别被星图边缘切半片 */
function hashPos(id) {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  const x = 15 + (h % 700) / 10;
  const y = 14 + ((Math.floor(h / 256) % 720) + 720) % 720 / 10;
  const delay = -((Math.floor(h / 16) % 120)) / 10;
  return { x, y, delay, seed: h };
}

/* 叶子各自歪一点：把 -30°~30° 按顺序均匀铺开，每片再用哈希抖一下。
   这样几十片叶子也不会挤在同一个角度，看着像地上散落的一堆 */
function mixStr(s) {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = (h * 16777619) >>> 0;
  }
  return h >>> 0;
}

function leafAngleAt(i, n, seed) {
  if (n <= 1) return -6;
  const jitter = (seed % 1000) / 1000 - 0.5;   // -0.5 ~ 0.5
  const t = (i + 0.5 + jitter) / n;            // 0 ~ 1
  const a = -30 + 60 * t;
  return Math.round(Math.max(-34, Math.min(34, a)) * 10) / 10;
}

let editingId = null;
let memFilter = "全部";
let knownIds = null;

/* ---------------- 星图 ---------------- */
function renderStars() {
  const field = $("starfield");
  field.querySelectorAll(".mem-dot, .bg-leaf").forEach((d) => d.remove());
  const items = ST.memories || [];

  /* 底色层的淡落叶：纯装饰，让空场子也有落叶铺地的感觉 */
  const bgCats = ["identity", "work", "health", "habit", "prefer", "relate", "goal", "asset", "other"];
  const bgSpots = [[38, 14], [52, 20], [62, 34], [30, 30], [78, 24], [14, 24], [48, 52], [20, 62], [80, 58], [36, 58]];
  bgSpots.forEach((s, i) => {
    const el = document.createElement("div");
    el.className = "bg-leaf";
    el.style.left = s[0] + "%";
    el.style.top = s[1] + "%";
    el.style.width = (28 + (i % 3) * 6) + "px";
    el.style.transform = "translate(-50%,-50%) rotate(" + leafAngleAt(i, bgSpots.length, i * 7919 + 137) + "deg)";
    const img = document.createElement("img");
    img.src = "/static/leaves/" + bgCats[i % bgCats.length] + ".png";
    img.alt = "";
    el.appendChild(img);
    field.appendChild(el);
  });

  $("memCount").textContent = items.length
    ? `共 ${items.length} 片叶子 · 越亮 = 记得越牢，越久越暗`
    : "";

  if (!items.length) {
    if (!$("memEmpty")) {
      const e = document.createElement("div");
      e.className = "mem-empty";
      e.id = "memEmpty";
      e.textContent = "还没有落叶。聊几轮，AI 会自动把关于你的事记在这里。";
      field.appendChild(e);
    }
    return;
  }
  const empty = $("memEmpty");
  if (empty) empty.remove();

  const scores = items.map((m) => m.score || 1);
  const maxScore = Math.max(...scores, 1);

  /* 摆位时把已经放下的叶子记下来，离得太近就换个地方，免得叠在一起数不清 */
  const placed = [];
  const fw = field.clientWidth || 900;
  const fh = field.clientHeight || 560;
  function placeFor(p, size) {
    let x = p.x, y = p.y;
    for (let k = 0; k < 24; k++) {
      let ok = true;
      for (let i = 0; i < placed.length; i++) {
        const q = placed[i];
        const dx = (x - q.x) / 100 * fw;
        const dy = (y - q.y) / 100 * fh;
        const need = (size + q.size) / 2 * 0.92;
        if (dx * dx + dy * dy < need * need) { ok = false; break; }
      }
      if (ok) break;
      const h = (p.seed || 0) + k * 53;
      x = 16 + ((h % 680) / 10);
      y = 15 + (((Math.floor(h / 32) % 700) + 700) % 700) / 10;
    }
    placed.push({ x: x, y: y, size: size });
    return { x: x, y: y };
  }

  items.forEach((m, i) => {
    const p = hashPos(m.id || m.text || "");
    const ratio = Math.max(0.35, Math.min(1, (m.score || 1) / maxScore));
    const size = 46 + Math.round(ratio * 22);   // 46 ~ 68px
    const at = placeFor(p, size);

    const dot = document.createElement("div");
    dot.className = "mem-dot" + (m._new ? " new" : "");
    dot.style.setProperty("--c", memColor(m));
    dot.style.left = at.x + "%";
    dot.style.top = at.y + "%";
    dot.style.fontSize = size + "px";
    dot.style.opacity = 0.78 + ratio * 0.22;
    dot.style.animationDelay = p.delay + "s";
    // 叶子品种对应分类，鼠标停一下能看出这片是哪类
    dot.title = (m.category || "其他") + " · " + m.text;

    const emo = document.createElement("img");
    emo.className = "leaf-img";
    emo.alt = "";
    emo.src = memLeaf(m);
    emo.style.setProperty("--rot", leafAngleAt(i, items.length, mixStr((m.id || "") + "|" + (m.text || ""))) + "deg");
    dot.appendChild(emo);

    const label = document.createElement("span");
    label.className = "label" + (at.y < 40 ? " below" : "");
    label.textContent = (CAT_ICON[m.category] || "") + " " + m.text;
    dot.appendChild(label);

    dot.addEventListener("click", () => memoryTap(m));
    field.appendChild(dot);
    if (m._new) delete m._new;
  });
}

/* ---------------- 清单 ---------------- */
function renderList() {
  const box = $("memList");
  const all = ST.memories || [];
  if (!all.length) {
    box.innerHTML = '<div class="mem-empty-row">聊几轮之后，这里会按分类列出关于你的记忆叶子。</div>';
    renderChips([]);
    return;
  }

  // 分类筛选片
  const cats = [];
  all.forEach((m) => { if (!cats.includes(m.category)) cats.push(m.category); });
  renderChips(cats);

  const q = ($("memSearch").value || "").trim().toLowerCase();
  let items = all.filter((m) => {
    if (memFilter !== "全部" && m.category !== memFilter) return false;
    if (q && !(m.text || "").toLowerCase().includes(q)) return false;
    return true;
  });

  const sort = $("memSort").value;
  items = items.sort((a, b) => {
    if (sort === "new") return (b.updatedAt || 0) - (a.updatedAt || 0);
    if (sort === "cat") return (a.category || "").localeCompare(b.category || "");
    return (b.score || 0) - (a.score || 0);
  });

  box.innerHTML = "";
  if (!items.length) {
    box.innerHTML = '<div class="mem-empty-row">没有匹配的记忆叶子。</div>';
    return;
  }

  items.forEach((m) => {
    const row = document.createElement("div");
    row.className = "mem-row" + (m._new ? " new" : "");

    const icon = document.createElement("div");
    icon.className = "mic";
    icon.style.setProperty("--c", memColor(m));
    icon.textContent = memIcon(m);

    const body = document.createElement("div");
    body.className = "mtxt";
    const head = document.createElement("div");
    head.className = "mtext";
    head.textContent = m.text;
    const meta = document.createElement("div");
    meta.className = "mmeta";
    const cat = document.createElement("span");
    cat.className = "tag";
    cat.style.color = memColor(m);
    cat.textContent = (CAT_ICON[m.category] || "") + " " + (m.category || "其他");
    const isLong = (m.term || "short") === "long";
    let lng = null;
    if (isLong) {
      lng = document.createElement("span");
      lng.className = "tag term-long";
      lng.textContent = "🔒 长期";
      lng.title = "长期记忆：不会随时间长变暗，永远带着";
    }
    const age = document.createElement("span");
    age.textContent = m.ageDays > 0 ? `· ${m.ageDays} 天前` : "· 今天";
    const w = document.createElement("span");
    w.className = "weight";
    w.textContent = "· " + "★".repeat(Math.min(5, m.weight || 1));
    w.title = "被反复提到的次数越多，星越亮、存活越久";
    meta.appendChild(cat);
    if (lng) meta.appendChild(lng);
    meta.appendChild(age);
    meta.appendChild(w);
    body.appendChild(head);
    body.appendChild(meta);

    const lock = document.createElement("button");
    lock.className = "ghost tiny mem-lock" + (isLong ? " on" : "");
    lock.textContent = isLong ? "🔒" : "🔓";
    lock.title = isLong
      ? "已锁为长期：不衰减、永远带着（点一下解锁）"
      : "点一下锁为长期：永不衰减（只给生日、纪念日、亲属关系这类用）";
    lock.addEventListener("click", async (e) => {
      e.stopPropagation();
      const to = isLong ? "short" : "long";
      const r = await api("/api/memories/" + encodeURIComponent(m.id), "PUT", { term: to });
      if (!r.ok) { alert("操作失败：" + (r.error || "")); return; }
      await refreshMemories(true);
      showBar("bar2", to === "long"
        ? "已锁为长期，这条不会再随时间变暗。"
        : "已解锁，这条会按时间慢慢变暗。", "ok");
    });

    const del = document.createElement("button");
    del.className = "ghost tiny mem-x";
    del.textContent = "×";
    del.title = "删除这条记忆";
    del.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("删除这条记忆？\n\n" + m.text)) return;
      await api("/api/memories/" + encodeURIComponent(m.id), "DELETE");
      ST.memories = ST.memories.filter((x) => x.id !== m.id);
      if (editingId === m.id) closePanel();
      renderStars();
      renderList();
    });

    row.dataset.mid = m.id;
    row.appendChild(icon);
    row.appendChild(body);
    row.appendChild(lock);
    row.appendChild(del);
    row.addEventListener("click", () => memoryTap(m));
    box.appendChild(row);
  });
}

function renderChips(cats) {
  const box = $("memChips");
  box.innerHTML = "";
  const all = ["全部"].concat(cats);
  all.forEach((c) => {
    const b = document.createElement("span");
    b.className = "mchip" + (memFilter === c ? " on" : "");
    b.textContent = c === "全部" ? "全部" : (CAT_ICON[c] || "") + " " + c;
    b.onclick = () => { memFilter = c; renderList(); };
    box.appendChild(b);
  });
}

/* ---------------- 详情面板 ---------------- */
let currentMem = null;
let peekId = null;          // 手机上已经用轻提示点开过的，是哪一条
let memMaskEl = null;
let memToastEl = null;
let toastTimer = null;

/* 模态遮罩：弹出编辑框时后面压灰，点一下空白就关 */
function memMask() {
  if (!memMaskEl) {
    memMaskEl = document.createElement("div");
    memMaskEl.className = "mem-mask";
    memMaskEl.hidden = true;
    memMaskEl.addEventListener("click", closePanel);
    document.body.appendChild(memMaskEl);
  }
  return memMaskEl;
}

/* 手机上一次点：只飘一条小提示，什么也不弹 */
function memToast(m) {
  if (!memToastEl) {
    memToastEl = document.createElement("div");
    memToastEl.className = "mem-toast";
    memToastEl.hidden = true;
    document.body.appendChild(memToastEl);
  }
  memToastEl.innerHTML = "";
  const txt = document.createElement("div");
  txt.className = "mem-toast-text";
  txt.textContent = m.text || "";
  const cat = document.createElement("div");
  cat.className = "mem-toast-cat";
  cat.textContent = (CAT_ICON[m.category] || "") + " " + (m.category || "其他") +
    ((m.term === "long") ? " · 长期" : "") + "　·　再点一次可编辑";
  memToastEl.appendChild(txt);
  memToastEl.appendChild(cat);
  memToastEl.hidden = false;
  memToastEl.classList.remove("out");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    memToastEl.classList.add("out");
    toastTimer = setTimeout(() => { memToastEl.hidden = true; }, 260);
  }, 2600);
}

function openMemory(m) {
  editingId = m.id;
  currentMem = m;
  if (memToastEl) { memToastEl.hidden = true; memToastEl.classList.add("out"); }
  $("memEdit").value = m.text || "";
  $("memEditCat").value = m.category || "其他";
  if ($("memEditTerm")) $("memEditTerm").value = (m.term === "long") ? "long" : "short";
  const termTxt = (m.term === "long") ? "🔒 长期（不衰减）" : "⏳ 短期（会衰减）";
  $("memMeta").textContent =
    `${memIcon(m)} ${termTxt} · 亮度 ${(m.score || 1).toFixed(2)} · 权重 ${m.weight || 1} · ${m.ageDays || 0} 天前更新 · 来源：${m.source || "手动"}`;
  memMask().hidden = false;
  $("memPanel").hidden = false;
  document.body.classList.add("mem-open");
  setTimeout(() => $("memEdit").focus(), 0);
}

function closePanel() {
  $("memPanel").hidden = true;
  memMask().hidden = true;
  document.body.classList.remove("mem-open");
  editingId = null;
  currentMem = null;
}

/* PC：点一下就该进编辑；手机：第一下只飘提示，再点同一条才进编辑 */
function memoryTap(m) {
  const isH5 = document.body.classList.contains("as-h5");
  if (!isH5) { peekId = null; openMemory(m); return; }
  if (peekId === m.id) { peekId = null; openMemory(m); return; }
  peekId = m.id;
  memToast(m);
}

/* PC：鼠标悬停，在旁边浮一张小纸条显示全文，不挡视线也不用点 */
let memTipEl = null;
function showMemTip(m, ev) {
  if (!memTipEl) {
    memTipEl = document.createElement("div");
    memTipEl.className = "mem-tip";
    document.body.appendChild(memTipEl);
  }
  const cat = m.category ? (CAT_ICON[m.category] || "") + " " + m.category : "";
  memTipEl.innerHTML = "";
  const t = document.createElement("div");
  t.className = "mem-tip-text";
  t.textContent = m.text || "";
  const c = document.createElement("div");
  c.className = "mem-tip-cat";
  c.textContent = cat + (m.term === "long" ? " · 长期" : "");
  memTipEl.appendChild(t);
  memTipEl.appendChild(c);
  memTipEl.hidden = false;
  const pad = 14;
  const w = memTipEl.offsetWidth;
  const h = memTipEl.offsetHeight;
  let x = ev.clientX + pad;
  let y = ev.clientY + pad;
  if (x + w > window.innerWidth - 10) x = ev.clientX - w - pad;
  if (y + h > window.innerHeight - 10) y = ev.clientY - h - pad;
  memTipEl.style.left = Math.max(8, x) + "px";
  memTipEl.style.top = Math.max(8, y) + "px";
}
function hideMemTip() { if (memTipEl) memTipEl.hidden = true; }

function initMemTip() {
  if (document.body.classList.contains("as-h5")) return;
  document.addEventListener("pointermove", (ev) => {
    const node = ev.target && ev.target.closest ? ev.target.closest(".mem-row") : null;
    if (!node || !node.dataset.mid) { hideMemTip(); return; }
    const m = (ST.memories || []).find((x) => x.id === node.dataset.mid);
    if (!m) { hideMemTip(); return; }
    showMemTip(m, ev);
  });
  document.addEventListener("pointerleave", hideMemTip);
  window.addEventListener("scroll", hideMemTip, true);
}

/* ---------------- 数据 ---------------- */
async function refreshMemories(render) {
  try {
    const r = await api("/api/memories");
    const items = r.items || [];
    if (knownIds) {
      items.forEach((m) => { if (!knownIds.has(m.id)) m._new = true; });
    }
    knownIds = new Set(items.map((m) => m.id));
    ST.memories = items;
    if (render !== false) { renderStars(); renderList(); }
  } catch (e) {
    if (e && e.message === "需要登录") return;    // 登录框已经弹出来了，别再喊一嗓子
    showBar("bar2", "读取记忆失败：" + e.message, "err");
  }
}

async function addMemory() {
  const text = $("memText").value.trim();
  if (!text) return;
  const term = ($("memLong") && $("memLong").checked) ? "long" : "short";
  const r = await api("/api/memories", "POST", { text, category: $("memCat").value, term });
  if (!r.ok) { alert("添加失败：" + r.error); return; }
  $("memText").value = "";
  if ($("memLong")) $("memLong").checked = false;
  await refreshMemories(true);
  if (r.item && r.item.repeated) showBar("bar2", "这条已经记过，已经续命加权。", "ok");
}

async function saveMemory() {
  if (!editingId) return;
  const r = await api("/api/memories/" + encodeURIComponent(editingId), "PUT", {
    text: $("memEdit").value.trim(),
    category: $("memEditCat").value,
    term: ($("memEditTerm") && $("memEditTerm").value) || "short",
  });
  if (!r.ok) { alert("保存失败：" + r.error); return; }
  closePanel();
  await refreshMemories(true);
}

/* 取消编辑：把改动丢掉，回到只读 */
function cancelEdit() {
  closePanel();
}

async function deleteMemory() {
  if (!editingId) return;
  if (!confirm("删除这条记忆？删了就没了。")) return;
  await api("/api/memories/" + encodeURIComponent(editingId), "DELETE");
  closePanel();
  await refreshMemories(true);
}

/* ---------------- 绑定 ---------------- */
function initMemory() {
  $("btnMemAdd").addEventListener("click", addMemory);
  $("memText").addEventListener("keydown", (e) => { if (e.key === "Enter") addMemory(); });
  $("memSave").addEventListener("click", saveMemory);
  $("memDel").addEventListener("click", deleteMemory);
  $("memClose").addEventListener("click", closePanel);
  $("btnMemExtract").addEventListener("click", () => {
    if (typeof extractMemories === "function") extractMemories(false, true);
  });
  $("memSearch").addEventListener("input", renderList);
  $("memSort").addEventListener("change", renderList);
  $("btnMemUnlock").addEventListener("click", async () => {
    const longs = (ST.memories || []).filter((m) => (m.term || "short") === "long").length;
    if (!longs) { showBar("bar2", "现在没有锁着长期的记忆。", "warn"); return; }
    if (!confirm(`把 ${longs} 条锁着长期的记忆全部改回短期？\n\n改完之后它们会按时间慢慢变暗，久了自动归档。\n（想重新锁某一条，在清单里点它的锁图标就行）`)) return;
    const r = await api("/api/memories/unlock-all", "POST", {});
    if (!r.ok) { alert("操作失败：" + (r.error || "")); return; }
    await refreshMemories(true);
    showBar("bar2", `已解锁 ${r.unlocked} 条，现在它们会随时间变暗了。`, "ok");
  });

  hooks.memory = () => { refreshMemories(true); };
  initMemTip();
  refreshMemories(false);
}

document.addEventListener("DOMContentLoaded", initMemory);
