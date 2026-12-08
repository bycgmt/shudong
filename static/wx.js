/* 微信助手：绑定二维码 / 状态轮询 / 测试 / 解绑 */
(function () {
  let polling = null;      // 当前轮询中的 qrcode
  let alive = true;

  function api(path, opt) {
    return fetch(path, opt).then(function (r) { return r.json(); });
  }

  /* 二维码就填进上方那个预留框里；收起时回到「点右边生成」的空框 */
  function showQr(src) {
    const img = $("wxQrImg");
    img.src = src;
    img.hidden = false;
    $("wxQrBox").classList.add("has-img");
    $("wxQrHint").textContent = "用手机微信扫这张码，点「确认绑定」";
  }
  function hideQr() {
    const img = $("wxQrImg");
    img.hidden = true;
    img.removeAttribute("src");
    $("wxQrBox").classList.remove("has-img");
    $("wxQrHint").textContent = "生成后，用手机微信扫这张码，点「确认绑定」。";
  }

  function paint(st) {
    if (!st || !st.ok) return;
    if (st.bound) {
      $("wxUnbound").style.display = "none";
      $("wxBound").style.display = "";
      $("wxBotId").textContent = st.botId || "—";
      $("wxBoundAt").textContent = st.boundAt ? fmtTime(st.boundAt * 1000) : "—";
      const stBadge = $("wxState");
      if (stBadge) {
        if (st.expired) {
          stBadge.textContent = "会话已过期，要重新扫码";
          stBadge.style.color = "#B4453C";
          stBadge.style.fontWeight = "700";
        } else if (st.error) {
          stBadge.textContent = st.error;
          stBadge.style.color = "#B4453C";
          stBadge.style.fontWeight = "700";
        } else {
          stBadge.textContent = "正常";
          stBadge.style.color = "";
          stBadge.style.fontWeight = "";
        }
      }
      if (st.expired) {
        showBar("bar8", "微信会话过期了，点「解绑」再扫一次就好", "warn");
      } else if (st.error) {
        showBar("bar8", "通道提醒：" + st.error, "warn");
      }
    } else {
      $("wxUnbound").style.display = "";
      $("wxBound").style.display = "none";
    }
  }

  function refresh() {
    api("/api/wechat").then(paint).catch(function () {});
  }

  function poll(qr) {
    if (!alive || polling !== qr) return;
    api("/api/wechat/qr/status?qrcode=" + encodeURIComponent(qr))
      .then(function (r) {
        if (!r || !r.ok) {
          setTimeout(function () { poll(qr); }, 3000);
          return;
        }
        if (r.status === "confirmed") {
          polling = null;
          hideQr();
          showBar("bar8", "绑定成功。去微信里那个 ClawBot 会话发一句话试试", "ok");
          refresh();
          return;
        }
        if (r.status === "expired") {
          polling = null;
          hideQr();
          showBar("bar8", "二维码过期了，再点一次「生成绑定二维码」", "warn");
          return;
        }
        if (r.status === "scaned") {
          $("wxQrHint").textContent = "已经扫到了，在手机上点「确认绑定」…";
        }
        setTimeout(function () { poll(qr); }, 1500);
      })
      .catch(function () {
        setTimeout(function () { poll(qr); }, 3000);
      });
  }

  /* ---- 运行日志：一条一行，看「发了没收到」到底卡在哪 */
  function two(n) { return String(n).padStart(2, "0"); }
  function stamp(t) {
    const d = new Date((t || 0) * 1000);
    return `${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`;
  }
  function fmtLog(it) {
    const t = stamp(it.t);
    const act = it.action || "";
    if (it.kind === "in") return `${t}  收  ${act === "drop" ? "（丢掉：" + (it.reason || "") + "）" : ""}${it.text || ""}`;
    if (it.kind === "out") return `${t}  发  ret=${it.ret === undefined ? "?" : it.ret}  ${it.text || ""}`;
    if (it.kind === "error") return `${t}  错  ${act}  ${it.error || ""}`;
    if (it.kind === "proactive") return `${t}  主动  ${act}  ${it.text || it.reason || it.error || ""}`;
    return `${t}  ${it.kind || ""}  ${it.text || it.error || ""}`;
  }
  function paintLog(items) {
    const box = $("wxLog");
    box.hidden = false;
    if (!items || !items.length) {
      box.textContent = "还没有记录。";
      return;
    }
    box.textContent = items.map(fmtLog).join("\n");
    box.scrollTop = box.scrollHeight;
  }

  function init() {
    if (!$("btnWxQr")) return;
    refresh();
    window.ugnoteWxRefresh = refresh;
    // 每次进「设置」都重拉一次状态：会话过期这种事不该等点了按钮才知道
    document.querySelectorAll(".tab").forEach(function (t) {
      t.addEventListener("click", function () {
        if (t.dataset.tab === "export") refresh();
      });
    });

    $("btnWxQr").addEventListener("click", function () {
      showBar("bar8", "正在取二维码…");
      api("/api/wechat/qr").then(function (r) {
        if (!r.ok) {
          showBar("bar8", "取二维码失败：" + (r.error || "未知原因"), "err");
          return;
        }
        showQr("/api/qrcode.svg?text=" + encodeURIComponent(r.qr_url));
        hideBar("bar8");
        polling = r.qrcode;
        poll(r.qrcode);
      }).catch(function (e) {
        showBar("bar8", "网络不通：" + e, "err");
      });
    });

    $("btnWxProbe").addEventListener("click", function () {
      showBar("bar8", "正在发…");
      api("/api/wechat/probe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      }).then(function (r) {
        if (r.ok) showBar("bar8", "发出去了，去微信看一眼", "ok");
        else showBar("bar8", "没发出去：" + (r.error || JSON.stringify(r.raw || {})), "err");
      }).catch(function (e) { showBar("bar8", "网络不通：" + e, "err"); });
    });

    if ($("btnWxAvatar")) {
      $("btnWxAvatar").addEventListener("click", function () {
        showBar("bar8", "正在传头像…");
        api("/api/wechat/avatar", { method: "POST" }).then(function (r) {
          if (r.ok && r.image) showBar("bar8", "文字和头像都发出去了，去微信看一眼", "ok");
          else if (r.ok && r.text) showBar("bar8", "文字发了，头像没发成：" + (r.error || ""), "warn");
          else showBar("bar8", "没发出去：" + (r.error || "先在微信里给它发一句话"), "err");
        }).catch(function (e) { showBar("bar8", "网络不通：" + e, "err"); });
      });
    }

    $("btnWxUnbind").addEventListener("click", function () {
      if (!confirm("解绑后微信就发不进来了，确定？")) return;
      api("/api/wechat/unbind", { method: "POST" }).then(function () {
        showBar("bar8", "已解绑", "ok");
        refresh();
      });
    });

    if ($("btnWxLog")) {
      $("btnWxLog").addEventListener("click", function () {
        api("/api/wechat/log?n=80").then(function (r) {
          if (!r || !r.ok) { showBar("bar8", "读取日志失败", "err"); return; }
          paintLog(r.items);
        }).catch(function (e) { showBar("bar8", "网络不通：" + e, "err"); });
      });
    }
    if ($("btnWxLogClear")) {
      $("btnWxLogClear").addEventListener("click", function () {
        $("wxLog").hidden = true;
        $("wxLog").textContent = "";
      });
    }

    /* ---- 微信对话：文字 / 图片 / 语音都能翻 */
    var wxDay = "";
    function esc(s) {
      return String(s === undefined || s === null ? "" : s)
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }
    var PLAYABLE = ["mp3", "wav", "m4a", "ogg", "amr"];

    function voiceHtml(v) {
      var dur = v.duration ? v.duration + "″" : "语音";
      var ext = String(v.ext || "").toLowerCase();
      var html = "";
      if (PLAYABLE.indexOf(ext) >= 0) {
        html = '<audio controls preload="none" class="wxaudio" src="' + v.url + '"></audio>';
      } else {
        html = '<a class="wxvoice" href="' + v.url + '" download>语音 ' + esc(dur)
             + '（' + esc(ext || "未知格式") + '，浏览器放不了，点这儿下载）</a>';
      }
      if (v.text) html += '<div class="wxsay">转出来的话：' + esc(v.text) + "</div>";
      return html;
    }

    function rowHtml(m) {
      var t = stamp(m.t);
      var mine = m.role === "user";
      var body = "";
      if (m.images && m.images.length) {
        body += '<div class="wxpics">';
        m.images.forEach(function (im) {
          body += '<a href="' + im.url + '" target="_blank" rel="noopener">'
               + '<img class="wxthumb" loading="lazy" src="' + im.url + '" alt="微信图片"></a>';
        });
        body += "</div>";
      }
      if (m.voices && m.voices.length) {
        m.voices.forEach(function (v) { body += '<div class="wxvoice-row">' + voiceHtml(v) + "</div>"; });
      }
      var txt = (m.text || "").replace(/^\[图片\]\s*/i, "").replace(/^\[语音.*?\]\s*/i, "");
      if (txt || !body) body += '<div class="wxtxt">' + esc(txt || m.text || "") + "</div>";
      return '<div class="wxrow ' + (mine ? "me" : "ai") + '"><span class="wxtime">' + t + "</span>"
           + '<span class="wxwho">' + (mine ? "我" : "它") + "</span>"
           + '<div class="wxbody">' + body + "</div></div>";
    }

    function paintChat(r) {
      var sel = $("wxChatDay");
      var days = (r && r.days) || [];
      if (sel) {
        sel.innerHTML = days.length
          ? days.slice().reverse().map(function (d) {
              return '<option value="' + d + '"' + (d === r.date ? " selected" : "") + ">" + d + "</option>";
            }).join("")
          : '<option value="">还没有记录</option>';
      }
      var box = $("wxChatBody");
      if (!box) return;
      var items = (r && r.items) || [];
      if (!items.length) {
        box.innerHTML = '<div class="hint">这天还没有记录。你在微信里说句什么，它就会出现在这儿。</div>';
        return;
      }
      box.innerHTML = items.map(rowHtml).join("");
      box.scrollTop = box.scrollHeight;
    }

    function loadChat(date) {
      wxDay = date || wxDay || "";
      var url = "/api/wechat/day" + (wxDay ? "?date=" + encodeURIComponent(wxDay) : "");
      hideBar("bar10");
      api(url).then(function (r) {
        if (!r || !r.ok) { showBar("bar10", "读取失败：" + ((r && r.error) || "未知原因"), "err"); return; }
        paintChat(r);
      }).catch(function (e) { showBar("bar10", "网络不通：" + e, "err"); });
    }

    if ($("btnWxChat")) {
      $("btnWxChat").addEventListener("click", function () { loadChat(); });
    }
    if ($("btnWxChatReload")) {
      $("btnWxChatReload").addEventListener("click", function () { loadChat(); });
    }
    if ($("wxChatDay")) {
      $("wxChatDay").addEventListener("change", function () { loadChat(this.value); });
    }

    if ($("btnWxDigest")) {
      var wxDigestForce = false;
      $("btnWxDigest").addEventListener("click", function () {
        $("btnWxDigest").disabled = true;
        showBar("bar9", wxDigestForce ? "正在重做今天那篇微信日记…" : "正在提炼微信记录…", "warn");
        var payload = "{}";
        if (wxDigestForce) {
          var t = new Date();
          var ymd = t.getFullYear() + "-" + ("0" + (t.getMonth() + 1)).slice(-2) + "-" + ("0" + t.getDate()).slice(-2);
          payload = JSON.stringify({ date: ymd, force: true });
        }
        api("/api/wechat/digest", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: payload
        }).then(function (r) {
          if (!r || !r.ok) {
            showBar("bar9", "没提炼成：" + ((r && r.error) || "未知原因"), "err");
            return;
          }
          const rs = r.results || [];
          const ok = rs.filter(function (x) { return x.ok; });
          const sk = rs.filter(function (x) { return x.skip || x.error; });
          if (!ok.length) {
            if (!rs.length) {
              showBar("bar9", "今天微信里还没有能提炼的记录，先攒着；聊够了到点会自己写。", "warn");
              return;
            }
            const why = sk.map(function (x) { return x.date + " " + (x.skip || x.error); }).join("；");
            const repeatable = sk.some(function (x) {
              return String(x.skip || "").indexOf("已经提炼") >= 0;
            });
            if (repeatable && !wxDigestForce) {
              wxDigestForce = true;
              showBar("bar9", why + "　再点一次会覆盖重做今天那篇。", "warn");
            } else {
              showBar("bar9", why, "warn");
            }
            return;
          }
          wxDigestForce = false;
          showBar("bar9", "写好了：" + ok.map(function (x) { return x.title; }).join("、") + "，去日志库看", "ok");
          if (typeof refreshLogs === "function") {
            try { refreshLogs(false); } catch (e) {}
          }
        }).catch(function (e) {
          showBar("bar9", "网络不通：" + e, "err");
        }).finally(function () {
          $("btnWxDigest").disabled = false;
        });
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

