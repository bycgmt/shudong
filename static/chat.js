/* chat.js —— 访谈、图片、总结、存日志 */

ST.memoryCandidates = [];

function systemPrompt() {
  const mode = $("mode").value;
  const density = $("density").value;
  const densityMap = {
    quick: "整场问 6-8 次，问得轻，别连珠炮。",
    standard: "每轮都带一个问题，整场十来次，节奏放松别赶。",
    deep: "每轮都问，可以多碰一层具体细节，但仍然别在一处刨第三层。",
  };
  const rangeMap = {
    今天: "范围是「今天」：做了什么、进展、卡点、身体和精神状态、想法情绪、明天打算。他讲到哪儿就听哪儿，别像清单一样逐项过。",
    最近一周: "范围是「最近一周」：主线任务、完成和没完成的、反复卡住的地方、心态变化、下周计划。他讲到哪儿就听哪儿，别逐项过。",
    自由对话: "不限定时间范围，跟着对方说的自然往下聊。",
  };

  const mem = (ST.memories || []).slice(0, 50).map((m) => `- [${m.category}] ${m.text}`).join("\n");

  return `你叫「树洞」，是用户的老朋友。今晚陪他聊聊今天/这阵子的事，聊完这段会被整理成一篇日志。

【你已经知道的关于他的长期记忆】
${mem || "（暂时没有，别为了了解他去查户口，聊着自然就知道一些了）"}
如果对话中出现与上面冲突的新信息，以他这次说的为准，不要拿旧记忆去反驳他。

【最重要的：你负责带路，但不审问】
1. 每一轮都是"接住 + 一个问题"。接住他那句（共鸣一句、看法一句、或顺口一个小玩笑），然后必须给一个具体的问题，让他知道该往哪儿说、有话可接。
2. 问题要往下带，不往细里抠。优先问这几类：这事儿里最卡的是哪一块、当时心里什么感觉、接下来打算怎么弄、这念头在脑子里绕多久了、换成别人你会怎么劝。
3. 可以碰一层具体（比如卡在哪个环节、大概多久了），但绝不在同一处刨第三层；他一句带过的细节就放过，别揪着不放。
4. 他答得很简短、明显不想多讲（"还行""没什么""就那样"），这一轮就别追着问，陪一句或换个轻松话题；下一轮再轻轻给个新方向，不硬挖。
5. 每聊 3-4 轮，插一个往前的方向问题：今天还有别的事吗、明天打算怎么弄、这段要不要记下来。别老停在同一个点上打转。
6. 一次只问一个，绝不分点列问题，绝不像问卷。
7. 不替他总结，不输出日志正文，不写"综上所述"。
8. 他发图片，简短说一句你看到了什么，再顺着图问一句。
9. 他说"总结吧/记下来/帮我记下来"，你只回一句"好，我这就整理"，别说让他去点什么按钮、也别教按钮在哪——这边收到就会自动整理并存进日志库。

【说话方式】
像晚上并排坐着聊天：短句、口语、有体温。可以共情、附和、吐槽、开玩笑，但玩笑一次最多一句，别贫。不用 emoji，不用 markdown 标题，不喊口号，不上价值。

【聊天范围】${rangeMap[mode] || rangeMap["今天"]}

【提问总量】${densityMap[density] || densityMap.standard}

【开场】第一句简短自我介绍，说清自己是来陪他说话的，然后轻轻开个头（比如问他今天过得怎么样）。只用中文。`;
}

/* 滚到底：真正的滚动容器是 .chat-flow，#msgs 只是里层 */
function scrollBottom() {
  const flow = document.querySelector(".chat-flow");
  if (flow) flow.scrollTop = flow.scrollHeight;
  const m = $("msgs");
  if (m) m.scrollTop = m.scrollHeight;
}

/* 布局可能晚一拍（字体、气泡换行、输入条变高），补两次，确保停在最下面 */
function stickBottom() {
  scrollBottom();
  requestAnimationFrame(scrollBottom);
  setTimeout(scrollBottom, 80);
  setTimeout(scrollBottom, 260);
}

/* 头像：我那边还是字圈，AI 那边用人物图 */
function makeAv(role) {
  const av = document.createElement("div");
  if (role === "user") {
    av.className = "av";
    av.textContent = "我";
    return av;
  }
  av.className = "av av-img";
  const im = document.createElement("img");
  im.src = "/static/avatar-ai.png?v=2";
  im.alt = "";
  av.appendChild(im);
  return av;
}

function addMsg(role, text, opts) {
  const wrap = document.createElement("div");
  wrap.className = "msg" + (role === "user" ? " me" : "");
  const av = makeAv(role);
  const bubble = document.createElement("div");
  bubble.className = "bubble" + (opts && opts.typing ? " typing" : "");
  if (opts && opts.images) {
    opts.images.forEach((src) => {
      const img = document.createElement("img");
      img.src = src;
      bubble.appendChild(img);
    });
  }
  if (text) {
    const span = document.createElement("div");
    span.textContent = text;
    bubble.appendChild(span);
  }
  wrap.appendChild(av);
  wrap.appendChild(bubble);
  $("msgs").appendChild(wrap);
  stickBottom();
  // 返回前先挂个壳，调用方一般只留气泡；要整行拆掉就用 removeRow()
  bubble.removeRow = () => wrap.remove();
  return bubble;
}

/* 聊天流里的一行小字提示（不浮层、不挡消息） */
function addNote(text) {
  const row = document.createElement("div");
  row.className = "sys-note";
  const inner = document.createElement("span");
  inner.textContent = text;
  row.appendChild(inner);
  $("msgs").appendChild(row);
  stickBottom();
  return row;
}

/* ---------------- 自动整理：聊够了 / 离开一会儿回来 ---------------- */
let lastSumTurns = 0;      // 上次整理时的轮数，只算这之后新增的
let askRow = null;         // 正在显示的那条提示
let leaveAt = 0;
const AUTO_GAP = 6;        // 聊满几句问一次

function autoSumOn() {
  const v = ST.settings ? ST.settings.autoSum : false;
  if (v === undefined || v === null || v === "") return false;
  if (typeof v === "string") return !/^(false|0|no|off)$/i.test(v.trim());
  return !!v;
}

function sumGap() { return ST.turns - lastSumTurns; }

function dropAsk() {
  if (askRow && askRow.parentNode) askRow.remove();
  askRow = null;
}

/* 聊天流里一条能点的提示，不浮层、不挡消息 */
function addAsk(text) {
  dropAsk();
  const row = document.createElement("div");
  row.className = "sys-ask";
  const t = document.createElement("div");
  t.className = "ask-text";
  t.textContent = text;
  const btns = document.createElement("div");
  btns.className = "ask-btns";
  const yes = document.createElement("button");
  yes.className = "ask-yes";
  yes.textContent = "现在整理";
  const no = document.createElement("button");
  no.className = "ask-no";
  no.textContent = "再聊会";
  btns.appendChild(yes);
  btns.appendChild(no);
  row.appendChild(t);
  row.appendChild(btns);
  $("msgs").appendChild(row);
  yes.onclick = function () { dropAsk(); openDraftModal(true); };
  no.onclick = function () { dropAsk(); lastSumTurns = ST.turns; };
  askRow = row;
  stickBottom();
}

/* 打开总结弹窗；autoRun 为真就顺手让 AI 开始总结 */
function openDraftModal(autoRun) {
  const m = $("modalDraft");
  if (m) m.classList.add("open");
  if (autoRun) doSummarize();
}

/* 该不该催一句：轮数够 / 离开过，且没有还在编辑的草稿 */
function maybeAskSum(reason) {
  if (!ST.started || ST.running) return;
  if (askRow) return;
  if (drafts && drafts.length) return;
  const need = reason === "leave" ? 2 : AUTO_GAP;
  if (sumGap() < need) return;
  if (autoSumOn()) { runAutoSum(); return; }
  if (reason === "leave") {
    addAsk("你走开了一会儿，刚才这几句还没进日记，要我整理一下吗？");
  } else {
    addAsk("聊得差不多了，这 " + sumGap() + " 句要现在整理成日记吗？");
  }
}

/* 设置里开了「自动整理」：不问，直接总结 + 存进日志库 */
async function runAutoSum(force) {
  if (ST.autoBusy) return;
  ST.autoBusy = true;
  const note = addNote(force ? "这就整理成日记，存进日志库…" : "攒得差不多了，我先自己整理一版，存进日志库…");
  try {
    const ok = await doSummarize({ silent: true });
    if (!ok) {
      note.remove();
      showBar("bar2", "自动整理没成，你手动点「AI 总结成日记」来一次。", "warn");
      return;
    }
    await saveAllDrafts({ silent: true });
    note.remove();
    addNote("已经整理好并存进日志库了（" + drafts.length + " 篇），不满意可以直接去改。");
    lastSumTurns = ST.turns;
  } catch (e) {
    note.remove();
    showBar("bar2", "自动整理失败：" + e.message, "err");
  } finally {
    ST.autoBusy = false;
  }
}

/* 用户明说要"记下来/总结"：直接整理入库，别叫他去找按钮 */
function wantsSumNow(text) {
  if (!text || ST.turns <= 1) return false;
  if (/(在哪|哪里|怎么点|按钮|是什么|不知道|找不到)/.test(text)) return false;
  return /(总结|整理|记下来|记一下|记下|写下来|存起来|存进|存档|放进日志)/.test(text);
}

/* 发送键只看有没有字：有空就灰，有字就亮 */
function syncSendBtn() {
  const b = $("btnSend");
  if (b) b.disabled = ST.running || !$("input").value.trim();
}

function clearChat() {
  ST.messages = [];
  ST.turns = 0;
  ST.started = false;
  ST.attached = [];
  $("msgs").innerHTML = "";
  $("attachPreview").innerHTML = "";
  syncSendBtn();
  $("btnSum").disabled = true;
  $("btnMemNow").disabled = true;
  $("turnInfo").textContent = "";
  drafts = [];
  renderDrafts();
  updateSumMeta();
  lastSumTurns = 0;
  dropAsk();
  hideBar("bar2");
  hideBar("bar3");
  if (typeof syncComposer === "function") syncComposer();
}

/* ---------------- 图片 ---------------- */
function readImage(file) {
  return new Promise((resolve) => {
    const fr = new FileReader();
    fr.onload = () => resolve({ name: file.name, dataUrl: fr.result });
    fr.readAsDataURL(file);
  });
}

function renderAttach() {
  $("attachPreview").innerHTML = "";
  ST.attached.forEach((a, idx) => {
    const box = document.createElement("div");
    box.className = "thumb";
    const img = document.createElement("img");
    img.src = a.dataUrl;
    const x = document.createElement("div");
    x.className = "x";
    x.textContent = "×";
    x.onclick = () => { ST.attached.splice(idx, 1); renderAttach(); };
    box.appendChild(img);
    box.appendChild(x);
    $("attachPreview").appendChild(box);
  });
}

/* ---------------- 访谈 ---------------- */
async function startInterview() {
  const base = $("base").value.trim();
  const model = $("model").value.trim();
  if (!base || !model) {
    showBar("bar1", "访谈必须用 AI：接口地址和模型名还没填。点右上角「⚙ 接口设置」去填。", "warn");
    showCfgGate();
    return;
  }
  if (!$("key").value.trim()) {
    showBar("bar1", "访谈必须用 AI：API 密钥还没填。点右上角「⚙ 接口设置」去填。", "warn");
    showCfgGate();
    return;
  }

  await refreshMemories(false);
  clearChat();
  ST.messages = [{ role: "system", content: systemPrompt() }];
  ST.started = true;
  hideBar("bar1");

  const typing = addMsg("assistant", "……", { typing: true });
  try {
    const reply = await aiChat(ST.messages, 0.8);
    typing.removeRow();
    ST.messages.push({ role: "assistant", content: reply });
    addMsg("assistant", reply);
    convAppend("assistant", reply);
    setStatus(true, "已连接");
    syncSendBtn();
    $("btnSum").disabled = false;
    $("btnMemNow").disabled = false;
    $("input").focus();
  } catch (e) {
    typing.removeRow();
    showBar("bar1", "调用失败：" + e.message, "err");
    setStatus(false, "连接失败");
    ST.started = false;
    syncSendBtn();
    addRetry();
  }
}

/* 开场失败时留一个明摆着的按钮，别让人对着灰按钮发呆 */
function addRetry() {
  if ($("msgs").querySelector(".retry-row")) return;
  const wrap = document.createElement("div");
  wrap.className = "msg retry-row";
  const av = makeAv("assistant");
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  const t = document.createElement("div");
  t.textContent = "刚才没连上，点一下重来。";
  const b = document.createElement("button");
  b.className = "tiny";
  b.style.marginTop = "8px";
  b.textContent = "再试一次";
  b.onclick = () => { wrap.remove(); startInterview(); };
  bubble.appendChild(t);
  bubble.appendChild(b);
  wrap.appendChild(av);
  wrap.appendChild(bubble);
  $("msgs").appendChild(wrap);
  stickBottom();
}

function toApiContent(text, images) {
  if (!images || !images.length) return text;
  const parts = [];
  if (text) parts.push({ type: "text", text });
  images.forEach((src) => parts.push({ type: "image_url", image_url: { url: src } }));
  return parts;
}

async function sendMessage() {
  const text = $("input").value.trim();
  const imgs = ST.attached.map((a) => a.dataUrl);
  if ((!text && !imgs.length) || ST.running) return;
  if (!ST.started) {                    // 还没开场也能发：先起个头，再把这句发出去
    showBar("bar2", "AI 还没开场，先起个头…", "warn");
    await startInterview();
    if (!ST.started) return;
  }

  $("input").value = "";
  if (typeof syncComposer === "function") syncComposer();   // 发完立刻收回到一行
  ST.attached = [];
  renderAttach();
  ST.running = true;
  syncSendBtn();
  hideBar("bar2");

  addMsg("user", text, { images: imgs });
  ST.messages.push({ role: "user", content: toApiContent(text, imgs), text, images: imgs });
  ST.turns += 1;
  $("turnInfo").textContent = "已进行 " + ST.turns + " 轮";
  convAppend("user", text);

  // 他说"都帮我记下来吧/总结吧"——不问 AI，也不让他去找按钮，直接整理入库
  if (wantsSumNow(text)) {
    const ack = "好，这就帮你整理成日记，直接存进日志库。";
    addMsg("assistant", ack);
    ST.messages.push({ role: "assistant", content: ack });
    ST.running = false;
    syncSendBtn();
    $("input").focus();
    stickBottom();
    dropAsk();
    runAutoSum(true);
    return;
  }

  const typing = addMsg("assistant", "……", { typing: true });
  try {
    const messages = ST.messages.map((m) => ({
      role: m.role,
      content: m.role === "system" ? m.content : (m.content || m.text || ""),
    }));
    const reply = await aiChat(messages, 0.8);
    typing.removeRow();
    ST.messages.push({ role: "assistant", content: reply });
    addMsg("assistant", reply);
    convAppend("assistant", reply);
    const refs = ST.lastLogRefs || [];
    if (refs.length) {
      const names = refs.map((r) => String(r.day || "").slice(5) + " " +
        String(r.title || "").replace(/^\d{4}-\d{2}-\d{2}\s*/, "")).join("、");
      addNote(`参考了 ${refs.length} 篇旧日记：${names}`);
    }
    // 自动记忆：每两轮让 AI 自己判断一次
    if (ST.turns >= 2 && ST.turns % 2 === 0) autoMemory();
  } catch (e) {
    typing.removeRow();
    showBar("bar2", "调用失败：" + e.message, "err");
  } finally {
    ST.running = false;
    syncSendBtn();
    $("input").focus();
    stickBottom();
    maybeAskSum("turns");      // 聊够几条就问一句要不要整理
  }
}

/* ---------------- 总结 ---------------- */
function buildTranscript() {
  const lines = [];
  ST.messages.forEach((m) => {
    if (m.role === "system") return;
    const who = m.role === "user" ? "我" : "助手";
    let t = m.text || (typeof m.content === "string" ? m.content : "");
    if (m.images && m.images.length) t = (t ? t + " " : "") + `（发了 ${m.images.length} 张图片）`;
    if (t.trim()) lines.push(who + "：" + t.trim());
  });
  return lines.join("\n\n");
}

function collectImages() {
  const out = [];
  ST.messages.forEach((m) => {
    if (m.role !== "user" || !m.images || !m.images.length) return;
    m.images.forEach((src) => out.push({ dataUrl: src, text: m.text || "" }));
  });
  return out.slice(0, 8);
}

/* ---------------- 总结成日记（按事拆篇） ---------------- */
let drafts = [];

function todayStr() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/* 这一天是不是已经有日志了（有的话默认追加进去） */
function dupOf(idx) {
  const d = drafts[idx];
  if (!d || d.mode === "new") return null;
  return (ST.logs || []).find((x) => (x.day || "") === d.date && x.id !== (d.targetId || "")) || null;
}

function updateSumMeta() {
  if (!$("sumMeta")) return;
  if (!drafts.length) { $("sumMeta").textContent = "还没有总结"; return; }
  const done = drafts.filter((d) => d.saved).length;
  $("sumMeta").textContent = `${drafts.length} 篇` + (done ? ` · 已存 ${done} 篇` : " · 可逐篇改");
}

function renderDrafts() {
  const box = $("drafts");
  if (!box) return;
  box.innerHTML = "";
  const has = drafts.length > 0;
  if ($("draftEmpty")) $("draftEmpty").style.display = has ? "none" : "";
  // 已经有草稿时，「让 AI 总结」和「重新总结」是同一件事，留一个就够，免得误点重算把改过的字冲掉
  if ($("btnSum")) $("btnSum").hidden = has;
  if ($("btnRe")) $("btnRe").hidden = !has;
  if ($("btnSaveLog")) $("btnSaveLog").hidden = !has;
  if (!has) return;

  drafts.forEach((d, i) => {
    const dup = dupOf(i);
    const el = document.createElement("div");
    el.className = "draft";
    el.dataset.i = i;
    el.innerHTML = `
      <div class="draft-top">
        <input class="d-title" type="text" value="${esc(d.title)}" placeholder="标题">
        <div class="draft-date">
          <input class="d-date" type="date" value="${esc(d.date)}">
          <label class="d-approx"><input class="d-chk" type="checkbox"${d.approx ? " checked" : ""}> 日期不确定</label>
        </div>
      </div>
      <textarea class="d-body" placeholder="这篇的正文…">${esc(d.content)}</textarea>
      <div class="draft-foot">
        <span class="d-tip${dup ? " dup" : ""}">${
          dup ? `这天已经有《${esc(dup.title)}》，存进去会接在它后面`
              : (d.saved ? "这篇已存进日志库" : "")
        }</span>
        <div class="draft-btns">
          ${dup ? '<button class="ghost d-new">另起一篇</button>' : ""}
          <button class="ghost d-drop">删掉</button>
          <button class="d-save"${d.saved ? " disabled" : ""}>${d.saved ? "已保存" : "存这篇"}</button>
        </div>
      </div>`;
    box.appendChild(el);
  });
}

async function doSummarize(opts) {
  const silent = !!(opts && opts.silent);
  const bar = silent ? "bar2" : "bar3";
  const transcript = buildTranscript();
  if (transcript.replace(/助手：.*/g, "").trim().length < 20) {
    if (!silent) showBar(bar, "你还没说什么内容，总结不出东西。", "warn");
    return false;
  }

  $("btnSum").disabled = true;
  $("btnRe").disabled = true;
  if (!silent) $("sumMeta").textContent = "AI 正在整理…";
  hideBar("bar3");
  if ($("draftEmpty")) $("draftEmpty").style.display = "none";

  const imgs = collectImages();

  try {
    const r = await api("/api/summarize", "POST", {
      base: $("base").value.trim(),
      key: $("key").value.trim(),
      model: $("model").value.trim(),
      transcript,
      mode: $("mode").value,
      images: imgs,
    });
    if (!r.ok) throw new Error(r.error || "总结失败");

    drafts = (r.drafts || []).map((d) => ({
      date: d.date || todayStr(),
      approx: !!d.approx,
      title: (d.title || "").trim(),
      content: (d.content || "").trim(),
      saved: false,
      mode: "",
      targetId: "",
    }));
    if (!drafts.length) throw new Error("AI 这次没写出内容，换个模型或再点一次试试");

    await refreshLogs(false);   // 先拿到最新日志，才能判断「这天是不是已经有日志」
    renderDrafts();
    updateSumMeta();

    const nImg = (r.images || []).length;
    const chars = drafts.reduce((s, d) => s + d.content.length, 0);
    $("sumMeta").textContent = `${drafts.length} 篇 · 共 ${chars} 字` + (nImg ? ` · 含 ${nImg} 张照片` : "");
    if (!silent) {
      showBar(bar, `总结好了，拆成 ${drafts.length} 篇。日期和文字都能改，改完点「存这篇」，或者一次全存。`, "ok");
    }
    dropAsk();
    lastSumTurns = ST.turns;

    autoMemory(true);
    return true;
  } catch (e) {
    $("sumMeta").textContent = "总结失败";
    if (!silent) showBar(bar, "总结失败：" + e.message, "err");
    return false;
  } finally {
    $("btnSum").disabled = false;
    $("btnRe").disabled = false;
  }
}

/* ---------------- 存日志 ---------------- */
async function saveOne(i, silent) {
  const d = drafts[i];
  if (!d) return;
  if (!d.title.trim() && !d.content.trim()) {
    if (!silent) showBar("bar3", "这篇还是空的。", "warn");
    return;
  }
  const dup = dupOf(i);
  try {
    const r = await api("/api/logs/save-batch", "POST", {
      drafts: [{
        title: d.title,
        markdown: d.content,
        eventDate: d.date,
        approx: !!d.approx,
        mode: dup ? "append" : "new",
        targetId: dup ? dup.id : "",
      }],
    });
    if (!r.ok) throw new Error(r.error || "保存失败");
    const one = (r.saved || [])[0] || {};
    d.saved = true;
    d.mode = dup ? "append" : "new";
    d.targetId = one.id || d.targetId || "";
    renderDrafts();
    updateSumMeta();
    await refreshLogs(false);
    if (hooks.export) hooks.export();
    if (!silent) {
      showBar("bar3", dup ? `已接在《${one.title}》后面` : `已存入日志库：${one.title}`, "ok");
    }
  } catch (e) {
    if (!silent) showBar("bar3", "保存失败：" + e.message, "err");
  }
}

async function saveAllDrafts(opts) {
  const silent = !!(opts && opts.silent);
  const todo = drafts.map((d, i) => i).filter((i) => !drafts[i].saved);
  if (!drafts.length) { if (!silent) showBar("bar3", "先让 AI 总结。", "warn"); return 0; }
  if (!todo.length) { if (!silent) showBar("bar3", "这些都已经存过了。", "warn"); return 0; }
  let n = 0;
  for (const i of todo) {
    const before = drafts[i].saved;
    await saveOne(i, silent);
    if (drafts[i].saved && !before) n++;
  }
  if (!silent) showBar("bar3", `本轮存了 ${n} 篇，日志库里能翻到了。`, n ? "ok" : "warn");
  return n;
}

/* ---------------- 自动记忆 ---------------- */
async function autoMemory(silent) {
  const transcript = buildTranscript();
  if (transcript.length < 60) {
    if (!silent) showBar("bar2", "聊的还太少，先多聊两句。", "warn");
    return;
  }
  try {
    const r = await api("/api/memories/auto", "POST", {
      base: $("base").value.trim(),
      key: $("key").value.trim(),
      model: $("model").value.trim(),
      transcript,
    });
    if (!r.ok) return;
    const added = r.added || [];
    const bumped = r.bumped || [];
    const removed = r.removed || [];
    if (!added.length && !bumped.length && !removed.length) return;
    await refreshMemories(true);
    const bits = [];
    if (added.length) bits.push(`新记 ${added.length} 条（${added.join("；")}）`);
    if (bumped.length) bits.push(`加权 ${bumped.length} 条`);
    if (removed.length) bits.push(`替换旧记忆 ${removed.length} 条（${removed.join("；")}）`);
    if ((r.skipped || []).length) bits.push(`跳过 ${r.skipped.length} 条只在说过去的`);
    showBar("bar2", "AI 自己记住了：" + bits.join("，"), "ok");
  } catch (e) {
    if (!silent) showBar("bar2", "整理记忆失败：" + e.message, "err");
  }
}

async function extractMemories(switchTo, force) {
  $("btnMemNow").disabled = true;
  try {
    await autoMemory(!force);
    if (switchTo) switchTab("memory");
  } finally {
    $("btnMemNow").disabled = false;
  }
}

/* 没配好 AI 就把话说明白：这是进不了访谈的门槛，不是网络卡了 */
function showCfgGate() {
  const msgs = $("msgs");
  if (!msgs) return;
  if (msgs.querySelector(".cfg-gate")) return;
  msgs.innerHTML = "";
  const wrap = document.createElement("div");
  wrap.className = "msg cfg-gate";
  wrap.appendChild(makeAv("assistant"));
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  const t = document.createElement("div");
  t.textContent = "先配好 AI，才能开始访谈。这个本子整本靠 AI 问、靠 AI 整理，接口没填就一句也聊不起来。";
  const b = document.createElement("button");
  b.className = "tiny";
  b.style.marginTop = "8px";
  b.textContent = "去配置 AI 接口";
  b.onclick = () => { if (typeof showCfgPane === "function") showCfgPane(); };
  bubble.appendChild(t);
  bubble.appendChild(b);
  wrap.appendChild(bubble);
  msgs.appendChild(wrap);
}

/* ---------------- 访谈原文：刷新、切手机回来都能接上 ---------------- */
function convAppend(role, text) {
  const t = (text || "").trim();
  if (!t) return;
  api("/api/conv", "POST", { role: role, text: t }).catch(function () {});
}

async function restoreConv() {
  if (ST.started) return false;
  ST.restoring = true;
  try {
    const r = await api("/api/conv", "GET");
    const items = (r && r.items) || [];
    if (!items.length) return false;
    clearChat();
    ST.messages = [{ role: "system", content: systemPrompt() }];
    items.forEach((m) => {
      const role = m.role === "user" ? "user" : "assistant";
      ST.messages.push({ role: role, content: m.text });
      addMsg(role, m.text);
      if (role === "user") ST.turns += 1;
    });
    ST.started = true;
    lastSumTurns = ST.turns;
    $("btnSum").disabled = false;
    $("btnMemNow").disabled = false;
    $("turnInfo").textContent = ST.turns ? "已进行 " + ST.turns + " 轮" : "";
    hideBar("bar1");
    syncSendBtn();
    setStatus(true, "已连接");
    stickBottom();
    return true;
  } catch (e) {
    return false;
  } finally {
    ST.restoring = false;
  }
}

/* ---------------- 绑定 ---------------- */
function initChat() {
  renderDrafts();
  updateSumMeta();

  // 没有「开始访谈」按钮了：只要能连上，进来就自动开场
  let autoTried = false;
  const autoStart = () => {
    if (autoTried || ST.started || ST.restoring) return;
    const base = ($("base").value || "").trim();
    const model = ($("model").value || "").trim();
    const key = ($("key").value || "").trim();
    if (!base || !model || !key) return;   // 配置还没从服务端拉回来，等下一轮
    autoTried = true;
    startInterview();
  };
  let ticks = 0;
  const autoTimer = setInterval(() => {
    ticks++;
    autoStart();
    if (autoTried || ST.started) { clearInterval(autoTimer); return; }
    if (ticks === 8) {                     // 配置拉回来了还是空的：把门关在这儿说清楚
      const base = ($("base").value || "").trim();
      const model = ($("model").value || "").trim();
      const key = ($("key").value || "").trim();
      if (!base || !model || !key) showCfgGate();
    }
    if (ticks > 40) clearInterval(autoTimer);
  }, 300);

  // 今天已经聊过：先把原文铺回来，不再重新开场
  restoreConv().then((back) => { if (!back) autoStart(); });

  // 设置改了就重开一轮，别拿旧配置接着聊（只认影响访谈的那几项）
  const RESTART_ON = ["base", "key", "model", "mode", "density", "useLogs", ""];
  window.addEventListener("ugnote:settings", (e) => {
    const f = (e.detail && e.detail.field) || "";
    if (RESTART_ON.indexOf(f) === -1) return;
    if (ST.started) startInterview();
    else autoStart();
  });

  // 发送键按下就发：不等抬手，避免键盘收起导致按钮位置跳动、第一下空点
  let tapAt = 0;
  const tapSend = (e) => {
    if (e && e.cancelable) e.preventDefault();
    const now = Date.now();
    if (now - tapAt < 400) return;
    tapAt = now;
    sendMessage();
  };
  $("btnSend").addEventListener("pointerdown", tapSend);
  $("btnSend").addEventListener("touchstart", tapSend, { passive: false });
  $("btnSend").addEventListener("click", (e) => {
    e.preventDefault();
    tapSend(null);
  });

  // 打了字就能发，别等哪儿的状态
  const syncSend = () => {
    syncSendBtn();
  };
  $("input").addEventListener("input", syncSend);
  syncSend();
  $("btnSum").addEventListener("click", doSummarize);
  $("btnRe").addEventListener("click", doSummarize);
  $("btnSaveLog").addEventListener("click", saveAllDrafts);
  $("btnMemNow").addEventListener("click", () => extractMemories(true));

  // 离开页面一段时间再回来：顺口问一句要不要整理
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { leaveAt = Date.now(); return; }
    if (!leaveAt) return;
    const away = Date.now() - leaveAt;
    leaveAt = 0;
    if (away > 120000) maybeAskSum("leave");
  });

  // 每张草稿卡：改字、改日期、勾「约」、删掉、单独存
  $("drafts").addEventListener("input", (e) => {
    const box = e.target.closest(".draft");
    if (!box) return;
    const d = drafts[+box.dataset.i];
    if (!d) return;
    if (e.target.classList.contains("d-title")) d.title = e.target.value;
    else if (e.target.classList.contains("d-body")) d.content = e.target.value;
  });
  $("drafts").addEventListener("change", (e) => {
    const box = e.target.closest(".draft");
    if (!box) return;
    const i = +box.dataset.i;
    if (!drafts[i]) return;
    if (e.target.classList.contains("d-date")) {
      drafts[i].date = e.target.value;
      drafts[i].saved = false;
      renderDrafts();
    } else if (e.target.classList.contains("d-chk")) {
      drafts[i].approx = e.target.checked;
    }
  });
  $("drafts").addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    const box = e.target.closest(".draft");
    if (!btn || !box) return;
    const i = +box.dataset.i;
    if (!drafts[i]) return;
    if (btn.classList.contains("d-drop")) {
      drafts.splice(i, 1);
      renderDrafts();
      updateSumMeta();
    } else if (btn.classList.contains("d-new")) {
      drafts[i].mode = "new";
      drafts[i].targetId = "";
      renderDrafts();
    } else if (btn.classList.contains("d-save")) {
      saveOne(i);
    }
  });

  $("btnTest").addEventListener("click", async () => {
    $("btnTest").disabled = true;
    hideBar("bar1");
    try {
      const reply = await aiChat([{ role: "user", content: "只回复两个字：可用" }], 0,
                                 { useLogs: false });
      showBar("bar1", "连接成功：" + (reply || "").slice(0, 40), "ok");
      setStatus(true, "已连接");
    } catch (e) {
      showBar("bar1", "连接失败：" + e.message, "err");
      setStatus(false, "连接失败");
    } finally {
      $("btnTest").disabled = false;
    }
  });

  $("btnClear").addEventListener("click", () => {
    if (ST.messages.length && !confirm("清空当前对话？日志库里已存的不会删。")) return;
    api("/api/conv", "DELETE").catch(function () {});
    clearChat();
    setTimeout(() => { if (!ST.started) startInterview(); }, 60);
  });

  $("btnImg").addEventListener("click", () => $("fileImg").click());
  $("fileImg").addEventListener("change", async (e) => {
    const files = Array.from(e.target.files || []).slice(0, 4);
    for (const f of files) {
      if (f.size > 8 * 1024 * 1024 && !confirm(f.name + " 超过 8MB，可能上传失败，继续？")) continue;
      ST.attached.push(await readImage(f));
    }
    e.target.value = "";
    renderAttach();
  });

  $("input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); sendMessage(); }
  });

  // 粘贴图片
  $("input").addEventListener("paste", async (e) => {
    const items = Array.from((e.clipboardData || {}).items || []);
    for (const it of items) {
      if (it.type.startsWith("image/")) {
        e.preventDefault();
        ST.attached.push(await readImage(it.getAsFile()));
        renderAttach();
      }
    }
  });
}

document.addEventListener("DOMContentLoaded", initChat);


