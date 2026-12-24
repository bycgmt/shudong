/* suggest.js —— AI 建议（呼吸灯卡片）+ 待办区 */

ST.suggestions = [];
ST.todos = [];

const SUG_ICON = {
  技能: "tool", 地方: "pin", 纪念: "gift", 健康: "heart", 生活: "leaf", 其他: "star",
};

/* 六枚细线图标，统一一套画法，比 emoji 稳（不同手机字形差太多） */
const SUG_SVG = {
  tool: '<path d="M14.5 4.2a4 4 0 0 1 5.3 5.3l-9.6 9.6-1.9-1.9 9.6-9.6"/><path d="M8.3 15.7l-3.1 3.1a1.9 1.9 0 0 1-2.7-2.7l3.1-3.1"/>',
  pin: '<path d="M12 21s-6.3-5.6-6.3-11a6.3 6.3 0 0 1 12.6 0c0 5.4-6.3 11-6.3 11z"/><circle cx="12" cy="10" r="2.4"/>',
  gift: '<rect x="3.6" y="9.2" width="16.8" height="11.2" rx="1.6"/><path d="M2.6 9.2h18.8M12 9.2v11.2"/><path d="M12 9.2c-1.4-2.6-3-3.9-4.6-3.3-1.4.5-1.5 2.6.4 3.3M12 9.2c1.4-2.6 3-3.9 4.6-3.3 1.4.5 1.5 2.6-.4 3.3"/>',
  heart: '<path d="M3.2 12.4h3.1l2-3.4 2.9 7 2.1-3.6h2.8"/><path d="M12 20.4c-4.6-3-7.4-5.6-7.4-9.1a3.9 3.9 0 0 1 7.4-1.9 3.9 3.9 0 0 1 7.4 1.9c0 3.5-2.8 6.1-7.4 9.1z"/>',
  leaf: '<path d="M20 4.4c.9 8.2-3.6 13.4-9.4 13.4-3.4 0-5.8-2.4-5.8-5.7C4.8 6.4 11.6 3.4 20 4.4z"/><path d="M4.2 20.2c1.6-3.6 4.6-6.4 8.4-8.2"/>',
  star: '<path d="M12 3.4l2.6 5.6 6 .7-4.4 4.2 1.2 6-5.4-3.2-5.4 3.2 1.2-6L3.4 9.7l6-.7z"/>',
};

function sugType(s) {
  const t = (s && s.type) || "";
  // 老数据里 type 一律是「其他」，那就按这句话本身猜一个最贴的
  if (t && t !== "其他" && SUG_ICON[t]) return t;
  const x = ((s && s.text) || "").toLowerCase();
  if (/生日|纪念|礼物|周年|结婚|拍张|拍照|合影|照片/.test(x)) return "纪念";
  if (/公园|去|逛|散步|旅|店|吃|外卖|番禺|广州|路线|景点/.test(x)) return "地方";
  if (/睡|觉|休|熬|体检|运动|走路|起身|走动|健康|减|早睡|喝水/.test(x)) return "健康";
  if (/写|做|学|练|整理|清单|对比|用例|代码|文档|读完|看完|部署/.test(x)) return "技能";
  if (/换水|草缸|猫|浇|晒|打扫|洗|备份|存下|存一份|归档|日记/.test(x)) return "生活";
  return "其他";
}

function sugIcon(kind) {
  const key = SUG_SVG[SUG_ICON[kind]] || SUG_SVG.star;
  const wrap = document.createElement("span");
  wrap.className = "sug-ico ico-" + SUG_ICON[kind];
  const doc = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">' + key + "</svg>";
  wrap.innerHTML = doc;   // 都是写死的常量，没有外部输入
  return wrap;
}

/* ---------------- 建议 ---------------- */
function renderSuggestions() {
  const box = $("sugList");
  const items = ST.suggestions || [];
  $("sugMeta").textContent = items.length ? items.length + " 条" : "";
  box.innerHTML = "";

  if (!items.length) {
    box.innerHTML = '<div class="mem-empty">还没生成。点右上「换一批」，AI 会照着你最近的日志想几件具体的事。</div>';
    return;
  }

  items.forEach((s, i) => {
    const card = document.createElement("div");
    card.className = "sug-card";
    card.style.animationDelay = (i * 0.9) + "s";

    const kind = sugType(s);

    const top = document.createElement("div");
    top.className = "sug-top";
    const ico = sugIcon(kind);
    const type = document.createElement("span");
    type.className = "sug-type";
    type.textContent = kind;
    top.appendChild(ico);
    top.appendChild(type);

    const text = document.createElement("div");
    text.className = "sug-text";
    text.textContent = s.text || "";

    const reason = document.createElement("div");
    reason.className = "sug-reason";
    reason.textContent = s.reason || "";

    const acts = document.createElement("div");
    acts.className = "sug-acts";

    const yes = document.createElement("button");
    yes.className = "tiny";
    yes.textContent = "就这么办";
    yes.addEventListener("click", async () => {
      yes.disabled = true;
      const r = await api("/api/suggestions/" + encodeURIComponent(s.id) + "/accept", "POST", {});
      if (r.ok) {
        ST.suggestions = ST.suggestions.filter((x) => x.id !== s.id);
        renderSuggestions();
        await refreshTodos(true);
        showBar("bar6", "已加进待办：" + (r.todo ? r.todo.text : s.text), "ok");
      } else {
        yes.disabled = false;
        showBar("bar6", "加进待办失败", "err");
      }
    });

    acts.appendChild(yes);
    // 不留「×」了：不想做的直接点右上角「换一批」全换掉

    const body = document.createElement("div");
    body.className = "sug-body";
    body.appendChild(top);
    body.appendChild(text);
    if ((s.reason || "").trim()) body.appendChild(reason);   // 没理由就不留空行
    card.appendChild(body);
    card.appendChild(acts);
    box.appendChild(card);
  });
}

async function refreshSuggestions(render) {
  try {
    const r = await api("/api/suggestions");
    ST.suggestions = r.items || [];
    if (render !== false) renderSuggestions();
  } catch (e) { /* 未登录时忽略 */ }
}

/* 建议放了两天，进页面时让后端在后台换一批；换好了自己回来取 */
let _sugAutoAsked = false;
async function autoRefreshSuggestions() {
  if (_sugAutoAsked) return;
  _sugAutoAsked = true;
  try {
    const r = await api("/api/suggestions/auto", "POST", {});
    if (!r || !r.started) return;
    const box = $("sugList");
    const empty = !(ST.suggestions || []).length;
    if (empty && box) {
      box.innerHTML = '<div class="mem-empty sug-loading">这批放挺久了，AI 正在照着你最近的日志重新想，几十秒…</div>';
    }
    // 后台在跑，隔一会儿回来取一次，取到就停
    let tries = 0;
    const tick = async () => {
      tries += 1;
      await refreshSuggestions(true);
      if (!(ST.suggestions || []).length && tries < 5) setTimeout(tick, 12000);
    };
    setTimeout(tick, 10000);
  } catch (e) { /* 没登录或接口没起来，就算了 */ }
}

async function generateSuggestions() {
  const baseEl = $("base"), keyEl = $("key"), modelEl = $("model");
  const base = baseEl ? baseEl.value.trim() : "";
  const model = modelEl ? modelEl.value.trim() : "";
  if (!base || !model) {
    showBar("bar6", "先在上面填 API 地址、密钥和模型名。", "warn");
    return;
  }
  const btn = $("btnSug");
  btn.disabled = true;
  btn.textContent = "在想…";
  hideBar("bar6");
  // 光按钮变两个字太弱：列表里也占个位，让人知道真在跑（模型一般要十几秒）
  const box = $("sugList");
  const back = box ? box.innerHTML : "";
  if (box) {
    box.innerHTML = '<div class="mem-empty sug-loading">正在照着你最近的日志想几件具体的事，大概十几秒…</div>';
  }
  try {
    const r = await api("/api/suggestions/generate", "POST", {
      base, key: keyEl ? keyEl.value.trim() : "", model,
    });
    if (!r.ok) throw new Error(r.error || "生成失败");
    ST.suggestions = r.items || [];
    renderSuggestions();
    if (!ST.suggestions.length) showBar("bar6", "这次没想出什么，再点一次试试。", "warn");
  } catch (e) {
    // 失败了把原来那批还回去，别把已有建议弄丢
    if (box && !(ST.suggestions || []).length) box.innerHTML = back;
    showBar("bar6", "生成失败：" + e.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "换一批";
  }
}

/* ---------------- 待办 ---------------- */
const TODO_PAGE_SIZE = 15;
let todoPage = 1;
let todoEditId = null;      // 正在就地编辑的那一条
let todoEditDraft = "";

function todoFiltered() {
  const state = $("todoState") ? $("todoState").value : "open";
  const q = ($("todoQ") ? $("todoQ").value : "").trim().toLowerCase();
  return (ST.todos || []).filter((t) => {
    if (state === "open" && t.done) return false;
    if (state === "done" && !t.done) return false;
    if (q) {
      const hay = ((t.text || "") + " " + (t.note || "")).toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function todoRowEl(t) {
  const row = document.createElement("div");
  row.className = "todo-row" + (t.done ? " done" : "");

  const chk = document.createElement("button");
  chk.className = "todo-check";
  chk.textContent = t.done ? "☑" : "☐";
  chk.title = "点一下标记完成";
  chk.addEventListener("click", async () => {
    const r = await api("/api/todos/" + encodeURIComponent(t.id), "PUT", { done: !t.done });
    if (r.ok) await refreshTodos(true);
  });

  const txt = document.createElement("div");
  txt.className = "todo-text";

  if (todoEditId === t.id) {                    // 就地编辑：未完成的才给改
    const inp = document.createElement("input");
    inp.className = "todo-edit";
    inp.value = todoEditDraft;
    let settled = false;          // 回车和失焦会连着触发，只认第一次
    const commit = async (save) => {
      if (settled) return;
      settled = true;
      const val = inp.value.trim();
      todoEditId = null;
      if (save && val && val !== t.text) {
        const r = await api("/api/todos/" + encodeURIComponent(t.id), "PUT", { text: val });
        if (!r.ok) { showBar("bar6", "改失败：" + (r.error || ""), "err"); refreshTodos(true); return; }
        await refreshTodos(true);
        showBar("bar6", "已改成：" + val, "ok");
        return;
      }
      renderTodos();
    };
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); commit(true); }
      if (e.key === "Escape") { e.preventDefault(); commit(false); }
    });
    inp.addEventListener("blur", () => commit(true));
    txt.appendChild(inp);
    setTimeout(() => { inp.focus(); inp.select(); }, 0);
  } else {
    const shown = document.createElement("div");
    shown.className = "todo-shown";
    shown.textContent = t.text || "";
    if (!t.done) {
      shown.title = "点一下改内容";
      shown.addEventListener("click", () => {
        todoEditId = t.id;
        todoEditDraft = t.text || "";
        renderTodos();
      });
    } else {
      shown.style.cursor = "default";
    }
    txt.appendChild(shown);
    if (t.note) {
      const note = document.createElement("div");
      note.className = "todo-note";
      note.textContent = t.note;
      txt.appendChild(note);
    }
  }

  const del = document.createElement("button");
  del.className = "ghost tiny mem-x";
  del.textContent = "×";
  del.title = "删掉这条";
  del.addEventListener("click", async () => {
    if (!confirm("删掉这条待办？\n「" + (t.text || "") + "」")) return;
    await api("/api/todos/" + encodeURIComponent(t.id), "DELETE");
    ST.todos = ST.todos.filter((x) => x.id !== t.id);
    if (todoEditId === t.id) todoEditId = null;
    renderTodos();
  });

  row.appendChild(chk);
  row.appendChild(txt);
  row.appendChild(del);
  return row;
}

function renderTodos() {
  const box = $("todoList");
  const items = ST.todos || [];
  const open = items.filter((t) => !t.done).length;
  const view = todoFiltered();
  $("todoMeta").textContent = items.length
    ? `${open} 件没做 / 共 ${items.length} 件` : "";
  box.innerHTML = "";

  if (!items.length) {
    box.innerHTML = '<div class="mem-empty-row">还没有待办。上面勾一条建议，或者自己加。</div>';
    $("todoPager").hidden = true;
    return;
  }
  if (!view.length) {
    box.innerHTML = '<div class="mem-empty-row">没有符合条件的待办。换个关键词或状态看看。</div>';
    $("todoPager").hidden = true;
    return;
  }

  const pages = Math.max(1, Math.ceil(view.length / TODO_PAGE_SIZE));
  if (todoPage > pages) todoPage = pages;
  if (todoPage < 1) todoPage = 1;
  const start = (todoPage - 1) * TODO_PAGE_SIZE;
  view.slice(start, start + TODO_PAGE_SIZE).forEach((t) => box.appendChild(todoRowEl(t)));

  const pager = $("todoPager");
  pager.hidden = pages <= 1;
  if (pages > 1) {
    $("todoPageInfo").textContent =
      `${todoPage} / ${pages} 页 · 共 ${view.length} 条` +
      (view.length !== items.length ? `（库里共 ${items.length} 条）` : "");
    $("todoPrev").disabled = todoPage <= 1;
    $("todoNext").disabled = todoPage >= pages;
  }
}

async function refreshTodos(render) {
  try {
    const r = await api("/api/todos");
    ST.todos = r.items || [];
    if (render !== false) renderTodos();
  } catch (e) { /* 未登录时忽略 */ }
}

/* 待办卡底部那行提示兼差报错：加上了/没加上，就在眼皮底下说一声 */
let _todoTipTimer = null;
function tipTodo(msg, type) {
  const el = $("todoTip");
  if (!el) return;
  if (el.dataset.orig === undefined) el.dataset.orig = el.textContent;
  el.textContent = msg;
  el.style.color = type === "err" ? "var(--err)" : type === "ok" ? "var(--brown-deep)" : "var(--ink-2)";
  clearTimeout(_todoTipTimer);
  _todoTipTimer = setTimeout(() => {
    el.textContent = el.dataset.orig || "";
    el.style.color = "";
  }, 3200);
}

async function addTodo() {
  const el = $("todoText");
  const text = el.value.trim();
  if (!text) { tipTodo("写点什么再加。", "warn"); return; }
  const r = await api("/api/todos", "POST", { text });
  if (!r.ok) {
    tipTodo("没加上：" + (r.error || "接口没响应"), "err");
    await refreshTodos(true);
    return;
  }
  el.value = "";
  await refreshTodos(true);
  tipTodo("加上了。点一下文字就能改。", "ok");
}

/* ---------------- 绑定 ---------------- */
function initSuggest() {
  $("btnSug").addEventListener("click", generateSuggestions);
  $("btnTodoAdd").addEventListener("click", addTodo);
  $("todoText").addEventListener("keydown", (e) => { if (e.key === "Enter") addTodo(); });
  $("todoState").addEventListener("change", () => { todoPage = 1; renderTodos(); });
  $("todoQ").addEventListener("input", () => { todoPage = 1; renderTodos(); });
  $("todoPrev").addEventListener("click", () => { todoPage -= 1; renderTodos(); });
  $("todoNext").addEventListener("click", () => { todoPage += 1; renderTodos(); });
  // 每次切到「建议 · 待办」都拉一次最新数据再渲染
  hooks.plan = () => { refreshSuggestions(); refreshTodos(); autoRefreshSuggestions(); };
  refreshSuggestions();
  refreshTodos();
  autoRefreshSuggestions();
}

document.addEventListener("DOMContentLoaded", initSuggest);
