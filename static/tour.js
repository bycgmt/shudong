/* ---------------- 新手引导 ---------------- */
(function () {
  const LS = "ugnote.tour.v3";
  const isH5 = !!document.querySelector(".tabbar");

  function val(id) {
    const e = el(id);
    return e ? String(e.value || "").trim() : "";
  }

  // 没配好接口，整个本子就用不了——所以引导内容按配置状态分两套
  function cfgReady() {
    return !!(val("#base") && val("#model") && val("#key"));
  }

  function stepsFor(cfgOK) {
    const out = [];
    if (!cfgOK) {
      out.push({
        tab: "chat",
        sel: "#btnCfgJump",
        cta: "去填接口",
        title: "先接上 AI，这是必须的",
        desc:
          "访谈、总结、整理，全靠 AI 跑。接口没填之前一句也聊不起来。点「去填接口」，把地址、密钥、模型填上保存。"
      });
      out.push({
        tab: "export",
        pane: "pane-ai",
        sel: "#key",
        pos: isH5 ? "" : "right",
        title: "密钥粘到这里",
        desc:
          "选个服务商（DeepSeek 之类），把密钥粘进「API 密钥」框，填完点下面「测试连接」，看到「连接成功」就说明通了。"
      });
    }
    out.push({
      tab: "chat",
      sel: "#input",
      title: "这儿是聊天，不是记一句就成一页",
      desc: "它主要是听，你说一句它就接一句，偶尔才顺口问一句，不会追着你问。只说一句的话，日志库当然是空的——攒满 6 句（你说一句、它答一句算一轮），它自己整理成一篇、直接存进日志库，「自动整理」默认就开着，不用你设。嫌它太勤，随时到设置里把那勾去掉，改成手动按「AI 总结成日记」。"
    });
    out.push({
      tab: "logs",
      sel: "#tab-logs .log-list-card",
      title: isH5 ? "整理好的都在这页" : "日志库：点标题就能改",
      desc: isH5
        ? "上面能搜标题和正文，也能按日期筛；点一条直接进去改，改完保存就回目录。"
        : "左边一条一条就是所有日志，能搜标题和正文，也能按日期筛。点一条进去改，保存后自己回目录。"
    });
    return out;
  }

  let STEPS = [];

  let idx = 0;
  let root = null;
  let masks = null;
  let ring = null;
  let card = null;
  let busy = false;

  function el(sel) {
    try { return sel ? document.querySelector(sel) : null; } catch (e) { return null; }
  }

  function sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  function openComposer() {
    const c = el("#composer");
    if (c) c.classList.add("open");
  }

  function build() {
    if (root) return;
    root = document.createElement("div");
    root.className = "tour";
    root.innerHTML =
      '<div class="tour-mask" data-m="t"></div>' +
      '<div class="tour-mask" data-m="b"></div>' +
      '<div class="tour-mask" data-m="l"></div>' +
      '<div class="tour-mask" data-m="r"></div>' +
      '<div class="tour-ring"></div>' +
      '<div class="tour-card">' +
      '<div class="tour-kicker"></div>' +
      '<div class="tour-title"></div>' +
      '<div class="tour-desc"></div>' +
      '<div class="tour-foot">' +
      '<button class="tour-cta" type="button" hidden></button>' +
      '<button class="tour-skip" type="button">跳过</button>' +
      '<div class="tour-dots"></div>' +
      '<div class="tour-nav">' +
      '<button class="tour-prev" type="button">上一步</button>' +
      '<button class="tour-next" type="button">下一步</button>' +
      "</div>" +
      "</div>" +
      "</div>";
    document.body.appendChild(root);
    masks = {
      t: root.querySelector('[data-m="t"]'),
      b: root.querySelector('[data-m="b"]'),
      l: root.querySelector('[data-m="l"]'),
      r: root.querySelector('[data-m="r"]')
    };
    ring = root.querySelector(".tour-ring");
    card = root.querySelector(".tour-card");
    root.querySelector(".tour-skip").addEventListener("click", finish);
    const cta = root.querySelector(".tour-cta");
    // 这颗按钮只负责"带你去下一个地方"，不能再顺手把引导关掉
    cta.addEventListener("click", () => {
      if (idx < STEPS.length - 1) { go(idx + 1); return; }
      finish();
    });
    // 用户直接点洞里那颗真按钮（⚙ 接口设置）时，也一样往下走一步，引导别断
    document.addEventListener("click", (e) => {
      if (!root || !root.classList.contains("open")) return;
      if (!e.target || !e.target.closest) return;
      if (!e.target.closest("#btnCfgJump")) return;
      if (idx === 0 && STEPS.length > 1) setTimeout(() => { if (idx === 0) go(1); }, 80);
    });
    root.querySelector(".tour-prev").addEventListener("click", () => go(idx - 1));
    root.querySelector(".tour-next").addEventListener("click", () => {
      if (idx >= STEPS.length - 1) finish();
      else go(idx + 1);
    });
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", () => {
      if (root && root.classList.contains("open")) draw(false, null);
    });
  }

  function onKey(e) {
    if (!root || !root.classList.contains("open")) return;
    if (e.key === "Escape") finish();
    if (e.key === "ArrowRight" || e.key === "Enter") {
      if (idx >= STEPS.length - 1) finish();
      else go(idx + 1);
    }
    if (e.key === "ArrowLeft") go(idx - 1);
  }

  function finish() {
    if (root) {
      root.classList.remove("open");
      setTimeout(() => { if (root) root.style.display = "none"; }, 260);
    }
    markDone();
    document.removeEventListener("keydown", onKey);
  }

  function markDone() {
    try { localStorage.setItem(LS, "1"); } catch (e) {}
    try { if (typeof ST !== "undefined" && ST.settings) ST.settings.tour = "1"; } catch (e) {}
    try {
      fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ settings: { tour: "1" } })
      }).catch(() => {});
    } catch (e) {}
  }

  async function go(i) {
    if (busy) return;
    if (i < 0 || i >= STEPS.length) return;
    busy = true;
    idx = i;
    const s = STEPS[i];
    build();
    if (s.tab && typeof switchTab === "function") switchTab(s.tab);
    await sleep(420);
    if (s.pane) {
      const st = el('.set-tab[data-pane="' + s.pane + '"]');
      if (st) st.click();
      await sleep(360);
    }
    if (s.before === "openComposer") {
      openComposer();
      await sleep(240);
    }
    let target = el(s.sel);
    if (target) {
      const r = target.getBoundingClientRect();
      if (!r.width && !r.height) target = null;
    }
    if (!target && s.fallbackSel) target = el(s.fallbackSel);
    if (target) {
      try { target.scrollIntoView({ block: "center", behavior: "instant" }); } catch (e) {}
      await sleep(140);
    }
    fill(i, s);
    root.style.display = "";
    root.classList.add("open");
    draw(false, target);
    busy = false;
  }

  function fill(i, s) {
    card.querySelector(".tour-kicker").textContent = "第 " + (i + 1) + " 步 / 共 " + STEPS.length + " 步";
    card.querySelector(".tour-title").textContent = s.title;
    card.querySelector(".tour-desc").textContent = s.desc;
    const dots = card.querySelector(".tour-dots");
    dots.innerHTML = "";
    STEPS.forEach((_, k) => {
      const d = document.createElement("span");
      d.className = "tour-dot" + (k === i ? " on" : "");
      dots.appendChild(d);
    });
    card.querySelector(".tour-prev").style.display = i === 0 ? "none" : "inline-block";
    card.querySelector(".tour-next").textContent =
      i === STEPS.length - 1 ? (s.lastText || "开始写吧") : "下一步";
    const cta = card.querySelector(".tour-cta");
    if (s.cta) { cta.hidden = false; cta.textContent = s.cta; cta.disabled = false; }
    else { cta.hidden = true; }
  }

  function draw(repositionOnly, target) {
    if (!root) return;
    const s = STEPS[idx];
    let t = target;
    if (!t) {
      t = el(s.sel);
      if (t) {
        const rr = t.getBoundingClientRect();
        if (!rr.width && !rr.height) t = s.fallbackSel ? el(s.fallbackSel) : null;
      }
    }
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const cw = card.offsetWidth;
    const ch = card.offsetHeight;

    if (!t) {
      masks.t.style.cssText = "left:0;top:0;width:100%;height:100%";
      masks.b.style.cssText = "display:none";
      masks.l.style.cssText = "display:none";
      masks.r.style.cssText = "display:none";
      ring.style.display = "none";
      card.style.left = Math.max(12, (vw - cw) / 2) + "px";
      card.style.top = Math.max(12, (vh - ch) / 2) + "px";
      return;
    }

    const r = t.getBoundingClientRect();
    const pad = 6;
    const hx = Math.max(4, r.left - pad);
    const hy = Math.max(4, r.top - pad);
    const hw = Math.max(24, Math.min(vw - hx - 4, r.width + pad * 2));
    const hh = Math.max(24, Math.min(vh - hy - 4, r.height + pad * 2));
    // 四块实心遮罩围出一个洞：比超大 box-shadow / clip-path 都稳，平板上也不卡
    masks.t.style.cssText = "left:0;top:0;width:100%;height:" + hy + "px";
    masks.b.style.cssText = "left:0;top:" + (hy + hh) + "px;width:100%;height:" + Math.max(0, vh - hy - hh) + "px";
    masks.l.style.cssText = "left:0;top:" + hy + "px;width:" + hx + "px;height:" + hh + "px";
    masks.r.style.cssText = "left:" + (hx + hw) + "px;top:" + hy + "px;width:" + Math.max(0, vw - hx - hw) + "px;height:" + hh + "px";
    ring.style.display = "";
    ring.style.left = hx + "px";
    ring.style.top = hy + "px";
    ring.style.width = hw + "px";
    ring.style.height = hh + "px";

    const gap = 16;
    const mB = isH5 ? 66 : 12;
    let bx = Math.min(Math.max(12, hx + hw / 2 - cw / 2), vw - cw - 12);
    let by = hy + hh + gap;
    if (s.pos === "right" && hx + hw + gap + cw <= vw - 12) {
      bx = hx + hw + gap;
      by = Math.min(Math.max(12, hy + 40), vh - ch - mB);
    } else if (by + ch > vh - mB) {
      const up = hy - ch - gap;
      if (up >= 12) by = up;
      else by = Math.max(10, vh - ch - mB);
    }
    card.style.left = bx + "px";
    card.style.top = by + "px";
  }

  function start() {
    STEPS = stepsFor(cfgReady());
    idx = 0;
    build();
    go(0);
  }

  function lsDone() {
    try { return localStorage.getItem(LS) === "1"; } catch (e) { return false; }
  }

  async function serverDone() {
    try {
      const r = await fetch("/api/settings", { cache: "no-store" });
      if (!r.ok) return false;
      const d = await r.json();
      return !!(d && d.settings && String(d.settings.tour) === "1");
    } catch (e) {
      return false;
    }
  }

  function waitReady() {
    return new Promise((resolve) => {
      let n = 0;
      const timer = setInterval(() => {
        n += 1;
        const mask = el(".auth-mask");
        const blocked = mask && mask.hidden === false && mask.style.display !== "none";
        if (!blocked || n > 80) {
          clearInterval(timer);
          setTimeout(resolve, 500);
        }
      }, 400);
    });
  }

  /* 等认证判定落定。密码框还没弹出来的时候，遮罩还是 hidden，
     waitReady 会误以为"没人拦我"，教程就抢在登录前面开跑了。
     所以真正要等的是 core.js 的 /api/session 回来。 */
  function authSettled() {
    return new Promise((resolve) => {
      let n = 0;
      const timer = setInterval(() => {
        n += 1;
        if (window.__ugnoteAuthSettled === true || n > 80) {
          clearInterval(timer);
          resolve();
        }
      }, 100);
    });
  }

  function authBlocked() {
    const s = window.__ugnoteSession;
    if (s && s.required && !s.authed) return true;
    const mask = el(".auth-mask");
    return !!(mask && mask.hidden === false && mask.style.display !== "none");
  }

  window.startTour = start;

  document.addEventListener("DOMContentLoaded", () => {
    const btn = el("#btnTour");
    if (btn) btn.addEventListener("click", () => start());
    if (/[?&]notour/.test(location.search)) return;
    if (lsDone()) return;
    waitReady().then(async () => {
      await authSettled();
      // 还没过密码这一关，就别把教程盖到登录框上面去；登录成功会 reload，届时再来
      if (authBlocked()) return;
      if (await serverDone()) {
        try { localStorage.setItem(LS, "1"); } catch (e) {}
        return;
      }
      setTimeout(start, 500);
    });
  });
})();
