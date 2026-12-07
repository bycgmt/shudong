"""微信 iLink Bot 通道（腾讯官方 ClawBot 协议）

不做公众号、不做企业微信，走的是个人微信扫码绑定这条路：
    1. GET  /ilink/bot/get_bot_qrcode?bot_type=3   拿二维码
    2. GET  /ilink/bot/get_qrcode_status?qrcode=…   轮询到 confirmed 拿 bot_token
    3. POST /ilink/bot/getupdates                   长轮询收消息（服务端挂 35 秒）
    4. POST /ilink/bot/sendmessage                  带 context_token 回复
    5. POST /ilink/bot/getconfig + sendtyping       让对方看到「对方正在输入」

关键约束：
  · context_token 必须原样回传，否则消息路由不到会话
  · 用户发一条消息后 24 小时内最多回 10 条（用户再发一条就重置）
  · errcode -14 表示会话过期，只能重新扫码
  · 媒体走 CDN + AES-128-ECB，第一版只处理纯文本

只用标准库，镜像里没有 pip。
"""

import base64
import hashlib
import json
import os
import queue
import random
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from pathlib import Path

import aes_ecb

DEFAULT_BASE = "https://ilinkai.weixin.qq.com"
CDN_BASE = "https://novac2c.cdn.weixin.qq.com/c2c"
AVATAR_PATH = ""            # 由 app.py 塞进来：要发给用户的头像图（jpg）
CHANNEL_VERSION = "2.1.7"
BOT_AGENT = "UGNOTE/1.3"

MSG_TEXT = 1
MSG_IMAGE = 2        # MessageItem.type：1=文字 2=图片
MSG_BOT = 2          # message_type：1=用户 2=机器人
STATE_FINISH = 2     # message_state：0=NEW 1=GENERATING 2=FINISH
MEDIA_IMAGE = 1      # getuploadurl 的 media_type

# 第一次绑定之后，让用户在微信里帮他改个名字和头像
INTRO_TEXT = ("绑定好啦。麻烦帮我在微信里改两件事：名字改成「树洞日志」，"
              "头像换成我下一条发的这张图。改完我就正式叫这个名字了。")


class WeChatError(Exception):
    pass


def _uin():
    """X-WECHAT-UIN：随机 uint32 的十进制字符串，再 base64"""
    return base64.b64encode(str(random.randint(0, 0xFFFFFFFF)).encode()).decode()


def _base_info():
    return {"channel_version": CHANNEL_VERSION, "bot_agent": BOT_AGENT}


def _request(method, base, path, body=None, token=None, timeout=30):
    url = base.rstrip("/") + path
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    req.add_header("X-WECHAT-UIN", _uin())
    req.add_header("iLink-App-Id", "bot")
    req.add_header("iLink-App-ClientVersion", "131335")
    if token:
        req.add_header("AuthorizationType", "ilink_bot_token")
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        raw = e.read() or b""
    except Exception as e:
        raise WeChatError("%s %s" % (type(e).__name__, e))
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        raise WeChatError("返回不是 JSON：%s" % raw[:200])


def get_qrcode(base=DEFAULT_BASE):
    """拿一张登录二维码，返回 {qrcode, qr_url}"""
    r = _request("GET", base, "/ilink/bot/get_bot_qrcode?bot_type=3", timeout=20)
    qr = r.get("qrcode") or ""
    if not qr:
        raise WeChatError("没拿到二维码：%s" % r)
    return {"qrcode": qr,
            "qr_url": r.get("qrcode_img_content") or r.get("qrcode_url") or ""}


def poll_qrcode(qrcode, base=DEFAULT_BASE, timeout=45):
    """轮询扫码状态：wait / scaned / confirmed / expired"""
    r = _request("GET", base, "/ilink/bot/get_qrcode_status?qrcode=" + urllib.parse.quote(qrcode),
                 timeout=timeout)
    status = (r.get("status") or "").lower()
    out = {"status": status}
    if status == "confirmed":
        out["token"] = r.get("bot_token") or ""
        out["bot_id"] = r.get("ilink_bot_id") or ""
        out["user_id"] = r.get("ilink_user_id") or ""
        out["base"] = r.get("baseurl") or base
    return out


def send_text(base, token, to_user_id, context_token, text):
    """发一条文本。字段一个都不能少——缺 message_state/client_id 时网关照样回 ret:0，
    但消息会被静默丢掉，这是踩过的坑。"""
    body = {
        "msg": {
            "from_user_id": "",                    # 出站必须留空
            "to_user_id": to_user_id,
            "client_id": "ugnote-" + uuid.uuid4().hex,   # 每条唯一，网关靠它去重
            "message_type": MSG_BOT,
            "message_state": STATE_FINISH,
            "context_token": context_token,        # 必须回传入站消息里的那个
            "item_list": [{"type": MSG_TEXT, "text_item": {"text": text}}],
        },
        "base_info": _base_info(),
    }
    return _request("POST", base, "/ilink/bot/sendmessage", body, token, timeout=30)


def get_typing_ticket(base, token, user_id, context_token=""):
    body = {"ilink_user_id": user_id, "context_token": context_token,
            "base_info": _base_info()}
    r = _request("POST", base, "/ilink/bot/getconfig", body, token, timeout=20)
    return r.get("typing_ticket") or ""


def send_typing(base, token, user_id, ticket, status=1):
    body = {"ilink_user_id": user_id, "typing_ticket": ticket,
            "status": status, "base_info": _base_info()}
    return _request("POST", base, "/ilink/bot/sendtyping", body, token, timeout=20)


def upload_image(base, token, to_user_id, path, cdn_base=CDN_BASE):
    """把本地图片传到微信 CDN，返回给 sendmessage 用的图片引用

    流程（协议规定，不能省）：明文算大小和 md5 → getuploadurl 拿 upload_param →
    AES-128-ECB 加密后 POST 到 CDN，响应头 x-encrypted-param 就是下载引用。
    """
    data = Path(path).read_bytes()
    rawsize = len(data)
    filesize = aes_ecb.padded_size(rawsize)
    key = os.urandom(16)
    key_hex = key.hex()
    filekey = uuid.uuid4().hex[:32]
    r = _request("POST", base, "/ilink/bot/getuploadurl", {
        "filekey": filekey,
        "media_type": MEDIA_IMAGE,
        "to_user_id": to_user_id,
        "rawsize": rawsize,
        "rawfilemd5": hashlib.md5(data).hexdigest(),
        "filesize": filesize,
        "no_need_thumb": True,
        "aeskey": key_hex,
        "base_info": _base_info(),
    }, token, timeout=30)
    param = r.get("upload_param") or ""
    full = r.get("upload_full_url") or ""      # 现在网关直接给整条地址，param 反而没了
    if full:
        url = full
    elif param:
        url = "%s/upload?encrypted_query_param=%s&filekey=%s" % (
            cdn_base.rstrip("/"), urllib.parse.quote(param), urllib.parse.quote(filekey))
    else:
        raise WeChatError("getuploadurl 没给上传地址：%s" % r)
    req = urllib.request.Request(url, data=aes_ecb.encrypt(data, key), method="POST")
    req.add_header("Content-Type", "application/octet-stream")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            dl = resp.headers.get("x-encrypted-param") or ""
    except urllib.error.HTTPError as e:
        raise WeChatError("CDN 上传失败 HTTP %s %s" % (e.code, (e.read() or b"")[:200]))
    except Exception as e:
        raise WeChatError("CDN 上传失败 %s %s" % (type(e).__name__, e))
    if not dl:
        raise WeChatError("CDN 没回 x-encrypted-param")
    return {"download": dl, "aes_key": key_hex, "size": filesize}


def send_image(base, token, to_user_id, context_token, path):
    """发一张图（前面那条文字用 send_text 单独发）"""
    up = upload_image(base, token, to_user_id, path)
    body = {
        "msg": {
            "from_user_id": "",
            "to_user_id": to_user_id,
            "client_id": "ugnote-" + uuid.uuid4().hex,
            "message_type": MSG_BOT,
            "message_state": STATE_FINISH,
            "context_token": context_token,
            "item_list": [{
                "type": MSG_IMAGE,
                "image_item": {
                    "media": {
                        "encrypt_query_param": up["download"],
                        # 注意：这里要的是 base64(十六进制字符串)，不是 base64(原始 16 字节)
                        "aes_key": base64.b64encode(up["aes_key"].encode()).decode(),
                        "encrypt_type": 1,
                    },
                    "mid_size": up["size"],
                },
            }],
        },
        "base_info": _base_info(),
    }
    return _request("POST", base, "/ilink/bot/sendmessage", body, token, timeout=60)


def extract_text(msg):
    """从 getupdates 的一条消息里取文本；非文本（图片/语音/文件）返回空串"""
    parts = []
    for it in (msg.get("item_list") or []):
        if it.get("type") == MSG_TEXT:
            t = ((it.get("text_item") or {}).get("text") or "").strip()
            if t:
                parts.append(t)
    return "\n".join(parts).strip()


class Manager:
    """凭据、长轮询线程、发送队列，全在这里

    on_message(text, msg) 由工作线程调用，返回值是要回给用户的文本（None 表示不回）。
    慢操作（比如让大模型写一篇日记）不会卡住轮询。
    """

    def __init__(self, data_dir, on_message=None):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.cred_file = self.dir / "wechat.json"
        self.state_file = self.dir / "wechat_state.json"
        self.log_file = self.dir / "wechat.log"
        self.inbox_dir = self.dir / "wx_days"     # 按天存的完整对话，提炼日记时用
        self.on_message = on_message
        self.on_proactive = None       # 到点让 AI 起个话头，返回一句要发的话
        self.cred = self._load_json(self.cred_file)
        self.state = self._load_json(self.state_file)
        self._stop = threading.Event()
        self._poll = None
        self._worker = None
        self._pro = None
        self._pro_opts = {"enabled": False, "min": 2.0, "max": 6.0, "quiet_from": 23, "quiet_to": 8}
        self._q = queue.Queue()
        self._seen = deque(maxlen=300)
        self._tickets = {}
        self._last_error = ""

    # ---- 运行日志：一条一行 JSON，出问题直接翻这个文件
    def _log(self, kind, **kw):
        try:
            rec = {"t": int(time.time()), "kind": kind}
            rec.update(kw)
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if self.log_file.stat().st_size > 3 * 1024 * 1024:   # 3MB 就裁到最近一半
                lines = self.log_file.read_text("utf-8").splitlines()[-1500:]
                self.log_file.write_text("\n".join(lines) + "\n", "utf-8")
        except Exception:
            pass

    def log_tail(self, n=60):
        """最近 n 条日志，界面上的「运行日志」用"""
        try:
            lines = self.log_file.read_text("utf-8").splitlines()[-max(1, min(n, 500)):]
            return [json.loads(x) for x in lines if x.strip()]
        except Exception:
            return []

    # ---- 按天存的完整对话（提炼日记的唯一原料）
    def _inbox_add(self, role, text):
        try:
            self.inbox_dir.mkdir(parents=True, exist_ok=True)
            date = time.strftime("%Y-%m-%d")
            p = self.inbox_dir / (date + ".json")
            data = self._load_json(p)
            if not isinstance(data, list):
                data = []
            data.append({"t": int(time.time()), "role": role, "text": (text or "")[:4000]})
            self._save_json(p, data)
        except Exception:
            pass

    def day_msgs(self, date):
        d = self._load_json(self.inbox_dir / (date + ".json"))
        return d if isinstance(d, list) else []

    def inbox_days(self):
        if not self.inbox_dir.exists():
            return []
        return sorted(p.stem for p in self.inbox_dir.glob("*.json"))

    # ---- 小工具
    @staticmethod
    def _load_json(p):
        try:
            return json.loads(p.read_text("utf-8"))
        except Exception:
            return {}

    def _save_json(self, p, obj):
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(p)

    # ---- 状态
    def status(self):
        c = self.cred
        return {
            "bound": bool(c.get("token")),
            "botId": c.get("bot_id") or "",
            "userId": c.get("user_id") or "",
            "allowUser": c.get("allow_user") or "",
            "boundAt": c.get("bound_at") or 0,
            "expired": bool(c.get("expired")),
            "running": bool(self._poll and self._poll.is_alive()),
            "error": self._last_error,
            "msgCount": self.state.get("sent") or 0,
        }

    def start(self):
        """服务启动时：已绑定就自动恢复长轮询"""
        if not self.cred.get("token") or self.cred.get("expired"):
            return False
        self._stop.clear()
        if not (self._poll and self._poll.is_alive()):
            self._poll = threading.Thread(target=self._loop, daemon=True)
            self._poll.start()
        if not (self._worker and self._worker.is_alive()):
            self._worker = threading.Thread(target=self._work, daemon=True)
            self._worker.start()
        self._ensure_proactive()
        return True

    # ---- 主动消息：隔一段随机时间自己起个话头
    def configure(self, opts=None, on_proactive=None):
        """opts: {enabled, min, max}，单位小时"""
        if opts:
            self._pro_opts.update({
                "enabled": bool(opts.get("enabled")),
                "min": float(opts.get("min") or 2),
                "max": float(opts.get("max") or 6),
            })
        if on_proactive is not None:
            self.on_proactive = on_proactive
        self._ensure_proactive()

    def _ensure_proactive(self):
        if self._pro_opts.get("enabled") and not (self._pro and self._pro.is_alive()):
            self._pro = threading.Thread(target=self._proactive_loop, daemon=True)
            self._pro.start()

    def _proactive_loop(self):
        """睡一个随机间隔 → 让 AI 起话头 → 发出去。夜里不发。"""
        import datetime
        while not self._stop.is_set():
            if not self._pro_opts.get("enabled"):
                if self._stop.wait(20):
                    return
                continue
            lo = max(0.05, float(self._pro_opts.get("min") or 2))
            hi = max(lo, float(self._pro_opts.get("max") or 6))
            gap = random.uniform(lo, hi) * 3600
            if self._stop.wait(gap):
                return
            if not self._pro_opts.get("enabled"):
                continue
            h = datetime.datetime.now().hour
            if h >= int(self._pro_opts.get("quiet_from", 23)) or h < int(self._pro_opts.get("quiet_to", 8)):
                self._log("proactive", action="skip", reason="安静时段 %d 点" % h)
                continue
            c = self.cred
            ctx = self.state.get("ctx") or ""
            if not c.get("token"):
                continue
            if not ctx:
                self._log("proactive", action="skip", reason="没有会话上下文，先让用户在微信说一句")
                continue
            try:
                text = self.on_proactive() if self.on_proactive else ""
            except Exception as e:
                self._log("proactive", action="error", error="%s %s" % (type(e).__name__, e))
                continue
            if not text:
                continue
            to = c.get("allow_user") or c.get("user_id")
            try:
                r = send_text(c.get("base") or DEFAULT_BASE, c["token"], to, ctx, text)
                self.state["sent"] = int(self.state.get("sent") or 0) + 1
                self._save_json(self.state_file, self.state)
                self._inbox_add("ai", text)
                self._log("proactive", action="sent", text=text[:200], ret=r.get("ret"))
            except WeChatError as e:
                self._log("proactive", action="error", error=str(e))

    def stop(self):
        self._stop.set()

    def bind(self, cred):
        """扫码确认后写入凭据"""
        self.cred = {
            "token": cred.get("token") or "",
            "bot_id": cred.get("bot_id") or "",
            "user_id": cred.get("user_id") or "",
            "base": cred.get("base") or DEFAULT_BASE,
            "allow_user": cred.get("user_id") or "",   # 默认只认扫码的那个微信
            "bound_at": int(time.time()),
            "expired": False,
        }
        self._save_json(self.cred_file, self.cred)
        self.state = {"buf": "", "sent": 0, "intro": 1}   # intro=1：等用户第一句话后发改名提示
        self._save_json(self.state_file, self.state)
        self.start()

    def set_allow(self, uid):
        self.cred["allow_user"] = (uid or "").strip()
        self._save_json(self.cred_file, self.cred)

    def unbind(self):
        self._stop.set()
        self.cred = {}
        if self.cred_file.exists():
            self.cred_file.unlink()
        self.state = {"buf": "", "sent": 0}
        if self.state_file.exists():
            self.state_file.unlink()

    # ---- 长轮询
    def _loop(self):
        base = self.cred.get("base") or DEFAULT_BASE
        token = self.cred.get("token") or ""
        buf = self.state.get("buf") or ""
        while not self._stop.is_set():
            try:
                r = _request("POST", base, "/ilink/bot/getupdates",
                             {"get_updates_buf": buf, "base_info": _base_info()},
                             token, timeout=70)
            except WeChatError as e:
                self._last_error = str(e)
                self._stop.wait(3)      # 网络抖动，退避重试
                continue

            code = r.get("errcode")
            if code == -14 or r.get("ret") == -14:
                self.cred["expired"] = True
                self._save_json(self.cred_file, self.cred)
                self._last_error = "会话过期，需要重新扫码"
                break
            if r.get("ret") not in (0, None):
                self._last_error = "getupdates ret=%s %s" % (r.get("ret"), r.get("errmsg") or "")
                self._stop.wait(2)
                continue

            nb = r.get("get_updates_buf")
            if nb:
                buf = nb
                self.state["buf"] = buf
                self._save_json(self.state_file, self.state)

            for m in (r.get("msgs") or []):
                self._enqueue(m)

    def _enqueue(self, msg):
        if msg.get("message_type") not in (1, None, 0):
            return                              # 自己发出去的回显，跳过
        mid = msg.get("message_id")
        if mid in self._seen:
            return
        self._seen.append(mid)
        frm = msg.get("from_user_id") or ""
        allow = self.cred.get("allow_user") or ""
        if allow and frm and frm != allow:
            self._log("in", action="drop", reason="白名单外", frm=frm)
            return                              # 白名单外的消息一律不理
        text = extract_text(msg)
        if not text:
            text = "（这条不是文字，暂时只认文字，图片去网页发）"
        ctx = msg.get("context_token") or ""
        if ctx:                     # 主动发消息（测试按钮）要用最近一次的会话上下文
            self.state["ctx"] = ctx
            self._save_json(self.state_file, self.state)
        self._log("in", action="queue", frm=frm, text=text[:300], mid=str(mid or ""),
                  ctx=(ctx[:16] + "…") if ctx else "")
        self._inbox_add("user", text)
        self._q.put((frm, ctx, text))

    # ---- 工作线程：AI 生成 + 回复
    def _work(self):
        while not self._stop.is_set():
            try:
                frm, ctx, text = self._q.get(timeout=1)
            except queue.Empty:
                continue
            base = self.cred.get("base") or DEFAULT_BASE
            token = self.cred.get("token") or ""

            # 刚绑完的第一句话：先把「改名字改头像」那段发过去（文字 + 头像图）
            if self.state.get("intro"):
                self.send_avatar_intro(frm, ctx)

            reply = None
            try:
                if self.on_message:
                    stop_typing = self._typing_loop(base, token, frm, ctx)
                    try:
                        reply = self.on_message(text, {"from": frm, "context": ctx})
                    finally:
                        stop_typing()
            except Exception as e:
                self._last_error = "处理消息失败：%s %s" % (type(e).__name__, e)
                self._log("error", action="generate", error=self._last_error)
                reply = "刚才那条没处理成功（%s），稍后再发一次？" % type(e).__name__

            if not reply:
                self._log("out", action="empty", frm=frm)
                continue
            if len(reply) > 3500:
                reply = reply[:3500].rstrip() + "\n…（太长了，完整内容去网页看）"
            try:
                r = send_text(base, token, frm, ctx, reply)
                self.state["sent"] = int(self.state.get("sent") or 0) + 1
                self._save_json(self.state_file, self.state)
                self._inbox_add("ai", reply)
                self._log("out", action="sent", frm=frm, text=reply[:300],
                          ret=r.get("ret"), retmsg=r.get("errmsg") or "")
            except WeChatError as e:
                self._last_error = "发送失败：%s" % e
                self._log("error", action="send", error=str(e), frm=frm)

    def send_avatar_intro(self, to_user_id="", ctx=""):
        """发「改名字 + 换头像」的提示：先一条文字，再一张头像图

        第一次绑定时自动发一次；设置页里那个按钮也走这里，可以手动重发。
        必须已经有 context_token，否则微信那边不会认这条消息。
        """
        c = self.cred
        if not c.get("token"):
            return {"ok": False, "error": "还没绑定微信"}
        to = to_user_id or c.get("allow_user") or c.get("user_id")
        ctx = ctx or self.state.get("ctx") or ""
        if not ctx:
            return {"ok": False, "error": "先在微信里给它发一句话，拿到会话上下文才能主动发"}
        base = c.get("base") or DEFAULT_BASE
        token = c["token"]
        out = {"ok": True, "text": False, "image": False, "error": ""}
        try:
            send_text(base, token, to, ctx, INTRO_TEXT)
            out["text"] = True
        except WeChatError as e:
            out["ok"] = False
            out["error"] = "文字没发出去：%s" % e
        if AVATAR_PATH and Path(AVATAR_PATH).exists():
            try:
                send_image(base, token, to, ctx, AVATAR_PATH)
                out["image"] = True
            except WeChatError as e:
                out["ok"] = False
                out["error"] = (out["error"] + " / " if out["error"] else "") + "头像没发出去：%s" % e
        else:
            out["ok"] = False
            out["error"] = (out["error"] + " / " if out["error"] else "") + "找不到头像图"
        self.state["intro"] = 0
        self._save_json(self.state_file, self.state)
        self._log("intro", action="sent", to=to, text=out["text"], image=out["image"],
                  error=out.get("error") or "")
        return out

    def _typing_loop(self, base, token, user_id, ctx):
        """生成期间每 5 秒刷一次「对方正在输入」，返回一个停止函数"""
        stop = threading.Event()

        def run():
            ticket = ""
            try:
                ticket = self._tickets.get(user_id) or get_typing_ticket(base, token, user_id, ctx)
                if ticket:
                    self._tickets[user_id] = ticket
            except Exception:
                return
            while not stop.is_set():
                try:
                    send_typing(base, token, user_id, ticket, 1)
                except Exception:
                    return
                if stop.wait(5):
                    return

        t = threading.Thread(target=run, daemon=True)
        t.start()
        return stop.set

    # ---- 发测试消息
    def send_probe(self, text="这是一条测试消息"):
        c = self.cred
        if not c.get("token"):
            return {"ok": False, "error": "还没绑定微信"}
        ctx = self.state.get("ctx") or ""
        if not ctx:
            return {"ok": False,
                    "error": "先在微信里给它发一句，拿到会话上下文之后才能主动发消息"}
        to = c.get("allow_user") or c.get("user_id")
        try:
            r = send_text(c.get("base") or DEFAULT_BASE, c["token"], to, ctx, text)
        except WeChatError as e:
            self._log("error", action="probe", error=str(e))
            return {"ok": False, "error": str(e)}
        self.state["probe"] = r
        self._save_json(self.state_file, self.state)
        self._log("out", action="probe", to=to, text=text[:300], ret=r.get("ret"))
        return {"ok": r.get("ret") in (0, None), "raw": r}
