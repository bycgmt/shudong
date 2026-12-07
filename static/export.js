/* export.js —— 选择日志（可筛选）、选择格式、导出；导入也放在这一页 */

/* 筛选结果：没筛选时就是全量列表 */
function expItems() { return ST.expItems || ST.logs || []; }

function expFiltered() {
  return !!(($("expSearch").value || "").trim() ||
            ($("expFrom").value || "") || ($("expTo").value || ""));
}

function renderExportList() {
  const box = $("exportList");
  box.innerHTML = "";
  const all = ST.logs || [];
  const items = expItems();
  if (!items.length) {
    box.innerHTML = expFiltered()
      ? '<div class="mem-empty">没有匹配的日志，换个词或时间范围。</div>'
      : '<div class="mem-empty">日志库里还没有内容。</div>';
    updateExpHint();
    return;
  }
  items.forEach((it) => {
    const row = document.createElement("div");
    row.className = "exp-item";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = it.id;
    cb.checked = true;
    const body = document.createElement("div");
    body.style.flex = "1";
    body.innerHTML = `<div class="t">${cleanLogTitle(it.title || it.id)}</div>
      <div class="d">${dayLabel(it)} · ${Math.round((it.size || 0) / 1024)} KB</div>`;
    row.appendChild(cb);
    row.appendChild(body);
    row.addEventListener("click", (e) => {
      if (e.target !== cb) cb.checked = !cb.checked;
      updateExpHint();
    });
    cb.addEventListener("change", updateExpHint);
    box.appendChild(row);
  });
  updateExpHint();
}

function selectedIds() {
  return Array.from($("exportList").querySelectorAll("input[type=checkbox]"))
    .filter((c) => c.checked).map((c) => c.value);
}

function updateExpHint() {
  const total = (ST.logs || []).length;
  const shown = expItems().length;
  const n = selectedIds().length;
  $("expHint").textContent = expFiltered()
    ? `筛出 ${shown} 篇，已选 ${n} 篇（库里共 ${total} 篇）`
    : `已选 ${n} / ${total} 篇`;
}

/* 关键词（标题+正文，走服务端搜）+ 起止日期 */
async function runExpFilter() {
  const q = ($("expSearch").value || "").trim();
  const from = $("expFrom").value || "";
  const to = $("expTo").value || "";
  if (!q && !from && !to) {
    ST.expItems = null;
    renderExportList();
    return;
  }
  const qs = new URLSearchParams();
  if (q) qs.set("q", q);
  if (from) qs.set("from", from);
  if (to) qs.set("to", to);
  try {
    const r = await api("/api/logs?" + qs.toString());
    ST.expItems = r.items || [];
    renderExportList();
  } catch (e) {
    showBar("bar4", "筛选失败：" + e.message, "err");
  }
}

function clearExpFilter() {
  $("expSearch").value = "";
  $("expFrom").value = "";
  $("expTo").value = "";
  document.querySelectorAll("#expQuick .qchip.on").forEach((c) => c.classList.remove("on"));
  ST.expItems = null;
  renderExportList();
}

async function doExport() {
  const ids = selectedIds();
  if (!ids.length && !(ST.logs || []).length) {
    showBar("bar4", "日志库是空的，先存一篇。", "warn");
    return;
  }
  if (!ids.length) {
    showBar("bar4", "至少选一篇要导出的日志。", "warn");
    return;
  }

  $("btnExport").disabled = true;
  $("btnExport").textContent = "打包中…";
  hideBar("bar4");

  try {
    const res = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        format: $("fmt").value,
        ids,
        notebook: $("notebook").value.trim(),
        section: $("section").value.trim(),
      }),
    });
    if (!res.ok) {
      let msg = "导出失败 " + res.status;
      try { const j = await res.json(); msg = j.error || msg; } catch (e) {}
      throw new Error(msg);
    }

    const j = await res.json();
    if (!j.ok) throw new Error(j.error || "导出失败");
    const name = j.file;
    const saved = j.path || "";
    const count = j.count || ids.length;

    // 交给浏览器从 /download/ 流式保存：几百 MB 的包不占页面内存
    const a = document.createElement("a");
    a.href = "/download/" + encodeURIComponent(name);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => a.remove(), 1500);

    const mb = Math.round((j.size || 0) / 1048576 * 10) / 10;
    showBar("bar4", `已导出 ${count} 篇：${name}（${mb} MB）`, "ok");
    $("exportInfo").style.display = "grid";
    $("savedPath").textContent = saved;
    $("exportCount").textContent = count + " 篇";
    await refreshOutputs();
  } catch (e) {
    showBar("bar4", e.message, "err");
  } finally {
    $("btnExport").disabled = false;
    $("btnExport").textContent = "导出选中日志";
  }
}

async function refreshOutputs() {
  try {
    const r = await api("/api/outputs");
    const box = $("outputFiles");
    box.innerHTML = "";
    (r.files || []).slice(0, 12).forEach((f) => {
      const a = document.createElement("a");
      a.href = "/download/" + encodeURIComponent(f);
      a.textContent = f;
      a.title = "点击下载";
      box.appendChild(a);
    });
    if (!(r.files || []).length) box.innerHTML = '<span class="hint">还没有导出过。</span>';
  } catch (e) {}
}

const FMT_HINTS = {
  ugnote: "ugnote 只能用绿联笔记导入；多篇会合成一个笔记本里的多篇笔记。",
  md: "Markdown 是通用格式：Obsidian、Logseq、Typora、Notion、语雀都吃。多篇自动 zip。",
  docx: "Word 格式：Notion、印象笔记、OneNote、WPS 都能导入。多篇自动 zip。",
  html: "HTML 适合印象笔记/浏览器直接看，版式最完整。多篇自动 zip。",
  txt: "纯文本最保险，任何软件都认，但会丢格式。",
};

/* ---------------- 整站备份 / 恢复 ---------------- */
async function doBackup() {
  $("btnBackup").disabled = true;
  hideBar("bar7");
  try {
    saveSettings();   // 先按界面上的实际值收一遍（密钥可能是刚填的）
    const r = await api("/api/backup/export", "POST", { settings: ST.settings || {} });
    if (!r.ok) throw new Error(r.error || "导出失败");
    const c = r.counts || {};
    $("backupInfo").style.display = "";
    $("backupName").innerHTML = `<a href="${r.url}" download>${esc(r.file)}</a>`;
    $("backupSize").textContent = Math.round((r.size || 0) / 1024) + " KB";
    showBar("bar7", `打包好了：记忆 ${c.memories || 0} 条（另归档 ${c.archived || 0}）、日志 ${c.logs || 0} 篇、照片 ${c.assets || 0} 张、待办 ${c.todos || 0} 条、建议 ${c.suggestions || 0} 条、对话记录 ${c.conversations || 0} 个。点上面的文件名下载。`, "ok");
    refreshOutputs();
  } catch (e) {
    showBar("bar7", "导出失败：" + e.message, "err");
  } finally {
    $("btnBackup").disabled = false;
  }
}

async function doRestore(file) {
  const yes = confirm(
    `用「${file.name}」覆盖当前数据？\n\n` +
    "记忆、日志、待办、建议都会被包里的内容替换或补齐，现有的 AI 配置也会被包里的覆盖。\n" +
    "动手之前，程序会先把现在这份自动打成一个快照 zip，万一导错了还能找回来。"
  );
  if (!yes) return;

  $("btnRestorePick").disabled = true;
  hideBar("bar7");
  showBar("bar7", "正在恢复…", "warn");
  try {
    const buf = await file.arrayBuffer();
    const res = await fetch("/api/backup/import", {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: buf,
    });
    const r = await res.json();
    if (!r.ok) throw new Error(r.error || "恢复失败");

    if (r.config && Object.keys(r.config).length) {
      ST.settings = Object.assign({}, ST.settings, r.config);
      applySettingsToUI();   // 地址 / 密钥 / 模型当场回填
      pushSettings();        // 同时写回服务端，手机电脑都同步
    }

    if (typeof refreshLogs === "function") await refreshLogs(false);
    if (typeof refreshMemories === "function") {
      try { await refreshMemories(true); } catch (e) {}
    }
    if (hooks.plan) { try { hooks.plan(); } catch (e) {} }
    if (hooks.export) hooks.export();

    const c = r.counts || {};
    showBar("bar7",
      `恢复了 ${r.written} 个文件：记忆 ${c.memories || 0} 条、日志 ${c.logs || 0} 篇、照片 ${c.assets || 0} 张、待办 ${c.todos || 0} 条、建议 ${c.suggestions || 0} 条。` +
      (r.config ? " AI 配置也一起恢复了。" : "") +
      (r.snapshot ? ` 导入前的旧数据存在「${r.snapshot}」。` : ""), "ok");
    refreshOutputs();
  } catch (e) {
    showBar("bar7", "恢复失败：" + e.message, "err");
  } finally {
    $("btnRestorePick").disabled = false;
    if ($("fileBackup")) $("fileBackup").value = "";
  }
}

/* ---------------- 绑定 ---------------- */
function initExport() {
  $("btnExport").addEventListener("click", doExport);
  if ($("btnBackup")) $("btnBackup").addEventListener("click", doBackup);
  if ($("btnRestorePick")) {
    $("btnRestorePick").addEventListener("click", () => $("fileBackup").click());
    $("fileBackup").addEventListener("change", (e) => {
      const f = e.target.files && e.target.files[0];
      if (f) doRestore(f);
    });
  }
  if ($("btnLogImport")) {
    $("btnLogImport").addEventListener("click", () => $("logImportFile").click());
    $("logImportFile").addEventListener("change", (e) => {
      const files = Array.from(e.target.files || []);
      e.target.value = "";
      if (files.length) importLogs(files);
    });
  }

  /* ---- 导出筛选 ---- */
  $("btnExpSearch").addEventListener("click", runExpFilter);
  $("btnExpClear").addEventListener("click", clearExpFilter);
  $("expSearch").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); runExpFilter(); }
  });
  ["expFrom", "expTo"].forEach((id) => {
    $(id).addEventListener("change", runExpFilter);
  });
  document.querySelectorAll("#expQuick .qchip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const has = chip.classList.contains("on");
      document.querySelectorAll("#expQuick .qchip.on").forEach((c) => c.classList.remove("on"));
      if (has) { $("expFrom").value = ""; $("expTo").value = ""; runExpFilter(); return; }
      chip.classList.add("on");
      const [f, t] = quickRange(chip);
      $("expFrom").value = f;
      $("expTo").value = t;
      runExpFilter();
    });
  });

  $("fmt").addEventListener("change", () => {
    $("fmtHint").textContent = FMT_HINTS[$("fmt").value] || "";
  });
  $("expAll").addEventListener("click", () => {
    $("exportList").querySelectorAll("input[type=checkbox]").forEach((c) => (c.checked = true));
    updateExpHint();
  });
  $("expNone").addEventListener("click", () => {
    $("exportList").querySelectorAll("input[type=checkbox]").forEach((c) => (c.checked = false));
    updateExpHint();
  });

  hooks.export = async () => {
    // 直接切到导出页时日志还没拉过，先补一次，否则列表是空的
    if (!(ST.logs || []).length && typeof refreshLogs === "function") {
      await refreshLogs(false);
    }
    renderExportList();
  };
  refreshOutputs();
}

document.addEventListener("DOMContentLoaded", initExport);
