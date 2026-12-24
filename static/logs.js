/* logs.js —— 日志库：目录、阅读、编辑、删除 */

/* 旧日志的标题里自带日期，列表下面又显示日期，会重复一遍，这里去掉 */
function cleanLogTitle(title) {
  const t = (title || "").trim();
  const m = t.match(/^\d{4}-\d{2}-\d{2}\s*(周[一二三四五六日]|星期[一二三四五六日])?\s*[：:]?\s*/);
  const rest = m ? t.slice(m[0].length).trim() : t;
  return rest || t;
}

function dayLabel(it) {
  const day = it.day || "";
  if (!day) return fmtTime(it.updatedAt || it.createdAt);
  return it.approx ? "约 " + day : day;
}

/* 标题在库里是「YYYY-MM-DD 短概括」，编辑框只让用户看到概括部分，存的时候再把日期补回去 */
function fullLogTitle(inputTitle, day) {
  const t = (inputTitle || "").trim();
  if (!t) return "";
  if (/^\d{4}-\d{2}-\d{2}/.test(t)) return t;
  const d = (day || "").slice(0, 10);
  return d ? d + " " + t : t;
}

const LOG_PAGE_SIZE = 20;
let logPage = 1;

function logFiltered() {
  const q = ($("logSearch").value || "").trim();
  return !!(q || ($("logFrom").value || "") || ($("logTo").value || ""));
}

function viewLogs() { return ST.logView || ST.logs || []; }

/* 给列表每个条目加勾选（管理模式下） */
let logManage = false;
const logSel = new Set();

function updateSelCount() {
  if ($("logSelCount")) {
    $("logSelCount").textContent = logSel.size ? `已选 ${logSel.size} 篇` : "没选";
  }
  const btn = $("btnLogSelAll");
  if (!btn) return;
  const items = viewLogs();
  const all = items.length > 0 && items.every((it) => logSel.has(it.id));
  btn.textContent = all ? "取消全选" : (items.length ? `全选 ${items.length} 篇` : "全选");
  btn.classList.toggle("on", all);
}

/* 全选当前这批（搜索时选中的是搜出来的全部，不只是一页） */
function toggleSelAllLogs() {
  const items = viewLogs();
  if (!items.length) return;
  const all = items.every((it) => logSel.has(it.id));
  if (all) logSel.clear();
  else items.forEach((it) => logSel.add(it.id));
  renderLogList();
  updateSelCount();
}

function setLogManage(on) {
  logManage = on;
  if (!on) logSel.clear();
  if ($("btnLogManage")) {
    $("btnLogManage").textContent = on ? "取消" : "管理";
    $("btnLogManage").classList.toggle("on", on);
  }
  if ($("logManageBar")) $("logManageBar").hidden = !on;
  renderLogList();
  updateSelCount();
}

function renderLogList() {
  const box = $("logList");
  box.innerHTML = "";
  const all = ST.logs || [];
  const items = viewLogs();
  const on = logFiltered();
  $("logCount").textContent = on ? `${items.length} 篇（库里共 ${all.length} 篇）` : `${all.length} 篇`;

  if (!items.length) {
    box.innerHTML = on
      ? '<div class="hint">没有匹配的日志。换个词，或者点「清空」。</div>'
      : '<div class="hint">还没有日志。访谈后点「存进日志库」。</div>';
    if ($("logPager")) $("logPager").hidden = true;
    return;
  }

  const pages = Math.max(1, Math.ceil(items.length / LOG_PAGE_SIZE));
  if (logPage > pages) logPage = pages;
  if (logPage < 1) logPage = 1;
  const start = (logPage - 1) * LOG_PAGE_SIZE;
  const slice = items.slice(start, start + LOG_PAGE_SIZE);

  slice.forEach((it) => {
    const row = document.createElement("div");
    row.className = "log-item" + (ST.currentLog === it.id ? " sel" : "");
    if (logManage) {
      row.classList.add("managing");
      if (logSel.has(it.id)) row.classList.add("picked");
      const chk = document.createElement("span");
      chk.className = "log-check";
      row.appendChild(chk);
    }
    row.dataset.id = it.id;
    const snip = it.snippet
      ? `<div class="sn">${escapeHtml(it.snippet)}</div>`
      : "";
    const main = document.createElement("div");
    main.className = "li-main";
    main.innerHTML = `<div class="t">${escapeHtml(cleanLogTitle(it.title || it.id))}</div>
      <div class="d">${dayLabel(it)}</div>${snip}`;
    row.appendChild(main);
    row.addEventListener("click", () => {
      if (logManage) {
        if (logSel.has(it.id)) logSel.delete(it.id);
        else logSel.add(it.id);
        row.classList.toggle("picked", logSel.has(it.id));
        updateSelCount();
        return;
      }
      openLog(it.id);
    });
    box.appendChild(row);
  });

  // 分页：只有超过一页才出现
  const pager = $("logPager");
  if (!pager) return;
  pager.hidden = pages <= 1;
  if (pages > 1) {
    $("logPageInfo").textContent = `${logPage} / ${pages} 页 · 共 ${items.length} 篇`;
    $("logPrev").disabled = logPage <= 1;
    $("logNext").disabled = logPage >= pages;
  }
}

function escapeHtml(s) {
  return (s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

async function refreshLogs(render) {
  try {
    const r = await api("/api/logs");
    ST.logs = r.items || [];
    if (logFiltered()) {
      // 正在搜索/筛选：列表是服务端筛出来的那一批，库里变了必须重跑一遍，
      // 不然刚删掉的那几篇还留在屏幕上，看着像没删成功
      await runLogSearch(false, render === false);
      return;
    }
    // 没在搜索时，展示列表跟着全量走
    ST.logView = null;
    if (render !== false) renderLogList();
  } catch (e) {
    showBar("bar5", "读取日志失败：" + e.message, "err");
  }
}

/* 关键词 + 时间范围：交给服务端搜（正文也在里面），结果回来前端分页 */
async function runLogSearch(resetPage, quiet) {
  const q = ($("logSearch").value || "").trim();
  const from = $("logFrom").value || "";
  const to = $("logTo").value || "";
  if (!q && !from && !to) {
    ST.logView = null;
    if (resetPage !== false) logPage = 1;
    if (!quiet) renderLogList();
    return;
  }
  const qs = new URLSearchParams();
  if (q) qs.set("q", q);
  if (from) qs.set("from", from);
  if (to) qs.set("to", to);
  try {
    const r = await api("/api/logs?" + qs.toString());
    ST.logView = r.items || [];
    if (resetPage !== false) logPage = 1;
    if (!quiet) renderLogList();
  } catch (e) {
    showBar("bar5", "搜索失败：" + e.message, "err");
  }
}

function ymdLocal(d) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function quickRange(chip) {
  const now = new Date();
  const today = ymdLocal(now);
  if (chip.dataset.days) {
    const d = new Date(now.getTime() - Number(chip.dataset.days) * 86400000);
    return [ymdLocal(d), today];
  }
  if (chip.dataset.month) {
    return [ymdLocal(new Date(now.getFullYear(), now.getMonth(), 1)), today];
  }
  if (chip.dataset.year) {
    return [ymdLocal(new Date(now.getFullYear(), 0, 1)), today];
  }
  return ["", ""];
}

/* 日期区间那一行平时收起来，点「区间」才展开（H5 空间紧，少一行就多一行日志） */
function setRangeRow(on) {
  const row = $("logDateRow");
  if (!row) return;
  row.hidden = !on;
  if ($("chipRange")) $("chipRange").classList.toggle("on", on);
  if (on && $("logFrom")) setTimeout(() => { try { $("logFrom").focus(); } catch (e) {} }, 60);
}

function clearLogSearch() {
  $("logSearch").value = "";
  $("logFrom").value = "";
  $("logTo").value = "";
  document.querySelectorAll(".qchip.on").forEach((c) => c.classList.remove("on"));
  setRangeRow(false);
  ST.logView = null;
  logPage = 1;
  renderLogList();
}

/* 导入：.ugnote / .md / .txt / .html / .docx，或者导出时打的 .zip
   用 XHR 不用 fetch：fetch 报不了上传进度，几百 MB 的包会被当成"点了没反应" */
function sayImport(text, type) {
  showBar("barImport", text, type);
  showBar("bar4", text, type);
}

function uploadOne(file) {
  return new Promise(function (resolve) {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/logs/import", true);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    xhr.upload.onprogress = function (e) {
      if (!e.lengthComputable) return;
      const pct = Math.round((e.loaded / e.total) * 100);
      sayImport("正在上传 " + file.name + "：" + pct + "%（" +
        (e.loaded / 1048576).toFixed(1) + " / " + (e.total / 1048576).toFixed(1) + " MB），别关页面",
        "warn");
    };
    xhr.onload = function () {
      if (xhr.status === 401) {
        showAuth();
        resolve({ ok: false, error: "需要登录" });
        return;
      }
      let j = null;
      try { j = JSON.parse(xhr.responseText); } catch (e) {}
      if (j && j.ok) {
        resolve({ ok: true, count: j.count || 0 });
        return;
      }
      resolve({
        ok: false,
        error: (j && j.error) || ("HTTP " + xhr.status + "：" + String(xhr.responseText || "").slice(0, 120)),
      });
    };
    xhr.onerror = function () { resolve({ ok: false, error: "上传中断（网络断开或服务在重启）" }); };
    xhr.send(file);
  });
}

async function importLogs(files) {
  const list = Array.from(files || []);
  if (!list.length) return;
  const mb = list.reduce((a, f) => a + f.size, 0) / 1048576;
  sayImport("开始导入 " + list.length + " 个文件（" + mb.toFixed(1) + " MB）…", "warn");

  let added = 0;
  const fails = [];
  for (const f of list) {
    const r = await uploadOne(f);
    if (r.ok) added += r.count;
    else fails.push(f.name + "：" + r.error);
  }

  clearLogSearch();
  await refreshLogs(true);
  if (typeof renderExportList === "function") {
    try { renderExportList(); } catch (e) {}
  }
  if (fails.length) {
    sayImport("导入完成，新增 " + added + " 篇；" + fails.length + " 个失败 → " + fails.join(" / "),
      added ? "warn" : "err");
  } else {
    sayImport("导入完成，新增 " + added + " 篇。", "ok");
  }
}

/* ---------------- H5：点开一篇就升起整页阅读层 ---------------- */
function logSheetCard() {
  return document.querySelector(".log-grid > .card:nth-child(2)");
}

/* 开阅读层时往历史里压一条，手机侧滑返回/按返回键时先关这层，而不是退出网页 */
let sheetStatePushed = false;

/* 什么情况下算「窄」：H5 一律弹层；PC 窗口窄到放不下左右两栏时也弹层，别搞成上下堆叠 */
function sheetMode() {
  if (document.body.classList.contains("as-h5")) return true;
  return window.innerWidth <= 1180;
}

function openLogSheet() {
  if (!sheetMode()) return;
  const card = logSheetCard();
  if (!card) return;
  document.body.classList.add("log-open");
  document.body.classList.remove("log-editing");
  if (!sheetStatePushed) {
    try { history.pushState({ ugLogSheet: 1 }, ""); sheetStatePushed = true; } catch (e) {}
  }
  const body = $("logBody");
  if (body) body.scrollTop = 0;
}

/* fromHistory=true 表示是返回手势已经退掉那条历史，不用再退 */
function closeLogSheet(fromHistory) {
  // 返回到目录 = 保存：还有没落盘的改动就先存上，再关层
  if (document.body.classList.contains("log-editing")) commitEdit(true);
  document.body.classList.remove("log-open");
  document.body.classList.remove("log-editing");
  if ($("logEditBox")) $("logEditBox").hidden = true;
  if ($("logBody")) $("logBody").style.display = "";
  if ($("logToc")) $("logToc").hidden = false;
  leaveFs();
  if (sheetStatePushed) {
    sheetStatePushed = false;
    if (!fromHistory) { try { history.back(); } catch (e) {} }
  }
}

window.addEventListener("popstate", () => {
  if (document.body.classList.contains("log-open")) closeLogSheet(true);
});

/* 电脑窗口被拉宽回双栏时，把弹层收掉，回到左右分栏那套 */
let resizeTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (document.body.classList.contains("log-open") && !sheetMode()) closeLogSheet(true);
  }, 120);
});

async function openLog(id) {
  // 手机上退出上一篇会先存一次，避免切走就丢
  if (ST.currentLog && ST.currentLog !== id && document.body.classList.contains("log-editing")) {
    await commitEdit(true);
  }
  const r = await api("/api/logs/" + encodeURIComponent(id));
  if (!r.ok) { showBar("bar5", "打开失败：" + r.error, "err"); return; }
  ST.currentLog = id;
  ST.currentContent = r.content || "";

  const item = (ST.logs || []).find((x) => x.id === id);
  ST.currentTitle = (item && item.title) || r.title || "";
  ST.currentDay = (item && item.day) || r.day || r.eventDate || "";
  if ($("logTitle")) {
    // 标题旁边带上日期：列表里有日期，进来看正文时也该知道这是哪天写的
    const day = ST.currentDay ? ` <span class="log-day">${escapeHtml(ST.currentDay)}</span>` : "";
    $("logTitle").innerHTML = escapeHtml(cleanLogTitle(ST.currentTitle || id)) + day;
  }
  if ($("logActions")) $("logActions").hidden = false;

  const html = mdToHtml(ST.currentContent);
  $("logBody").innerHTML = html;
  $("logBody").style.display = "";
  $("logEditBox").hidden = true;
  document.body.classList.remove("log-editing");
  leaveFs();

  // 目录
  const toc = $("logToc");
  toc.innerHTML = "";
  const heads = $("logBody").querySelectorAll("h1,h2,h3");
  if (!heads.length) {
    toc.className = "log-toc empty";
  } else {
    toc.className = "log-toc";
    heads.forEach((h, i) => {
      const anchorId = "ln-h-" + i;
      h.id = anchorId;
      const a = document.createElement("a");
      a.href = "#" + anchorId;
      a.textContent = h.textContent;
      a.onclick = (ev) => {
        ev.preventDefault();
        h.scrollIntoView({ behavior: "smooth", block: "start" });
      };
      toc.appendChild(a);
    });
  }

  renderLogList();
  hideBar("bar5");
  openLogSheet();

  // 窄屏（手机 / 平板 / 缩小的电脑窗口）：点进文章就是编辑态，不用再点一次「编辑」
  if (sheetMode()) {
    toc.hidden = true;          // 编辑态用不着目录，省地方
    editLog(false);
  }
}

/* ---------------- 编辑区：所见即所得（contenteditable），底层还是 markdown ---------------- */

/* /media/xxx → 存进 md 的相对路径 */
function imgSrcToMd(src) {
  let u = src || "";
  u = u.replace(/\u00a0/g, " ");
  const abs = u.match(/^https?:\/\/[^/]+\/media\/(.+)$/i);
  if (abs) return abs[1];
  if (/^\/media\//i.test(u)) return u.slice(7);
  return u.replace(/^\.\//, "");
}

/* 行内节点 → markdown 片段 */
function mdFromInline(node) {
  let s = "";
  Array.from(node.childNodes || []).forEach((c) => {
    if (c.nodeType === 3) { s += c.nodeValue.replace(/\u00a0/g, " "); return; }
    if (c.nodeType !== 1) return;
    const tag = c.tagName.toLowerCase();
    if (tag === "br") { s += "\n"; return; }
    const inner = mdFromInline(c);
    if (tag === "strong" || tag === "b") s += `**${inner}**`;
    else if (tag === "em" || tag === "i") s += `*${inner}*`;
    else if (tag === "code") s += "`" + inner + "`";
    else if (tag === "del" || tag === "s" || tag === "strike") s += `~~${inner}~~`;
    else if (tag === "a") s += `[${inner}](${c.getAttribute("href") || ""})`;
    else if (tag === "img") s += `![${c.getAttribute("alt") || ""}](${imgSrcToMd(c.getAttribute("src"))})`;
    else s += inner;
  });
  return s;
}

/* 编辑器整块 → markdown */
function htmlToMd(root) {
  const out = [];
  Array.from(root.childNodes).forEach((c) => {
    if (c.nodeType === 3) {
      const t = c.nodeValue.replace(/\u00a0/g, " ").trim();
      if (t) out.push(t);
      return;
    }
    if (c.nodeType !== 1) return;
    const tag = c.tagName.toLowerCase();
    if (tag === "img") { out.push(`![](${imgSrcToMd(c.getAttribute("src"))})`); return; }
    if (tag === "hr") { out.push("---"); return; }
    if (/^h[1-6]$/.test(tag)) {
      const t = mdFromInline(c).trim();
      if (t) out.push("#".repeat(Number(tag[1])) + " " + t);
      return;
    }
    if (tag === "ul" || tag === "ol") {
      let i = 1;
      Array.from(c.querySelectorAll("li")).forEach((li) => {
        const t = mdFromInline(li).trim();
        if (!t) return;
        out.push(tag === "ol" ? `${i++}. ${t}` : `- ${t}`);
      });
      return;
    }
    if (tag === "pre") { out.push("```\n" + c.textContent + "\n```"); return; }
    const t = mdFromInline(c).trim();
    if (t) out.push(t);
  });
  return out.join("\n\n");
}

function getEditMd() {
  const ta = $("logEditText");
  return ta ? ta.value : "";
}

/* 把 markdown 填进编辑器：文字照旧，图片直接显示出图 */
function setEditMd(md) {
  const ta = $("logEditText");
  if (ta) ta.value = md || "";
  const rich = $("logEditRich");
  if (!rich) return;
  rich.innerHTML = mdToHtml(md || "");
  paintRichImgs(rich);
  syncRichEmpty(rich);
}

/* 编辑器里所有图片统一加个 class，好做点开预览 */
function paintRichImgs(rich) {
  rich.querySelectorAll("img").forEach((img) => {
    img.classList.add("rich-img");
    img.loading = "lazy";
  });
}

function syncRichEmpty(rich) {
  rich.classList.toggle("empty", !(rich.textContent || "").trim() && !rich.querySelector("img"));
}

/* 编辑器内容变化 → 同步回隐藏的 textarea（保存、AI 都读它） */
function syncRichToMd() {
  const rich = $("logEditRich");
  const ta = $("logEditText");
  if (!rich || !ta) return;
  ta.value = htmlToMd(rich);
  syncRichEmpty(rich);
}

/* 在光标处插入一张已经存好的图（图片自成一段） */
function insertImageIntoRich(src) {
  const rich = $("logEditRich");
  if (!rich) return;
  const img = document.createElement("img");
  img.src = "/media/" + imgSrcToMd(src);
  img.className = "rich-img";
  img.alt = "";

  const sel = window.getSelection();
  let range = null;
  if (sel && sel.rangeCount && rich.contains(sel.anchorNode)) {
    range = sel.getRangeAt(0);
    range.deleteContents();
  }
  if (range) {
    const p = document.createElement("p");
    p.appendChild(img);
    range.insertNode(p);
    const after = document.createElement("p");
    after.appendChild(document.createElement("br"));
    p.parentNode.insertBefore(after, p.nextSibling);
    const r2 = document.createRange();
    r2.setStart(after, 0);
    r2.collapse(true);
    sel.removeAllRanges();
    sel.addRange(r2);
  } else {
    const p = document.createElement("p");
    p.appendChild(img);
    rich.appendChild(p);
  }
  syncRichToMd();
}

/* 点编辑器里的图 → 看大图 */
function openImgView(src) {
  const box = $("logImgView");
  if (!box) return;
  const im = box.querySelector("img");
  im.src = src;
  box.hidden = false;
}
function bindImgView() {
  const box = $("logImgView");
  if (!box) return;
  box.addEventListener("click", () => { box.hidden = true; });
}

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.onerror = () => reject(new Error("读不出这个文件"));
    fr.readAsDataURL(file);
  });
}

/* 手机原图动辄 5MB，超过 1.2MB 就先缩到最长边 2000（gif 不动，png 保透明） */
async function maybeShrink(file, maxSide = 2000, quality = 0.85) {
  if (file.size <= 1.2 * 1024 * 1024 || file.type === "image/gif") return file;
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
    if (scale >= 1) { bmp.close && bmp.close(); return file; }
    const cv = document.createElement("canvas");
    cv.width = Math.round(bmp.width * scale);
    cv.height = Math.round(bmp.height * scale);
    cv.getContext("2d").drawImage(bmp, 0, 0, cv.width, cv.height);
    bmp.close && bmp.close();
    const type = file.type === "image/png" ? "image/png" : "image/jpeg";
    const blob = await new Promise((res) => cv.toBlob(res, type, quality));
    if (!blob || blob.size >= file.size) return file;
    return new File([blob], file.name, { type: blob.type });
  } catch (e) {
    return file;          // 浏览器不支持就原图上传
  }
}

async function uploadLogImage(file) {
  if (!ST.currentLog) throw new Error("先选一篇日志");
  if (!file.type.startsWith("image/")) throw new Error("这个不是图片：" + file.name);
  const small = await maybeShrink(file);
  const dataUrl = await fileToDataUrl(small);
  const r = await api("/api/logs/" + encodeURIComponent(ST.currentLog) + "/assets", "POST",
    { dataUrl, name: file.name });
  if (!r.ok) throw new Error(r.error || "上传失败");
  return r;
}

async function insertImages(files) {
  const list = Array.from(files || []);
  if (!list.length) return;
  const bar = "bar5";
  showBar(bar, `正在传 ${list.length} 张图…`, "warn");
  let done = 0;
  const fails = [];
  for (const f of list) {
    try {
      const r = await uploadLogImage(f);
      insertImageIntoRich(r.rel || r.md || "");
      done += 1;
    } catch (e) {
      fails.push(`${f.name}：${e.message}`);
    }
  }
  if (fails.length) {
    showBar(bar, `插入 ${done} 张；${fails.length} 张失败 → ${fails.join(" / ")}`, done ? "warn" : "err");
  } else {
    showBar(bar, `已插入 ${done} 张图，点图能看原图。`, "ok");
  }
}

/* 全屏只跟「进编辑」绑定：进编辑才全屏，回阅读层就退出来 */
function leaveFs() {
  if (typeof fsEl === "function" && fsEl() && typeof exitFs === "function") exitFs();
}

function editLog(focus) {
  if (!ST.currentLog) { showBar("bar5", "先从左边选一篇。", "warn"); return; }
  const item = (ST.logs || []).find((x) => x.id === ST.currentLog);
  // 找不到条目时不要退回用 id 当标题，否则保存一次就把文件名改成 id 了
  // 编辑框里的标题不带日期（日期左边单独有了），进编辑时把日期前缀剥掉
  if ($("logEditTitle")) {
    $("logEditTitle").value = cleanLogTitle((item && item.title) || ST.currentTitle || "");
  }
  if ($("logEditDate")) $("logEditDate").value = (item && item.day) || ST.currentDay || "";
  $("logEditBox").hidden = false;
  $("logBody").style.display = "none";
  document.body.classList.add("log-editing");
  aiBackup = null;
  if ($("logAiUndo")) $("logAiUndo").hidden = true;
  setEditMd(ST.currentContent || "");
  if (focus !== false && $("logEditRich")) $("logEditRich").focus();
}

/* 保存当前编辑内容。silent=true 时不弹「已保存」，用于返回/切换时的静默落盘 */
let savingNow = false;
async function commitEdit(silent) {
  if (savingNow || !ST.currentLog) return true;
  const box = $("logEditBox");
  if (!box || box.hidden) return true;
  // 先把编辑器的 HTML 落回 markdown，再比对/提交
  if ($("logEditRich")) syncRichToMd();
  const content = getEditMd();
  const day = ($("logEditDate") && $("logEditDate").value) || "";
  const title = fullLogTitle($("logEditTitle") && $("logEditTitle").value, day);
  // 一个字都没动就别白跑一次接口
  if (content === (ST.currentContent || "") && title === (ST.currentTitle || "") &&
      day === (ST.currentDay || "")) return true;
  savingNow = true;
  try {
    const r = await api("/api/logs/" + encodeURIComponent(ST.currentLog), "PUT",
      { content, title, eventDate: day });
    if (!r.ok) { showBar("bar5", "保存失败：" + (r.error || ""), "err"); return false; }
    ST.currentContent = content;
    ST.currentTitle = title;
    ST.currentDay = day;
    if (r.item && r.item.id) ST.currentLog = r.item.id;
    await refreshLogs(false);
    renderLogList();
    if (!silent) showBar("bar5", "已保存。", "ok");
    return true;
  } catch (e) {
    showBar("bar5", "保存失败：" + e.message, "err");
    return false;
  } finally {
    savingNow = false;
  }
}

async function saveLogEdit() {
  const ok = await commitEdit(false);
  if (!ok) return;
  // 窄屏弹层：保存完直接回目录，不用再从边上滑/按返回
  if (document.body.classList.contains("log-open")) { closeLogSheet(); return; }
  // 宽屏双栏：保存即退出编辑，回到阅读态（编辑区已经没有「取消」了，这是唯一出口）
  exitEditMode();
}

/* 宽屏退出编辑区，回到上面的阅读态 */
function exitEditMode() {
  if ($("logEditBox")) $("logEditBox").hidden = true;
  if ($("logBody")) $("logBody").style.display = "";
  document.body.classList.remove("log-editing");
  leaveFs();
}

/* 右边阅读区清空，回到「选择一篇日志」 */
function clearLogView() {
  ST.currentLog = null;
  ST.currentContent = "";
  if ($("logBody")) $("logBody").innerHTML = "";
  if ($("logToc")) $("logToc").innerHTML = "";
  if ($("logEditBox")) $("logEditBox").hidden = true;
  if ($("logTitle")) $("logTitle").textContent = "选择一篇日志";
  if ($("logActions")) $("logActions").hidden = true;
  if (document.body.classList.contains("log-open")) closeLogSheet();
}

async function deleteLog() {
  if (!ST.currentLog) { showBar("bar5", "先从左边选一篇。", "warn"); return; }
  if (!confirm("删除这篇日志？文件会从磁盘删掉。")) return;
  await api("/api/logs/" + encodeURIComponent(ST.currentLog), "DELETE");
  await refreshLogs(true);
  clearLogView();
  if (hooks.export) hooks.export();
}

/* ---------------- 列表批量管理：勾选 → 删除 / AI 整理 ---------------- */
async function batchDeleteLogs() {
  const ids = Array.from(logSel);
  if (!ids.length) { showBar("bar5", "先勾几篇。", "warn"); return; }
  if (!confirm(`删除勾选的 ${ids.length} 篇？文件会从磁盘删掉，删了找不回来。`)) return;
  let done = 0;
  for (const id of ids) {
    try {
      const r = await api("/api/logs/" + encodeURIComponent(id), "DELETE");
      if (r.ok !== false) done += 1;
    } catch (e) {}
    showBar("bar5", `正在删 ${done}/${ids.length}…`, "warn");
  }
  const hadCur = ids.indexOf(ST.currentLog) >= 0;
  logSel.clear();
  setLogManage(false);
  await refreshLogs(true);
  if (hadCur) clearLogView();
  if (hooks.export) hooks.export();
  showBar("bar5", `删掉了 ${done} 篇。`, done ? "ok" : "err");
}

async function batchPolishLogs() {
  const ids = Array.from(logSel);
  if (!ids.length) { showBar("bar5", "先勾几篇。", "warn"); return; }
  const btn = $("btnLogAiBatch");
  if (btn) btn.disabled = true;
  let done = 0;
  const fails = [];
  for (let i = 0; i < ids.length; i++) {
    const id = ids[i];
    showBar("bar5", `AI 正在顺第 ${i + 1}/${ids.length} 篇…`, "warn");
    try {
      const g = await api("/api/logs/" + encodeURIComponent(id));
      if (!g.ok) throw new Error(g.error || "读不出来");
      const item = (ST.logs || []).find((x) => x.id === id) || {};
      const p = await api("/api/logs/polish", "POST", {
        base: $("base").value.trim(),
        key: $("key").value.trim(),
        model: $("model").value.trim(),
        text: g.content || "",
        title: item.title || "",
      });
      if (!p.ok) throw new Error(p.error || "没改成");
      const u = await api("/api/logs/" + encodeURIComponent(id), "PUT", {
        content: p.content || g.content || "",
        title: p.title || item.title || "",
        eventDate: item.day || "",
      });
      if (!u.ok) throw new Error(u.error || "存不进去");
      done += 1;
    } catch (e) {
      fails.push(e.message);
    }
  }
  if (btn) btn.disabled = false;
  logSel.clear();
  setLogManage(false);
  await refreshLogs(true);
  showBar("bar5", fails.length
    ? `顺好了 ${done} 篇，${fails.length} 篇没成：${fails.slice(0, 2).join(" / ")}`
    : `顺好了 ${done} 篇，回头自己再读一遍。`,
    fails.length ? "warn" : "ok");
}

/* ---------------- AI 帮我顺一遍 ---------------- */
let aiBackup = null;      // 上一版正文，点「还原」用

async function aiPolishLog() {
  if ($("logEditRich")) syncRichToMd();
  const text = getEditMd().trim();
  if (text.length < 10) { showBar("bar5", "正文太短了，先写两句。", "warn"); return; }
  const day = ($("logEditDate") && $("logEditDate").value) || "";
  const title = fullLogTitle($("logEditTitle") && $("logEditTitle").value, day);
  const btn = $("logAi");
  btn.disabled = true;
  const old = btn.textContent;
  btn.textContent = "AI 正在读…";
  showBar("bar5", "正在顺这篇，别急，一般十几秒。", "warn");
  try {
    const r = await api("/api/logs/polish", "POST", {
      base: $("base").value.trim(),
      key: $("key").value.trim(),
      model: $("model").value.trim(),
      text: getEditMd(),
      title,
    });
    if (!r.ok) throw new Error(r.error || "没改成");
    aiBackup = { text: getEditMd(), title: title };
    setEditMd(r.content || getEditMd());
    if (r.title && $("logEditTitle")) $("logEditTitle").value = cleanLogTitle(r.title);
    if ($("logAiUndo")) $("logAiUndo").hidden = false;
    showBar("bar5", "顺好了，看看合不合你口气。不满意点「还原」，改完记得保存。", "ok");
  } catch (e) {
    showBar("bar5", "顺稿失败：" + e.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
}

function undoPolish() {
  if (!aiBackup) return;
  setEditMd(aiBackup.text || "");
  if ($("logEditTitle") && aiBackup.title) $("logEditTitle").value = cleanLogTitle(aiBackup.title);
  aiBackup = null;
  $("logAiUndo").hidden = true;
  showBar("bar5", "已还原成改之前那版。", "ok");
}

/* ---------------- 绑定 ---------------- */
function initLogs() {
  if ($("logEdit")) $("logEdit").addEventListener("click", editLog);
  if ($("logEditSave")) $("logEditSave").addEventListener("click", saveLogEdit);
  if ($("logEditCancel")) $("logEditCancel").addEventListener("click", () => {
    // 弹层模式下「取消」就是把这一层退掉（宽屏还是留在原地回到阅读态）
    if (document.body.classList.contains("log-open")) { closeLogSheet(); return; }
    $("logEditBox").hidden = true;
    $("logBody").style.display = "";
    document.body.classList.remove("log-editing");
    leaveFs();
  });
  if ($("logDel")) $("logDel").addEventListener("click", deleteLog);
  if ($("logClose")) $("logClose").addEventListener("click", () => closeLogSheet());
  if ($("logAi")) $("logAi").addEventListener("click", aiPolishLog);
  if ($("logAiUndo")) $("logAiUndo").addEventListener("click", undoPolish);

  // 列表批量管理
  if ($("btnLogManage")) $("btnLogManage").addEventListener("click", () => setLogManage(!logManage));
  if ($("btnLogManageDone")) $("btnLogManageDone").addEventListener("click", () => setLogManage(false));
  if ($("btnLogDelBatch")) $("btnLogDelBatch").addEventListener("click", batchDeleteLogs);
  if ($("btnLogAiBatch")) $("btnLogAiBatch").addEventListener("click", batchPolishLogs);
  if ($("btnLogSelAll")) $("btnLogSelAll").addEventListener("click", toggleSelAllLogs);

  // 插图：点按钮选文件 / 粘贴 / 拖进来
  $("logImgPick").addEventListener("click", () => $("logImgFile").click());
  $("logImgFile").addEventListener("change", (e) => {
    insertImages(e.target.files);
    e.target.value = "";           // 同一张图能连着选第二次
  });
  const rich = $("logEditRich");
  if (rich) {
    rich.addEventListener("input", () => {
      syncRichToMd();
      paintRichImgs(rich);
    });
    rich.addEventListener("paste", (e) => {
      const cd = e.clipboardData;
      const files = Array.from((cd && cd.files) || []);
      const imgs = files.filter((f) => f.type.startsWith("image/"));
      if (imgs.length) { e.preventDefault(); insertImages(imgs); return; }
      // 粘贴纯文本：不要带原网页的样式
      const txt = cd && cd.getData("text/plain");
      if (txt) {
        e.preventDefault();
        document.execCommand("insertText", false, txt);
        syncRichToMd();
      }
    });
    rich.addEventListener("dragover", (e) => { e.preventDefault(); rich.classList.add("drop-on"); });
    rich.addEventListener("dragleave", () => rich.classList.remove("drop-on"));
    rich.addEventListener("drop", (e) => {
      e.preventDefault();
      rich.classList.remove("drop-on");
      const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
      if (files.length) insertImages(files);
    });
    // 点图 → 看大图（不把光标塞进图里）
    rich.addEventListener("click", (e) => {
      const img = e.target.closest && e.target.closest("img.rich-img");
      if (!img) return;
      e.preventDefault();
      const sel = window.getSelection();
      const r = document.createRange();
      r.setStartAfter(img);
      r.collapse(true);
      sel.removeAllRanges();
      sel.addRange(r);
      openImgView(img.src);
    });
    // 回车在空段落里也保证有可见的换行
    rich.addEventListener("focus", () => syncRichEmpty(rich));
    rich.addEventListener("blur", () => syncRichToMd());
    syncRichEmpty(rich);
    bindImgView();
  }

  $("btnLogSearch").addEventListener("click", () => runLogSearch(true));
  $("logSearch").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); runLogSearch(true); }
    if (e.key === "Escape") clearLogSearch();
  });
  $("logFrom").addEventListener("change", () => { runLogSearch(true); });
  $("logTo").addEventListener("change", () => { runLogSearch(true); });
  if ($("btnLogClear")) $("btnLogClear").addEventListener("click", clearLogSearch);
  if ($("chipRange")) {
    $("chipRange").addEventListener("click", () => {
      const row = $("logDateRow");
      const willShow = row ? row.hidden : false;
      document.querySelectorAll("#logQuick .qchip.on").forEach((c) => c.classList.remove("on"));
      setRangeRow(willShow);
      // 收起时顺手把区间清掉，别留个看不见的过滤条件
      if (!willShow) {
        $("logFrom").value = "";
        $("logTo").value = "";
        ST.logView = null;
        renderLogList();
      }
    });
  }
  document.querySelectorAll("#logQuick .qchip").forEach((chip) => {
    if (chip.id === "chipRange") return;
    chip.addEventListener("click", () => {
      document.querySelectorAll("#logQuick .qchip.on").forEach((c) => c.classList.remove("on"));
      const [from, to] = quickRange(chip);
      if (!from) return;
      chip.classList.add("on");
      setRangeRow(false);
      $("logFrom").value = from;
      $("logTo").value = to;
      runLogSearch(true);
    });
  });
  $("logPrev").addEventListener("click", () => { logPage -= 1; renderLogList(); });
  $("logNext").addEventListener("click", () => { logPage += 1; renderLogList(); });
  if ($("logClose")) $("logClose").addEventListener("click", () => closeLogSheet(false));
  if ($("logClose2")) $("logClose2").addEventListener("click", () => closeLogSheet(false));

  hooks.logs = () => { refreshLogs(true); };
  refreshLogs(false);
}

document.addEventListener("DOMContentLoaded", initLogs);
