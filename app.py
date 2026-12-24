#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
app.py —— 「AI 日志 → 多格式导出」本地网页服务（零依赖，纯标准库）

启动：双击 启动.bat，或 python app.py
地址：http://127.0.0.1:8899

功能：
  1. 网页界面（static/）
  2. 代理任意 OpenAI 兼容接口（含图片输入）
  3. 长期记忆库（增删改查 + AI 抽取）
  4. 日志库（保存 / 浏览 / 编辑 / 删除）
  5. 导出 ugnote / markdown / html / txt / docx
"""

import os
import sys
import io
import json
import time
import re
import base64
import uuid
import shutil
import tempfile
import zipfile
import hashlib
import threading
import webbrowser
import urllib.request
import urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import quote, urlparse, unquote, parse_qs

sys.path.insert(0, str(Path(__file__).parent))
import ugnote_lib
import storage
import exporters
import importers
import wechat
import qrlib

APP_VERSION = (os.environ.get("UGNOTE_VERSION") or "1.3.11").strip()
APP_BUILD = (os.environ.get("UGNOTE_BUILD") or "").strip()

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
OUTPUT = Path(os.environ.get("UGNOTE_OUTPUT_DIR") or (ROOT / "输出"))
CONV = Path(os.environ.get("UGNOTE_CONV_DIR") or (ROOT / "对话记录"))
HOST = os.environ.get("UGNOTE_HOST") or "127.0.0.1"
PORT = int(os.environ.get("UGNOTE_PORT") or 8899)
OUTPUT.mkdir(parents=True, exist_ok=True)


# ---------- 访谈原文落盘：一天一个 md，刷新/换设备都能接上 ----------
def _conv_path(date=None):
    day = date or time.strftime("%Y-%m-%d")
    return CONV / (day + ".md")


def conv_load(date=None):
    """读当天访谈记录 -> [{role, text}]；读不出来就当没有"""
    p = _conv_path(date)
    if not p.exists():
        return []
    out, cur = [], None
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("**我**："):
            cur = {"role": "user", "text": s[len("**我**："):].strip()}
            out.append(cur)
        elif s.startswith("**树洞**："):
            cur = {"role": "assistant", "text": s[len("**树洞**："):].strip()}
            out.append(cur)
        elif cur is not None:
            cur["text"] = (cur["text"] + " " + s).strip()
    return [x for x in out if x["text"]]


def conv_append(role, text):
    """往当天文件里追一条：一句一行，换行压成空格，方便以后再读回来"""
    p = _conv_path()
    who = "我" if role == "user" else "树洞"
    line = "**" + who + "**：" + " ".join((text or "").split())
    if not line.endswith("\n"):
        line += "\n"
    try:
        if not p.exists():
            CONV.mkdir(parents=True, exist_ok=True)
            p.write_text("# " + time.strftime("%Y-%m-%d") + "\n\n" + line, encoding="utf-8")
        else:
            with p.open("a", encoding="utf-8") as f:
                f.write(line)
        return True
    except Exception:
        return False

# 访问密码：UGNOTE_PASSWORD 环境变量可改；默认 123456。设为空字符串则关闭口令
_PW = os.environ.get("UGNOTE_PASSWORD")
# 没设置 → 默认密码 123456；显式设成空字符串 → 关闭口令
AUTH_PASSWORD = "123456" if _PW is None else _PW.strip()
LOGIN_FAIL = {}      # ip -> (失败次数, 解锁时间)，连错 5 次先锁 60 秒
COOKIE_NAME = "ugnote_auth"
COOKIE_MAX_AGE = 30 * 24 * 3600
AUTH_AGE_DAYS = 30   # 默认：记住这台设备 30 天


def cookie_max_age():
    """按设置算有效期。0=关浏览器就失效；负数=一直记住；其它按天。
    配合 /api/session 的续期，就是"闲置这么多天才要重输"。"""
    try:
        v = int(str(storage.load_config().get("auth_age") or AUTH_AGE_DAYS).strip())
    except Exception:
        v = AUTH_AGE_DAYS
    if v < 0:
        return 10 * 365 * 86400
    return v * 86400


def auth_token():
    if not AUTH_PASSWORD:
        return ""
    return hashlib.sha256((AUTH_PASSWORD + "|ugnote-studio").encode("utf-8")).hexdigest()[:24]


# ---------------------------------------------------------------- AI 调用

def call_chat(base, key, model, messages, temperature=0.7, timeout=180):
    base = (base or "").rstrip("/")
    if not base:
        return None, "API 地址为空"
    if not model:
        return None, "模型名为空"
    url = base + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:800]
        except Exception:
            pass
        return None, f"接口返回 {e.code}：{detail}"
    except urllib.error.URLError as e:
        return None, f"网络错误：{e.reason}（检查地址/网络/代理）"
    except Exception as e:
        return None, f"调用失败：{type(e).__name__} {e}"

    try:
        content = body["choices"][0]["message"]["content"]
    except Exception:
        return None, f"返回结构异常：{json.dumps(body, ensure_ascii=False)[:500]}"
    if isinstance(content, list):
        content = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
    return content, None


# ---------------------------------------------------------------- 整站备份
BACKUP_ALLOWED = ("data/", "日志/", "对话记录/")
BACKUP_TOP = ("manifest.json", "config.json")


def _count_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return len(data) if isinstance(data, (list, dict)) else 0
    except Exception:
        return 0


def backup_counts():
    conv = CONV
    return {
        "memories": _count_json(storage.MEM_FILE),
        "archived": _count_json(storage.MEM_ARCHIVE),
        "logs": len(list(storage.LOGS.glob("*.md"))),
        "assets": len([p for p in storage.ASSETS.rglob("*") if p.is_file()]) if storage.ASSETS.exists() else 0,
        "todos": _count_json(storage.TODO_FILE),
        "suggestions": _count_json(storage.SUGG_FILE),
        "conversations": len(list(conv.glob("*.md"))) if conv.exists() else 0,
    }


class SpaceShort(Exception):
    """输出目录放不下这个包：宁可提前一句人话，也不要传到 90% 才崩"""

    def __init__(self, need, free):
        self.need = need
        self.free = free

    def msg(self):
        return ("磁盘空间不够：这个包 %.0f MB，输出目录只剩 %.0f MB。"
                "清一点空间或者把数据目录挪到大盘上再试。"
                % (self.need / 1048576, self.free / 1048576))


def build_backup(settings=None, prefix=""):
    """把记忆、日志（含照片）、待办、建议、对话记录和 AI 配置打成一个 zip"""
    ts = time.strftime("%Y-%m-%d_%H%M%S")
    name = f"{prefix}ugnote备份-{ts}.zip"
    path = OUTPUT / name
    n = 1
    while path.exists():          # 同一秒内打两次，别把前一个覆盖掉
        n += 1
        name = f"{prefix}ugnote备份-{ts}_{n}.zip"
        path = OUTPUT / name
    counts = backup_counts()
    n_files = 0

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for f in (storage.MEM_FILE, storage.MEM_ARCHIVE, storage.LOG_INDEX,
                  storage.TODO_FILE, storage.SUGG_FILE):
            if f.exists():
                z.write(f, "data/" + f.name)
                n_files += 1
        for p in sorted(storage.LOGS.rglob("*")):
            if p.is_file():
                z.write(p, "日志/" + p.relative_to(storage.LOGS).as_posix())
                n_files += 1
        if CONV.exists():
            for p in sorted(CONV.rglob("*")):
                if p.is_file():
                    z.write(p, "对话记录/" + p.relative_to(CONV).as_posix())
                    n_files += 1

        manifest = {
            "app": "ugnote-studio",
            "kind": "full-backup",
            "exportedAt": ts,
            "counts": counts,
            "fileCount": n_files,
        }
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        if settings:
            z.writestr("config.json",
                       json.dumps({"settings": settings}, ensure_ascii=False, indent=2))

    return {"file": name, "size": path.stat().st_size, "counts": counts,
            "url": "/download/" + quote(name)}


def restore_backup(src):
    """还原备份：先给当前数据留一份快照，再按包内文件覆盖/新增

    src 可以是包路径（推荐，1GB 的包也不用整包进内存），也可以是 bytes。
    包内每个文件都是流式拷到目标，单张大图不会占满内存。
    """
    try:
        zf = zipfile.ZipFile(src)
    except Exception:
        return None, "这不是一个 zip 文件"

    with zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            return None, "包里没有 manifest.json，不像本系统的备份包"

        bad = []
        for n in names:
            if n.endswith("/"):
                continue
            if n in BACKUP_TOP:
                continue
            if not n.startswith(BACKUP_ALLOWED) or n.startswith("/") or ".." in Path(n).parts:
                bad.append(n)
        if bad:
            return None, "包里有不该出现的位置：" + "、".join(bad[:3])

        snapshot = ""
        try:
            snapshot = build_backup(None, prefix="导入前快照-")["file"]
        except Exception:
            snapshot = ""

        written, config = 0, None
        for n in names:
            if n.endswith("/") or n == "manifest.json":
                continue
            if n == "config.json":
                try:
                    config = (json.loads(zf.read(n).decode("utf-8")) or {}).get("settings")
                except Exception:
                    config = None
                continue
            if n.startswith("data/"):
                dst = storage.DATA / n[len("data/"):]
            elif n.startswith("日志/"):
                dst = storage.LOGS / Path(n[len("日志/"):])
            else:
                dst = CONV / Path(n[len("对话记录/"):])
            dst.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(n) as src_f, open(dst, "wb") as out:
                shutil.copyfileobj(src_f, out, 262144)
            written += 1

    return {"written": written, "counts": backup_counts(), "config": config,
            "snapshot": snapshot}, None


def build_summary_prompt(transcript, mode, memory_ctx, has_images=0, today=None):
    today = today or time.strftime("%Y-%m-%d")
    wd = "周" + "一二三四五六日"[time.localtime().tm_wday]
    mem_block = ""
    if memory_ctx:
        mem_block = f"""
【我已经知道的关于自己的情况（只用来对齐称呼和背景，不要当成今天发生的事）】
{memory_ctx}
"""
    img_rule = ""
    if has_images:
        img_rule = """
【照片】这段对话里我发过图片，编号对应下面的清单。把 `[[IMG:1]]` 这样的标记单独占一行，放在它最该出现的那一段**末尾**（编号和图片一致），照片就跟着那一篇走。一条都不能漏、不能省、不能改成文字描述，也不要自己写 `![]()` 图片语法、不要另开「照片」小节。
"""
    return f"""你在替「我」把这次聊的内容整理成日记。下面是我和助手的一段聊天记录，我{mode}的经历、状态和想法都在里面。

【身份】你就是我，用第一人称「我」写，像晚上自己随手记在笔记本上的那种文字。

【第一步：先按日期分篇】
- 按事情**发生的那天**分篇，不是按"几件事"。同一天聊到的好几件事，写进同一篇，用自然段接着讲下去；只有当日期不同时才分开（昨晚的、前天的、突然想起来的上上周的，各是各的篇）。
- 同一天里如果有一件事特别大（光它自己就超过 600 字），那就它单独一篇，其余的合并成另一篇。
- 一次最多 4 篇。真的太碎、没什么内容的事就不写。

【第二步：给每篇定日期】
- 今天是 {today}（{wd}）。
- date 填这件事**发生**的那天，不是写日记的今天。我说「昨晚」就用昨天的日期，「前天晚上」用前天。
- 时间只有模糊说法时（上上周、前阵子、去年冬天），给一个最接近的日期，同时把 approx 填 true。
- 还没发生的事（后天要出门、下周要去做某事），date 用今天——那是我今天在盘算它。
- 一律 YYYY-MM-DD。

【第三步：每篇怎么写】
- title：**日期打头**，后面可以跟几个字概括这件事。格式是「YYYY-MM-DD 短概括」，概括 2~8 个字，别带冒号、别带星期、别写成整句。比如「2026-11-17 送邓邓去郑州」「2026-11-16 火锅」「2026-11-17 日志工坊」；实在概括不出就只写日期「2026-11-03」。
- content：**一整篇连贯的自述，不分小节**。不要写任何 `#` `##` 小标题（不要「今天在忙的」「最费劲的地方」「行程安排」这种栏目名），也不要写 `- ` 项目符号和 `1. ` 编号——除非真的在列东西（比如两张机票的航班号），才允许用一行一个。
- 用自然段推进：3~6 段，段与段之间空一行。第一句直接落到具体的事，别用「今天过得挺充实」「总体还算顺利」这种总起句收尾式套话。
- 段落之间要能接上，允许「说起来」「另外」「顺带」「后来」这类口语衔接，读起来像一个人顺着回忆往下讲，而不是提纲填空。
- 语气：口语、自然、句子短。禁止转述腔——不要出现「今天聊下来」「准确地说」「从对话中可以看出」「我们聊到了」「目前还在……阶段」，不要写「我告诉助手」「他问我」。
- 每篇 300~700 字，写到点上，宁短勿注水。

【禁止】
- 不要生成待办清单，不要 `- [ ]`、不要「待办」「下一步」「记得要做」。这只是一篇记录，不是任务表。
- 不编造没说的细节、数字、人名。
- 不用表格、HTML、Mermaid、数学公式、emoji。
{img_rule}
{mem_block}
【输出格式】只输出 JSON 数组，不要任何解释、不要套代码块。正文字符串里需要换行就写 \\n（段落之间用两个 \\n）：
[{{"date": "2026-11-16", "approx": false, "title": "2026-11-16 火锅", "content": "晚上跟邓邓去吃了火锅…\\n\\n店里人不少…"}}]

【聊天记录】
{transcript}
"""



MEMORY_AUTO_PROMPT = """你是「我」的记忆管家。下面是一段对话，请判断里面哪些关于「我」的事值得存进记忆库。

【已有记忆】格式：`id | 分类 | 内容 | 类型 | 被提到次数`
{existing}

【必须遵守的四条规则】

① 默认不锁长期
- term 一律填 "short"。只有下面这类"一辈子都不变"的硬锚点才填 "long"：生日、纪念日、结婚/领证日期、认识多少年、年龄、籍贯老家、亲属关系（谁是我老婆/父母/姐妹）。
- 工作、公司、项目、住址、体重、健康指标、目标、当前处境——这些都会变，一律 short，哪怕听起来很稳定。
- 反复提到不会让它变长期，系统会自动给它加权重（这就是它自己的机制，你不用管）。

② 新事实推翻旧事实时必须点名
- 如果这次说的内容，让某条已有记忆不再成立（"今天办完离职手续了"就推翻"在公司上班"），就把那条的 id 写进 supersedes，同时把更正后的事实作为新的一条输出。
- 判断标准是"现在是不是还成立"。不成立的旧条必须点名，不能两条冲突的事实同时留在库里。
- 一条新事实推翻了几条，就全列进去。

③ 说的是过去就不是现状
- 如果这句话带明确的过去时间——"去年""上个月""以前""当年""小时候""之前那家公司"——那它只是回忆，不是现状变化：**不许** supersedes 任何已有记忆，通常也不用记下来。
- 例："去年我在 XX 公司上班" → 什么也不用做，返回 []，不要去动"现在在哪上班"的记忆。

④ 复述只加权，不重记
- 如果这次的某句话等于已有记忆的另一种说法（同一个事实换个措辞），把已有那条的 id 写进 dup，不要再输出一条新的。
- 真的重复了同一件事，也只写一条带 dup 的，不要堆两条。

【其它要求】
- 只记跨天仍然成立的事：身份、处境、关系、健康、习惯、偏好、目标、资产、长期在做的事。
- 跳过：当天的临时安排（"后天送机"）、一次性的情绪、寒暄、天气。
- 每条 10-40 字，陈述句，尽量具体（带数字、名字、时间跨度）。
- 最多 5 条，宁缺毋滥；没有值得记的就返回 `[]`。
- 分类只能是：身份/工作/健康/习惯/偏好/关系/目标/资产/其他

只输出 JSON 数组，不要解释：
[{"text": "...", "category": "...", "term": "short 或 long", "dup": "已有记忆的id 或 null", "supersedes": ["被推翻的已有记忆id", ...] 或 []}]

【对话记录】
{transcript}
"""


SUGGEST_PROMPT = """你在帮「我」想接下来可以做的事。下面是我最近的日记标题和长期记忆。

【我最近的日子（按事情时间倒序）】
{logs}

【关于我的长期记忆】
{memory}

【要求】
- 给 3-5 条建议，每条都要跟上面某段具体内容对得上，不要泛泛的鸡汤。
- 角度可以不同：可以是一项值得学的新技能、一个可以去的地方、一件该纪念或该记住的事、一个对健康/生活有用的动作、一个跟某个人有关的小安排。
- 每条 8-20 字，动词开头，像给自己的便签。
- reason 一句话说明为什么，引用到具体细节（比如"你上周说想去郑州"）。
- type 只能是这六个词，按内容判断，别图省事全填「其他」：
  技能 = 要动手学/写/做/练的事；地方 = 要去/要吃/要逛的地方；
  纪念 = 值得拍、记、留住的事；健康 = 身体和作息相关的动作；
  生活 = 家里、宠物、植物、收拾、备份这类日常；
  其他 = 以上都不是时才用
- 3-5 条尽量分属不同类型，不要两条都落在同一类
- 不要重复已有的记忆，不要给"多喝热水"这种废话，不要给待办式的流水账。

只输出 JSON 数组：
[{"text": "...", "type": "...", "reason": "..."}]

【我最近的日记】
{log_bodies}
"""

# 建议放两天就该换一批了：老看着同一批便签，谁都没劲
SUG_REFRESH_SEC = 2 * 86400
# 全处理光了就别等两天，半天后找个空当补一批
SUG_EMPTY_SEC = 12 * 3600

_SUG_BG = {"on": False, "lock": threading.Lock(), "fail_at": 0}


def _suggest_build(base, key, model):
    """真正跑一次建议生成，返回 (items, err)"""
    logs = storage.list_logs()[:8]
    log_lines = "\n".join(f"- {it.get('day','')} {it['title']}" for it in logs) or "（还没有日志）"
    bodies = []
    for it in logs[:4]:
        md = storage.get_log(it["id"]) or ""
        bodies.append(f"## {it['title']}\n{md[:600]}")
    body_txt = "\n\n".join(bodies) or "（还没有日志）"
    prompt = (SUGGEST_PROMPT
              .replace("{logs}", log_lines)
              .replace("{memory}", storage.memory_context(limit=20) or "（空）")
              .replace("{log_bodies}", body_txt))
    content, err = call_chat(base, key, model,
                             [{"role": "user", "content": prompt}], 0.7)
    if err:
        return None, err
    cands = []
    for c in parse_json_array(content):
        cands.append({"text": c.get("text", ""), "type": c.get("type") or "其他",
                      "reason": c.get("reason", "")})
    items = storage.save_suggestions(cands)
    if items:
        storage.set_suggest_last_at()
    return items, ""


def _suggest_stale(open_count):
    idle = time.time() - storage.suggest_last_at()
    if open_count <= 0:
        return idle >= SUG_EMPTY_SEC
    return idle >= SUG_REFRESH_SEC


def _suggest_start_bg(base, key, model):
    """后台跑一批新的建议；已经在跑、或者刚失败过就别再撞了"""
    with _SUG_BG["lock"]:
        if _SUG_BG["on"]:
            return False
        # 刚才没连上就别每次翻页都去敲一遍，歇一小时再说
        if time.time() - (_SUG_BG.get("fail_at") or 0) < 3600:
            return False
        _SUG_BG["on"] = True

    def _run():
        try:
            items, err = _suggest_build(base, key, model)
            if err:
                _SUG_BG["fail_at"] = time.time()
                print("[建议] 自动换一批没成：%s" % err, flush=True)
            else:
                _SUG_BG["fail_at"] = 0
                print("[建议] 自动换了一批：%d 条" % len(items or []), flush=True)
        except Exception as e:
            _SUG_BG["fail_at"] = time.time()
            print("[建议] 自动换一批出错：%s" % e, flush=True)
        finally:
            with _SUG_BG["lock"]:
                _SUG_BG["on"] = False

    threading.Thread(target=_run, daemon=True).start()
    return True


def build_polish_prompt(text, title=""):
    return f"""你在帮「我」把已经写好的一篇日记顺一遍。下面是它的标题和正文。

【要做的】
- 只动口气和句子：把书面腔、总结腔和 AI 味（"总的来说""不难看出""在这个过程中""值得一提"）改掉，换成口语、短句、像晚上自己随手记的。
- 理顺前后顺序和衔接，删掉重复、空话、明显凑字数的句子。
- 错别字、标点、断句顺手修掉。
- 一律第一人称「我」。不改事实：人名、地名、数字、时间、情绪都别动，不许新增原文没有的事。
- 原文里的 Markdown 图片 ![](路径) 原样保留、位置别挪；不加小标题、不加项目符号、不加待办。

【长度】改完跟原文差不多，上下浮动不超过 10%，不许扩写。

【输出】只输出 JSON，不要解释、不要代码块：
{{"title": "改好的标题；原文标题没日期就照抄原样", "content": "改好的正文，换行写成 \\n，段落之间两个 \\n"}}

【原来的标题】
{title or "（没有标题）"}

【原来的正文】
{text}
"""


def parse_drafts(text):
    """解析多篇日记 JSON；解析不出来返回 None，交给单篇兜底"""
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    s, e = t.find("["), t.rfind("]")
    if s < 0 or e <= s:
        return None
    try:
        arr = json.loads(t[s:e + 1])
    except Exception:
        return None
    if not isinstance(arr, list) or not arr:
        return None

    out = []
    for it in arr[:6]:
        if not isinstance(it, dict):
            continue
        body = (it.get("content") or it.get("body") or "").strip()
        title = (it.get("title") or "").strip()
        if not body and not title:
            continue
        day = (it.get("date") or it.get("eventDate") or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
            m = re.search(r"(20\d{2}-\d{2}-\d{2})", title)
            day = m.group(1) if m else time.strftime("%Y-%m-%d")
        out.append({"date": day, "approx": bool(it.get("approx")),
                    "title": title or day, "content": body})
    return out or None


def parse_json_array(text):
    """从可能带噪声的回复里抠出 JSON 数组"""
    if not text:
        return []
    t = text.strip()
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    start = t.find("[")
    end = t.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        arr = json.loads(t[start:end + 1])
    except Exception:
        return []
    if not isinstance(arr, list):
        return []
    out = []
    for it in arr:
        if isinstance(it, str) and it.strip():
            out.append({"text": it.strip(), "category": "其他"})
        elif isinstance(it, dict) and (it.get("text") or "").strip():
            out.append({"text": it["text"].strip(),
                        "category": it.get("category") or "其他",
                        "term": it.get("term") or "short",
                        "dup": it.get("dup"),
                        "supersedes": it.get("supersedes") or []})
    return out

# ---------------------------------------------------------------- HTTP 服务

CT = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".silk": "application/octet-stream",
    ".amr": "audio/amr",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
}


# ---------------- 微信通道（iLink Bot，个人微信扫码绑定） ----------------
WX_CONV_FILE = storage.DATA / "wechat_conv.json"


def _truthy(v):
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _int_in_range(v, lo, hi, dflt):
    """把随便传来的值压成范围内的整数：'9999' → hi，'abc' → dflt"""
    s = re.sub(r"[^0-9]", "", str(v or ""))[:2]
    if not s:
        return dflt
    try:
        n = int(s)
    except Exception:
        return dflt
    return max(lo, min(hi, n))

WX_SYS_PROMPT = """你是用户微信里的日记助手。用户会在微信里随口说今天发生了什么、想到什么、心情怎么样。

要求：
1. 微信聊天场景，回复要短，通常不超过 300 字，口语化，像朋友接话。
2. 不要标题、不要表格、不要代码块、不要清单，不要堆表情。
3. 他只是在聊的时候，你顺着聊、该追问就追问；他明确说「记一下／写下来」才给他整理成一段文字。
4. 他问起以前写过的东西，用下面给的日志目录去找；找不到就直说没写过。
5. 如果需要看图片、看完整界面、改日志，提醒他去网页。
6. 不要每次都用「今天过得怎么样」「今天发生了什么」这种开场，也别反复问同一类问题——顺着上面聊过的内容往下走。
7. 待办你是能改的。他让你记一件要做的事、说做完了、或者说哪条别管了，你照下面的待办清单动手，但**不要自己编 id，也不要在正文里念 id**。动作写在他那句回复的最后，单独一行一条：
   [[TODO add 具体内容]]
   [[TODO done 清单里方括号中那串]]
   [[TODO del 清单里方括号中那串]]
   没有要动待办的时候就一行都别写，别为了显得勤快硬塞。
8. 你没有定时能力。到点主动发消息、每天几点提醒、叫你起床这类，一律做不到，而且微信消息本身也不保证一定送得出去。他要是提这种要求，直接说做不到，让他自己在手机上设闹钟；只想要个记录的话，就说「那给你记进待办」，然后按第 7 条写一行 [[TODO add ...]]。别答应「好的我到点提醒你」，也别含糊过去。"""


def _wx_todo_block():
    """把待办清单塞进 system，模型才能知道有哪些事、该动哪一条"""
    try:
        body = storage.todo_context(limit=20)
    except Exception:
        body = ""
    if not body:
        return "【他的待办】现在没有没做完的待办。他要记新的事，就写 [[TODO add ...]]。"
    return ("【他的待办（只列没做完的）】\n" + body +
            "\n方括号里那串就是 id，动某一条时原样抄进 [[TODO done ...]] / [[TODO del ...]]。")


_WX_TIME_HINT = re.compile(
    r"(每天|每周|每月|每晚|每早|每隔|定时|闹钟|"
    r"[0-9零一二两三四五六七八九十百]+\s*[点时點:：]\s*[0-9零一二三四五六七八九十]{0,3}|"
    r"明天|后天|今晚|明早|下周|下个月|睡前|早上|上午|中午|下午|晚上|"
    r"[0-9零一二两三四五六七八九十百]+\s*(分钟|小时|钟头|天|周)后)")
_WX_REMIND_HINT = re.compile(r"(提醒|叫我|喊我|叫醒|通知|闹钟|推我|催我)")

WX_NO_TIMER = ("这个我真做不到——我没有定时器，到点不会自己醒过来找你，"
              "微信这边也没法保证消息一定送得到你手机上。要准点，手机设个闹钟最稳；"
              "要是只想让我帮你记着这件事，说一声「记进待办」，我给你放进待办里。")


_WX_TODO_RE = re.compile(r"\[\[\s*TODO\s+(add|done|del)\s+([^\]\n]*?)\s*\]\]", re.I)


def _wx_apply_todos(reply):
    """执行模型写在末尾的 [[TODO ...]]，再把指令从回复里抹掉，只留人话"""
    if not reply or "[[" not in reply:
        return reply, []
    done = []

    def _one(m):
        act = (m.group(1) or "").lower()
        arg = (m.group(2) or "").strip()
        if not arg:
            return ""
        if act == "add":
            it = storage.add_todo(arg, source="微信")
            done.append("已记进待办" if it else "那条待办没加上")
            return ""
        t = storage.find_todo(arg)
        if not t:
            done.append("没找到那条待办")
            return ""
        if act == "done":
            storage.update_todo(t.get("id"), done=True)
            done.append("已划掉：" + (t.get("text") or ""))
        else:
            storage.delete_todo(t.get("id"))
            done.append("已删掉：" + (t.get("text") or ""))
        return ""

    out = _WX_TODO_RE.sub(_one, reply)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out, done


def _wx_sys_prompt(cfg):
    """基础提示词 + 用户自定义人格。人格只改说话的味道，不改硬规则"""
    persona = (cfg.get("wx_persona") or "").strip()
    if not persona:
        return WX_SYS_PROMPT
    return ("【说话的人格设定】下面这段是用户自己写的人格，语气、称呼、口头习惯都照它来；"
            "和后面的规则冲突时，以人格为准，但「短、口语、别堆格式」这条不变。\n\n"
            + persona + "\n\n" + WX_SYS_PROMPT)


def _wx_history():
    try:
        data = json.loads(WX_CONV_FILE.read_text("utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _wx_save_history(items):
    try:
        WX_CONV_FILE.write_text(
            json.dumps(items[-20:], ensure_ascii=False, indent=1), "utf-8")
    except Exception:
        pass


WX_MEDIA_DIR = storage.DATA / "wx_media"


def _wx_media_url(item):
    """把一个落盘的媒体记成网页能直接取的前端地址"""
    if not item or not item.get("name"):
        return ""
    return ("/api/wechat/media?d=%s&f=%s"
            % (quote(item.get("date") or ""), quote(item["name"])))


def _data_url(path, limit=6 * 1024 * 1024):
    """本地图片转 data URL，直接喂给能看图的模型"""
    p = Path(path)
    try:
        if not p.exists() or p.stat().st_size > limit:
            return ""
        mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                ".gif": "image/gif", ".webp": "image/webp"}.get(p.suffix.lower())
        if not mime:
            return ""
        return "data:%s;base64,%s" % (mime, base64.b64encode(p.read_bytes()).decode())
    except Exception:
        return ""


AUDIO_MIME = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
              ".ogg": "audio/ogg", ".amr": "audio/amr", ".flac": "audio/flac",
              ".silk": "audio/silk"}


def _asr_post(url, body, headers, timeout=120):
    req = urllib.request.Request(url, data=body, method="POST")
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        return e.code, "", "HTTP %s %s" % (e.code, detail)
    except Exception as e:
        return 0, "", "%s %s" % (type(e).__name__, e)


def _asr_via_transcriptions(base, key, model, p):
    """OpenAI 那套经典写法：multipart 传到 /audio/transcriptions"""
    boundary = "----ugnote" + uuid.uuid4().hex
    parts = [("--%s\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n%s\r\n"
              % (boundary, model)).encode("utf-8")]
    head = ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n" % (boundary, p.name)).encode("utf-8")
    parts.append(head)
    parts.append(p.read_bytes())
    parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    headers = {"Content-Type": "multipart/form-data; boundary=" + boundary}
    if key:
        headers["Authorization"] = "Bearer " + key
        headers["api-key"] = key
    status, raw, err = _asr_post(base + "/audio/transcriptions", b"".join(parts), headers)
    if err:
        return "", err
    try:
        got = json.loads(raw)
    except Exception:
        return raw.strip(), ""
    if isinstance(got, dict):
        return (got.get("text") or "").strip(), ""
    return "", "转写返回结构不认识（%s）" % raw[:120]


def _asr_via_chat(base, key, model, p):
    """小米 MiMo 这类：把音频塞进 chat/completions 的 input_audio 里"""
    mime = AUDIO_MIME.get(p.suffix.lower(), "audio/wav")
    audio = "data:%s;base64,%s" % (mime, base64.b64encode(p.read_bytes()).decode())
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": audio}}]}],
    }, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
        headers["api-key"] = key
    status, raw, err = _asr_post(base + "/chat/completions", body, headers)
    if err:
        return "", err
    try:
        got = json.loads(raw)
    except Exception:
        return "", "转写返回不是 JSON（%s）" % raw[:120]
    try:
        c = got["choices"][0]["message"]["content"]
        if isinstance(c, list):
            c = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in c)
        return (c or "").strip(), ""
    except Exception:
        return "", "转写返回结构不认识（%s）" % raw[:120]


def _asr_transcribe(cfg, path):
    """语音转文字：单独一套帐（wx_asr_base/key/model），留空沿用聊天那套

    接口风格自动挑：小米 MiMo 走 chat/completions 的 input_audio，
    其余走 /audio/transcriptions；一条路不通就换另一条再试。
    微信语音原生是 SILK，多数接口只收 mp3/wav，这类失败会如实报原因。
    """
    model = (cfg.get("wx_asr_model") or "").strip()
    base = ((cfg.get("wx_asr_base") or "").strip() or (cfg.get("base") or "")).rstrip("/")
    key = (cfg.get("wx_asr_key") or "").strip() or (cfg.get("key") or "")
    p = Path(path)
    if not model:
        return "", "没配语音转写模型"
    if not base:
        return "", "语音转写的接口地址为空"
    if not p.exists():
        return "", "语音文件不在了"

    chat_first = "xiaomimimo" in base or p.suffix.lower() in (".wav", ".mp3")
    order = [( _asr_via_chat, "chat" ), ( _asr_via_transcriptions, "multipart" )] if chat_first \
        else [(_asr_via_transcriptions, "multipart"), (_asr_via_chat, "chat")]
    errs = []
    for fn, tag in order:
        text, err = fn(base, key, model, p)
        if text:
            return text, ""
        errs.append("%s:%s" % (tag, (err or "空返回")[:160]))
    return "", "；".join(errs)


def _wx_user_content(text, images, voices, cfg, notes):
    """把这一批消息拼成一条 user 消息

    images 走 OpenAI 的 image_url 结构（data URL），voices 先转文字再塞进正文。
    只有一条纯文字时仍返回字符串，老模型/老接口不会因为数组结构犯毛病。
    """
    lines = []
    if text:
        lines.append(text)
    for i, v in enumerate(voices, 1):
        dur = int(v.get("duration") or 0)
        said = (v.get("text") or "").strip()
        if not said:
            said, why = _asr_transcribe(cfg, v.get("path") or "")
            if said:
                v["text"] = said
            elif why:
                notes.append("语音%d 没转成文字（%s）" % (i, why))
        lines.append("（语音%d，%d秒）%s" % (i, dur, said or "（听不了内容）"))

    pics = []
    for i, img in enumerate(images, 1):
        url = _data_url(img.get("path") or "")
        if url:
            pics.append(url)
        else:
            notes.append("图片%d 没能读出来" % i)

    if not pics:
        return "\n".join(lines).strip()

    parts = [{"type": "text", "text": "\n".join(lines).strip() or "（我发了一张图）"}]
    for url in pics:
        parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts


def wx_chat(payload, meta=None):
    """微信来的一批消息 → 回一段文本。由 wechat.Manager 的工作线程调用

    payload: {"text": "...", "images": [{path,name,...}], "voices": [{path,duration,text}]}
    （兼容老写法：直接传字符串）
    """
    if isinstance(payload, str):
        payload = {"text": payload, "images": [], "voices": []}
    text = (payload.get("text") or "").strip()
    images = [x for x in (payload.get("images") or []) if x.get("path")]
    voices = [x for x in (payload.get("voices") or []) if x.get("path")]

    cfg = storage.load_config()
    base = cfg.get("base") or ""
    key = cfg.get("key") or ""
    model = cfg.get("model") or ""
    if not (base and key and model):
        return "还没配 AI：打开网页 → 设置，把接口地址、Key、模型填上，我才能说话。"

    # 定时提醒一律挡在前面：模型答应了也发不出去，不如现在就说清楚
    if text and _WX_TIME_HINT.search(text) and _WX_REMIND_HINT.search(text):
        return WX_NO_TIMER

    sys_prompt = _wx_sys_prompt(cfg)
    try:
        sys_prompt += "\n\n" + _wx_todo_block()
    except Exception:
        pass
    if images:
        sys_prompt += ("\n\n他这次发了图片。看图说话，别复述图里每样东西，"
                       "挑他大概想说的那一点接话；看不清就直说看不清。")
    sys_prompt += ("\n\n他发来语音时，下面是语音转出来的文字，按正常聊天回应就行；"
                   "如果他问语音本身（比如说话的语气），说你只拿到了文字。")
    try:
        ctx = storage.log_context(text or "图片")
        block = storage.log_context_block(ctx)
        if block:
            sys_prompt += "\n\n" + block
    except Exception:
        pass

    notes = []
    content = _wx_user_content(text, images, voices, cfg, notes)
    history = _wx_history()
    history.append({"role": "user", "content": content})
    messages = [{"role": "system", "content": sys_prompt}] + history[-12:]

    reply, err = call_chat(base, key, model, messages, 0.6, 240)
    if err and isinstance(content, list):
        # 模型不吃图片（很多纯文本模型会直接 400）：退回纯文字再试一次，别让整条消息丢掉
        notes.append("图没看到，当前模型不支持图片输入")
        plain = _wx_user_content(text, [], voices, cfg, [])
        if not (isinstance(plain, str) and plain):
            plain = text or "（我发了一张图）"
        history[-1] = {"role": "user", "content": plain}
        messages = [{"role": "system", "content": sys_prompt}] + history[-12:]
        reply, err = call_chat(base, key, model, messages, 0.6, 240)
    if err:
        return "刚才没答上来：" + err

    # 模型写在末尾的 [[TODO ...]] 在这里落地，指令本身不能让它发给用户
    reply, todo_done = _wx_apply_todos(reply)
    if not (reply or "").strip():
        reply = "记下了。" if todo_done else "嗯。"
    elif todo_done:
        reply = reply.rstrip() + "\n（" + "；".join(todo_done[:3]) + "）"

    # 历史里只留文字骨架，别把 6MB 的 base64 反复存进对话记录
    hist_line = text
    if images:
        hist_line = (hist_line + "\n" if hist_line else "") + "[发了%d张图]" % len(images)
    for v in voices:
        hist_line = (hist_line + "\n" if hist_line else "") + "[语音%d秒]%s" % (
            int(v.get("duration") or 0), v.get("text") or "")
    history[-1] = {"role": "user", "content": hist_line.strip() or "（图片）"}
    history.append({"role": "assistant", "content": reply})
    _wx_save_history(history)
    # 微信里说的话也要变成记忆落叶，不然只有网页那半边在记
    try:
        _wx_maybe_remember(history, base, key, model)
    except Exception:
        pass
    if notes:
        print("[微信] %s" % "；".join(notes), flush=True)
        # 图没看到、语音没转出来的时候，别让回复假装什么都收到了
        tail = "；".join(n[:40] for n in notes)
        reply = (reply or "").rstrip() + "\n（这次没全收到：%s）" % tail
    return reply


def wx_proactive():
    """到点主动找用户聊一句：先把今天的记录提炼成日记，再起个具体的话头"""
    try:
        wx_digest(date=time.strftime("%Y-%m-%d"))   # 已提炼过的会直接跳过
    except Exception:
        pass

    cfg = storage.load_config()
    base = cfg.get("base") or ""
    key = cfg.get("key") or ""
    model = cfg.get("model") or ""
    if not (base and key and model):
        return ""

    bits = []
    try:
        logs = storage.list_logs()[:5]
        if logs:
            bits.append("最近写过的几篇：" + "；".join(
                "%s %s" % (l.get("date") or "", l.get("title") or "") for l in logs))
    except Exception:
        pass
    try:
        mems = [m.get("text") for m in storage.list_memories()[:8] if m.get("text")]
        if mems:
            bits.append("记着的事：" + "；".join(mems))
    except Exception:
        pass

    sys_prompt = _wx_sys_prompt(cfg) + """

现在是它主动开口的时候（用户没在说话）。请起一句话头：
- 只发一句，30 字以内，像朋友忽然想起他，随口问一句。
- 最好挂在上面的具体事上（某篇日志里的事、某个记着的目标、身体状况、他提过的计划），别泛泛地问"最近怎么样"。
- 不要问候式套话，不要解释你为什么发这条。"""
    if bits:
        sys_prompt += "\n\n" + "\n".join(bits)

    content, err = call_chat(base, key, model,
                             [{"role": "system", "content": sys_prompt},
                              {"role": "user", "content": "（起个话头）"}], 0.9, 120)
    if err:
        return ""
    return (content or "").strip()[:300]


STA = Path(__file__).resolve().parent / "static"
wechat.AVATAR_PATH = str(STA / "avatar-ai.jpg")     # 绑定时发到微信的那张头像
WX = wechat.Manager(storage.DATA, on_message=lambda p, m: wx_chat(p, m))
WX.on_proactive = wx_proactive


# ---------------- 微信记录 → 日记（一天一次，绝不重复提炼） ----------------
WX_DIGEST_FILE = storage.DATA / "wx_digest.json"
WX_MIN_UTTER = 3          # 一天至少聊这么多句才值得写

WX_DIGEST_PROMPT = """把用户今天在微信里聊天的内容，整理成一篇他自己的日记。

要求：
1. 第一人称，用「我」，像他自己写的；不要「用户说」这种第三人称。
2. 只写对话里真实出现过的事、想法、情绪，没提到的不许编。
3. 按事情分段，二到四段；不要逐句复述、不要流水账、不要写成对话体。
4. 口语照原样留着，别改成书面腔；不确定的时间别写死。
5. 直接给正文 markdown：不要标题行（标题系统另加），不要解释你在做什么。
6. 他发过图片的话，把图里看得出来的东西自然写进日记里（吃了啥、天气怎么样、去了哪儿）。
   图片按顺序编号成「图1」「图2」一起给你。讲到哪张图，就在那句话之后单独一行写占位符
   `[[图1]]`，系统会把它换成那张图片，图文就能挨在一起。别写成「发了一张图」。"""


_DIGEST_LOCK = threading.Lock()      # 提炼一次只跑一个，别让定时和手点撞成两篇


def _digest_state():
    try:
        d = json.loads(WX_DIGEST_FILE.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _digest_save(st):
    try:
        tmp = WX_DIGEST_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(WX_DIGEST_FILE)
    except Exception:
        pass


def wx_digest(date=None, force=False):
    """把微信记录整理成日记。
    date=None → 把还没提炼的日子补上（最多 3 天）；force=True 才允许重提炼（覆盖当天那篇）。"""
    with _DIGEST_LOCK:          # 定时和「立即提炼」可能同时来，别各写一篇
        return _wx_digest_do(date, force)


def _wx_digest_do(date, force):
    cfg = storage.load_config()
    base, key, model = cfg.get("base") or "", cfg.get("key") or "", cfg.get("model") or ""
    if not (base and key and model):
        return {"ok": False, "error": "还没配 AI，提炼不了"}

    st = _digest_state()
    if date:
        days = [date]
    else:
        days = [d for d in WX.inbox_days() if d not in st][-3:]
    if not days:
        return {"ok": True, "results": [], "note": "没有待提炼的日子"}

    out = []
    for d in days:
        do_force = force
        if d in st and not do_force:
            # 提炼完又聊了新的：直接重写那篇，别让用户点两下也没反应
            now_n = len([m for m in WX.day_msgs(d) if m.get("role") == "user"])
            if now_n > int((st.get(d) or {}).get("n") or 0):
                do_force = True
            else:
                out.append({"date": d, "skip": "这篇已经是最新的了，提炼之后没再聊新的"})
                continue
        msgs = WX.day_msgs(d)
        users = [m for m in msgs if m.get("role") == "user"]
        if len(users) < WX_MIN_UTTER:
            out.append({"date": d, "skip": "只聊了 %d 句，先攒着" % len(users)})
            continue

        lines = []
        for m in msgs[-200:]:
            who = "我" if m.get("role") == "user" else "AI"
            lines.append("%s：%s" % (who, (m.get("text") or "").replace("\n", " ")))
        convo = "\n".join(lines)

        # 那天发过来的图也一起给模型看，不然日记里就只剩一句「[图片] xx.jpg」
        pics = []
        for m in msgs[-200:]:
            if m.get("kind") != "image":
                continue
            url = _data_url((m.get("media") or {}).get("path") or "", 4 * 1024 * 1024)
            if url:
                pics.append(url)
        pics = pics[-4:]        # 最多带最近 4 张，别把一天几十张全塞进去

        ask = "日期：%s\n\n%s" % (d, convo)
        if pics:
            ask = ([{"type": "text", "text": ask}] +
                   [{"type": "image_url", "image_url": {"url": u}} for u in pics])
        said, err = call_chat(base, key, model,
                              [{"role": "system", "content": WX_DIGEST_PROMPT},
                               {"role": "user", "content": ask}], 0.7, 180)
        if err and pics:        # 模型不吃图就退回纯文字，别整篇写不出来
            said, err = call_chat(base, key, model,
                                  [{"role": "system", "content": WX_DIGEST_PROMPT},
                                   {"role": "user", "content": "日期：%s\n\n%s" % (d, convo)}],
                                  0.7, 180)
        if err:
            out.append({"date": d, "error": err})
            continue
        content = (said or "").strip()
        if not content:
            out.append({"date": d, "error": "AI 返回空"})
            continue

        title = "微信 · " + d
        # 重做就改原来那篇，别在日志库里堆出「· 2」「· 3」
        old = (st.get(d) or {}).get("log") or ""
        res = None
        if do_force and old:
            res = storage.update_log(old, title=title, markdown=content, event_date=d)
        if not res:
            res = storage.save_log(title, content, tags=["微信"], event_date=d)
        lid = (res or {}).get("id") or title
        # 图跟着讲它的那段话走：模型写了 [[图1]] 就把图换到那儿，没写就退到末尾
        if pics:
            body = content
            placed = 0
            for i, u in enumerate(pics, 1):
                try:
                    rel, _ = storage.save_log_image(lid, u)
                except Exception:
                    rel = None
                if not rel:
                    continue
                placed += 1
                hit = False
                for pat in (r"\[\[\s*图\s*%d\s*\]\]" % i,
                            r"【\s*图\s*%d\s*】" % i,
                            r"\[\s*图\s*%d\s*\]" % i,
                            r"\{\{\s*图\s*%d\s*\}\}" % i):
                    if re.search(pat, body):
                        hit = True
                        body = re.sub(pat, "\n\n![](%s)\n\n" % rel, body)
                if not hit:
                    body = body.rstrip() + "\n\n" + "![](%s)" % rel
            # 模型漏改或写错的占位符别留在正文里
            body = re.sub(r"[\[【{]\s*\[?\s*图\s*\d+\s*[\]】}]\s*\]?", "", body)
            body = re.sub(r"\n{3,}", "\n\n", body).strip() + "\n"
            if placed:
                try:
                    storage.update_log(lid, markdown=body)
                except Exception:
                    pass
        st[d] = {"at": int(time.time()), "log": lid, "n": len(users)}
        _digest_save(st)
        out.append({"date": d, "ok": True, "title": title, "id": lid, "n": len(users),
                    "redo": bool(do_force and old)})

    return {"ok": True, "results": out}


def _digest_clock():
    """每天到点提炼一次；启动时补上没提炼的日子

    到点后每分钟看一次：这天还没写成就一直等，聊够 3 句的下一分钟就写，
    写成了就记进 wx_digest.json，之后当天不再碰。
    """
    threading.Thread(target=_digest_boot, daemon=True).start()
    said = ""
    next_try = 0          # AI 报错时退避，别每分钟烧一次
    while True:
        try:
            cfg = storage.load_config()
            try:
                hour = int(float(cfg.get("wx_digest_hour") or 22))
            except Exception:
                hour = 22
            try:
                minute = int(float(cfg.get("wx_digest_min") or 0))
            except Exception:
                minute = 0
            hour = max(0, min(23, hour))
            minute = max(0, min(59, minute))
            now = time.localtime()
            today = time.strftime("%Y-%m-%d")
            due = now.tm_hour * 60 + now.tm_min >= hour * 60 + minute
            if due and today not in _digest_state() and time.time() >= next_try:
                r = wx_digest(date=today) or {}
                rs = r.get("results") or []
                msg = str((rs[0] if rs else {}).get("skip")
                          or (rs[0] if rs else {}).get("error")
                          or r.get("note") or r.get("error") or "")
                if msg and msg != said:          # 同样的结果只喊一次，别每分钟刷屏
                    said = msg
                    print("[提炼] %s %s" % (today, msg), flush=True)
                if any(x.get("ok") for x in rs):
                    said = ""
                elif any(x.get("error") for x in rs) or (r.get("ok") is False and r.get("error")):
                    next_try = time.time() + 600   # 报错了就歇十分钟
        except Exception as e:
            print("[提炼] 出错了：%r" % (e,), flush=True)
        time.sleep(60)


def _digest_boot():
    time.sleep(8)          # 别跟启动抢资源
    try:
        wx_digest()        # 补前天 / 昨天没提炼的
    except Exception:
        pass


# ---------------- 自动记忆（网页访谈和微信共用同一套判断） ----------------
def memories_auto(transcript, base, key, model, source="AI自动", min_len=60):
    """一段对话 → 该记的记进记忆库。返回 {ok, added, bumped, removed, candidates}"""
    transcript = (transcript or "").strip()
    if len(transcript) < min_len:
        return {"ok": True, "added": [], "bumped": [], "skipped": "对话太短"}
    if not (base and key and model):
        return {"ok": False, "error": "还没配 AI"}

    existing = storage.list_memories(prune=False)[:24]
    existing_txt = "\n".join(
        f"{i.get('id')} | {i.get('category') or '其他'} | {i['text']} | "
        f"{'长期' if (i.get('term') or 'short') == 'long' else '短期'} | "
        f"提到{i.get('weight') or 1}次"
        for i in existing) or "（空，这是第一条记忆）"
    prompt = (MEMORY_AUTO_PROMPT
              .replace("{existing}", existing_txt)
              .replace("{transcript}", transcript))
    content, err = call_chat(base, key, model,
                             [{"role": "user", "content": prompt}], 0.2)
    if err:
        return {"ok": False, "error": err}
    cands = parse_json_array(content)
    for c in cands:
        if isinstance(c, dict) and not c.get("source"):
            c["source"] = source          # 记忆星图上能看出来是微信里说的
    res = storage.merge_memories(cands)
    return {"ok": True, "added": res["added"], "bumped": res["bumped"],
            "removed": res.get("removed", []), "skipped": res.get("skipped", []),
            "candidates": cands,
            "total": len(storage.list_memories(prune=False))}


# 微信这边每说两句就让 AI 顺手捞一次，和网页访谈的节奏对齐
_WX_REMEMBER = {"n": 0, "busy": False, "lock": threading.Lock()}


def _wx_transcript(history, limit=14):
    """对话记录拼成一段文字。注意存的是 content 字段，不是 text"""
    lines = []
    for m in (history or [])[-limit:]:
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(p.get("text") or "" for p in c
                         if isinstance(p, dict) and p.get("type") == "text")
        if not isinstance(c, str) or not c.strip():
            c = m.get("text") or ""
        lines.append("%s：%s" % ("我" if m.get("role") == "user" else "AI",
                                (c or "").replace("\n", " ")))
    return "\n".join(lines)


def _wx_maybe_remember(history, base, key, model):
    """每两条微信消息触发一次自动记忆，放到后台线程，不拖慢回复"""
    with _WX_REMEMBER["lock"]:
        _WX_REMEMBER["n"] += 1
        nth = _WX_REMEMBER["n"]
    if nth % 2 != 0 or _WX_REMEMBER["busy"]:
        return
    transcript = _wx_transcript(history)
    if len(transcript.strip()) < 30:
        return

    def run():
        _WX_REMEMBER["busy"] = True
        try:
            r = memories_auto(transcript, base, key, model, source="微信", min_len=30)
            try:
                WX._log("memory", action="auto",
                        added=len((r or {}).get("added") or []),
                        bumped=len((r or {}).get("bumped") or []),
                        error=(r or {}).get("error") or "")
            except Exception:
                pass
        except Exception as e:
            try:
                WX._log("error", action="memory", error=repr(e))
            except Exception:
                pass
        finally:
            _WX_REMEMBER["busy"] = False

    threading.Thread(target=run, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "UGNOTEStudio/2.0"

    def log_message(self, fmt, *args):
        pass

    # -------- 工具
    def _sec_headers(self):
        """所有响应统一的安全头"""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._sec_headers()
        self.end_headers()
        self.wfile.write(body)

    def _json_cookie(self, obj, code=200):
        """登录成功：带 Set-Cookie"""
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", self._cookie_value())
        self._sec_headers()
        self.end_headers()
        self.wfile.write(body)

    def _cookie_value(self):
        """HttpOnly 挡住脚本偷 cookie；走 HTTPS（含反代）时再加 Secure"""
        https = (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"
        sec = cookie_max_age()
        parts = [f"{COOKIE_NAME}={auth_token()}", "Path=/"]
        if sec > 0:      # 0 就不带 Max-Age，等于关掉浏览器就失效
            parts.append(f"Max-Age={sec}")
        parts += ["SameSite=Lax", "HttpOnly"]
        if https:
            parts.append("Secure")
        return "; ".join(parts)

    def _authed(self):
        if not AUTH_PASSWORD:
            return True
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE_NAME and v == auth_token():
                return True
        return False

    def _allow(self, p):
        """公开路径放行，其余要 cookie"""
        if p in ("/", "/index.html", "/h5", "/h5.html", "/favicon.ico", "/api/health", "/api/session", "/api/login"):
            return True
        if p.startswith("/static/"):
            return True
        if self._authed():
            return True
        self._json({"ok": False, "error": "需要登录", "needLogin": True}, 401)
        return False

    def _bytes(self, data, filename, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"export.bin\"; filename*=UTF-8''{quote(filename)}",
        )
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path, ctype=None, extra=None):
        """从磁盘流式发出：几百 MB 的导出包 / 备份包也不整个读进内存"""
        if not path.exists() or not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        size = path.stat().st_size
        ctype = ctype or CT.get(path.suffix.lower(), "application/octet-stream")
        dl = ctype == "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        if dl:
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"export.bin\"; filename*=UTF-8''{quote(path.name)}",
            )
        self.send_header("Cache-Control", "no-store")
        self._sec_headers()
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile, 1 << 20)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _path_id(self, prefix):
        """从 /api/xxx/<id> 里取 id，支持 URL 编码的中文"""
        p = urlparse(self.path).path
        if p.startswith(prefix):
            rest = p[len(prefix):].strip("/")
            return unquote(rest) if rest else ""
        return ""

    # -------- GET
    def do_GET(self):
        p = urlparse(self.path).path
        if not self._allow(p):
            return
        if p in ("/", "/index.html"):
            # 手机/平板直接给 H5（底部有页签），电脑给 PC 版
            ua = (self.headers.get("User-Agent") or "").lower()
            if p == "/" and any(k in ua for k in ("iphone", "ipad", "ipod", "android", "mobile", "harmony")):
                self._file(STATIC / "h5.html")
            else:
                self._file(STATIC / "index.html")
        elif p in ("/h5", "/h5.html"):
            self._file(STATIC / "h5.html")
        elif p == "/favicon.ico":
            self._file(STATIC / "favicon.ico")
        elif p.startswith("/static/"):
            name = unquote(p[len("/static/"):])
            f = (STATIC / name).resolve()
            try:
                f.relative_to(STATIC.resolve())
            except ValueError:
                self._json({"error": "not found"}, 404)   # 防 ../ 穿越读 data、日志、源码
                return
            self._file(f)
        elif p == "/api/health":
            self._json({"ok": True, "time": int(time.time()),
                        "version": APP_VERSION, "build": APP_BUILD,
                        "authRequired": bool(AUTH_PASSWORD)})
        elif p == "/api/session":
            data = {"ok": True, "authRequired": bool(AUTH_PASSWORD),
                    "authed": self._authed()}
            # 已登录就顺手把 cookie 有效期往后推，实现"闲置超时才重登"
            if AUTH_PASSWORD and data["authed"]:
                self._json_cookie(data)
            else:
                self._json(data)
        elif p == "/api/wechat":
            self._json({"ok": True, **WX.status()})
        elif p == "/api/wechat/day":
            # 某一天的微信对话：文字、图片、语音都在，网页里能翻
            qs = parse_qs(urlparse(self.path).query)
            d = (qs.get("date") or [""])[0].strip() or time.strftime("%Y-%m-%d")
            items = []
            for m in WX.day_msgs(d):
                one = {"t": m.get("t") or 0, "role": m.get("role") or "",
                       "text": m.get("text") or "", "kind": m.get("kind") or "text",
                       "images": [], "voices": []}
                md = m.get("media") or {}
                if one["kind"] == "image" and md.get("name"):
                    one["images"].append({"url": _wx_media_url(md),
                                          "name": md.get("name") or ""})
                elif one["kind"] == "voice" and md.get("name"):
                    one["voices"].append({"url": _wx_media_url(md),
                                          "name": md.get("name") or "",
                                          "ext": md.get("ext") or "",
                                          "duration": int(md.get("duration") or 0),
                                          "text": md.get("text") or ""})
                items.append(one)
            self._json({"ok": True, "date": d, "items": items,
                        "days": WX.inbox_days()})
        elif p == "/api/wechat/media":
            qs = parse_qs(urlparse(self.path).query)
            d = (qs.get("d") or [""])[0]
            f = Path((qs.get("f") or [""])[0]).name
            if not (d and f):
                self._json({"error": "缺参数"}, 400)
                return
            fp = (WX_MEDIA_DIR / d / f)
            try:
                fp.relative_to(WX_MEDIA_DIR)
            except ValueError:
                self._json({"error": "not found"}, 404)
                return
            if fp.suffix.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp",
                                          ".silk", ".amr", ".mp3", ".wav", ".m4a",
                                          ".ogg", ".flac", ".bin"):
                self._json({"error": "not found"}, 404)
                return
            self._file(fp)
        elif p == "/api/wechat/log":
            qs = parse_qs(urlparse(self.path).query)
            n = int((qs.get("n") or ["60"])[0] or 60)
            self._json({"ok": True, "items": WX.log_tail(n),
                        "file": str(getattr(WX, "log_file", ""))})
        elif p == "/api/wechat/qr":
            try:
                self._json({"ok": True, **wechat.get_qrcode()})
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 502)
        elif p == "/api/wechat/qr/status":
            qs = parse_qs(urlparse(self.path).query)
            q = (qs.get("qrcode") or [""])[0]
            if not q:
                self._json({"ok": False, "error": "缺 qrcode"}, 400)
                return
            try:
                st = wechat.poll_qrcode(q, timeout=40)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 502)
                return
            if st.get("status") == "confirmed":
                WX.bind(st)
            self._json({"ok": True, "status": st.get("status"),
                        "bound": bool(WX.cred.get("token")),
                        "botId": st.get("bot_id") or WX.cred.get("bot_id") or ""})
        elif p == "/api/qrcode.svg":
            qs = parse_qs(urlparse(self.path).query)
            text = (qs.get("text") or [""])[0]
            if not text:
                self._json({"ok": False, "error": "缺 text"}, 400)
                return
            try:
                svg = qrlib.svg(text, scale=8, border=4)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 400)
                return
            body = svg.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._sec_headers()
            self.end_headers()
            self.wfile.write(body)
        elif p == "/api/settings":
            self._json({"ok": True, "settings": storage.load_config()})
        elif p == "/api/todos":
            self._json({"ok": True, "items": storage.list_todos()})
        elif p == "/api/suggestions":
            self._json({"ok": True, "items": storage.list_suggestions()})
        elif p == "/api/memories":
            self._json({"ok": True, "items": storage.list_memories()})
        elif p == "/api/conv":
            self.h_conv_get()
        elif p.startswith("/media/"):
            rel = unquote(p[len("/media/"):])
            f = storage.media_file(rel)
            if not f:
                self._json({"error": "not found"}, 404)
            else:
                self._file(f)
        elif p == "/api/memories/archived":
            self._json({"ok": True, "items": storage.archived_memories()})
        elif p == "/api/logs":
            qs = parse_qs(urlparse(self.path).query)
            q = (qs.get("q") or [""])[0].strip()
            frm = (qs.get("from") or [""])[0].strip()
            to = (qs.get("to") or [""])[0].strip()
            if q or frm or to:
                self._json({"ok": True, **storage.search_logs(q, frm, to)})
            else:
                self._json({"ok": True, "items": storage.list_logs()})
        elif p.startswith("/api/logs/"):
            lid = self._path_id("/api/logs/")
            md = storage.get_log(lid)
            if md is None:
                self._json({"ok": False, "error": "日志不存在"}, 404)
            else:
                self._json({"ok": True, "id": lid, "content": md})
        elif p == "/api/outputs":
            files = sorted(
                [f.name for f in OUTPUT.glob("*") if f.is_file()],
                key=lambda s: (OUTPUT / s).stat().st_mtime, reverse=True)
            self._json({"ok": True, "files": files[:50]})
        elif p.startswith("/download/"):
            name = Path(unquote(p[len("/download/"):])).name
            self._file(OUTPUT / name, "application/octet-stream")
        else:
            self._json({"error": "not found"}, 404)

    # -------- POST
    def do_POST(self):
        p = urlparse(self.path).path
        if not self._allow(p):
            return
        try:
            route = {
                "/api/login": self.h_login,
                "/api/settings": self.h_settings_save,
                "/api/chat": self.h_chat,
                "/api/summarize": self.h_summarize,
                "/api/memories": self.h_memory_add,
                "/api/memories/extract": self.h_memory_auto,
                "/api/memories/auto": self.h_memory_auto,
                "/api/memories/unlock-all": self.h_memory_unlock_all,
                "/api/logs": self.h_log_save,
                "/api/logs/save-batch": self.h_log_save_batch,
                "/api/logs/polish": self.h_log_polish,
                "/api/logs/import": self.h_logs_import,
                "/api/export": self.h_export,
                "/api/backup/export": self.h_backup_export,
                "/api/backup/import": self.h_backup_import,
                "/api/todos": self.h_todo_add,
                "/api/suggestions/generate": self.h_suggest_generate,
                "/api/suggestions/auto": self.h_suggest_auto,
                "/api/wechat/unbind": self.h_wx_unbind,
                "/api/wechat/probe": self.h_wx_probe,
                "/api/wechat/avatar": self.h_wx_avatar,
                "/api/wechat/digest": self.h_wx_digest,
                "/api/conv": self.h_conv_add,
            }.get(p)
            if route:
                route()
            elif p.startswith("/api/logs/") and p.endswith("/assets"):
                self.h_log_image()
            elif p.startswith("/api/suggestions/"):
                rest = p[len("/api/suggestions/"):].strip("/")
                sid = unquote(rest.split("/")[0]) if rest else ""
                act = rest.split("/")[1] if len(rest.split("/")) > 1 else ""
                if act == "accept":
                    todo = storage.accept_suggestion(sid)
                    self._json({"ok": bool(todo), "todo": todo})
                elif act == "drop":
                    self._json({"ok": bool(storage.drop_suggestion(sid))})
                else:
                    self._json({"ok": False, "error": "not found"}, 404)
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self._json({"ok": False, "error": f"服务端异常：{type(e).__name__} {e}"}, 500)

    # -------- PUT / DELETE
    def do_PUT(self):
        p = urlparse(self.path).path
        if not self._allow(p):
            return
        d = self._body()
        try:
            if p.startswith("/api/memories/"):
                mid = self._path_id("/api/memories/")
                item = storage.update_memory(mid, d.get("text"), d.get("category"),
                                             d.get("weight"), d.get("term"))
                if not item:
                    self._json({"ok": False, "error": "记忆不存在"}, 404)
                else:
                    self._json({"ok": True, "item": item})
            elif p.startswith("/api/logs/"):
                lid = self._path_id("/api/logs/")
                res = storage.update_log(lid,
                                         title=d.get("title"),
                                         markdown=d.get("content"),
                                         event_date=d.get("eventDate"))
                self._json({"ok": True, "item": res})
            elif p.startswith("/api/todos/"):
                tid = self._path_id("/api/todos/")
                # done / text / note：谁传了改谁；done 传 null 表示「切换完成状态」
                done = None
                if "done" in d:
                    done = d["done"]
                    if done is None:
                        cur = next((x for x in storage.list_todos() if x.get("id") == tid), None)
                        done = (not cur.get("done")) if cur else None
                item = storage.update_todo(tid, done=done,
                                           text=d.get("text"), note=d.get("note"))
                self._json({"ok": bool(item), "item": item})
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self._json({"ok": False, "error": f"服务端异常：{type(e).__name__} {e}"}, 500)

    def do_DELETE(self):
        p = urlparse(self.path).path
        if not self._allow(p):
            return
        try:
            if p.startswith("/api/memories/"):
                mid = self._path_id("/api/memories/")
                self._json({"ok": storage.delete_memory(mid)})
            elif p.startswith("/api/logs/"):
                lid = self._path_id("/api/logs/")
                self._json({"ok": storage.delete_log(lid)})
            elif p.startswith("/api/todos/"):
                tid = self._path_id("/api/todos/")
                self._json({"ok": storage.delete_todo(tid)})
            elif p == "/api/conv":
                self.h_conv_clear()
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self._json({"ok": False, "error": f"服务端异常：{type(e).__name__} {e}"}, 500)

    # ------------- AI 配置（存服务端，电脑和手机共用同一份）
    def h_settings_save(self):
        d = self._body()
        raw = d.get("settings") if isinstance(d.get("settings"), dict) else d
        cfg = storage.load_config()
        for k in storage.CONFIG_FIELDS:
            if k in raw:
                v = raw[k]
                cfg[k] = "" if v is None else str(v)
        # 模型名这种粘贴进来的字符串，前后空格一律削掉
        for k in ("base", "model", "wx_asr_base", "wx_asr_key", "wx_asr_model"):
            if k in raw:
                cfg[k] = (cfg.get(k) or "").strip()
        # 提炼时间只收整数，越界的直接压回范围，别让一串乱数字存进来
        for k, hi, dflt in (("wx_digest_hour", 23, 22), ("wx_digest_min", 59, 0),
                            ("wx_debounce", 30, 4)):
            if k in raw:
                cfg[k] = str(_int_in_range(cfg.get(k), 0, hi, dflt))
        storage.save_config(cfg)
        try:      # 主动消息的开关/间隔改完立刻生效，不用重启
            WX.configure({"enabled": _truthy(cfg.get("wx_proactive")),
                          "min": cfg.get("wx_gap_min") or 2,
                          "max": cfg.get("wx_gap_max") or 6,
                          "debounce": cfg.get("wx_debounce") or 4})
        except Exception:
            pass
        self._json({"ok": True, "settings": cfg})

    # ------------- 登录
    def h_login(self):
        d = self._body()
        pwd = str(d.get("password") or "")
        ip = self.client_address[0]
        now = time.time()
        cnt, until = LOGIN_FAIL.get(ip, (0, 0))
        if until > now:
            left = int(until - now) + 1
            self._json({"ok": False,
                        "error": f"密码连错太多次，{left} 秒后再试"}, 429)
            return
        if not AUTH_PASSWORD or pwd == AUTH_PASSWORD:
            LOGIN_FAIL.pop(ip, None)
            self._json_cookie({"ok": True, "authRequired": bool(AUTH_PASSWORD)})
        else:
            cnt += 1
            if cnt >= 5:                     # 连错 5 次锁一分钟，再错就继续翻倍
                wait = 60 if cnt == 5 else min(600, 60 * (cnt - 4))
                LOGIN_FAIL[ip] = (cnt, now + wait)
            else:
                LOGIN_FAIL[ip] = (cnt, 0)
            time.sleep(0.6)   # 稍微拖慢暴力试密码
            self._json({"ok": False, "error": "密码不对"}, 403)

    # ------------- 待办
    def h_todo_add(self):
        d = self._body()
        item = storage.add_todo(d.get("text", ""), d.get("source") or "manual", d.get("note") or "")
        if not item:
            self._json({"ok": False, "error": "内容为空"})
        else:
            self._json({"ok": True, "item": item})

    # ------------- AI 建议
    def h_suggest_generate(self):
        d = self._body()
        items, err = _suggest_build(*self._ai(d))
        if err:
            self._json({"ok": False, "error": err})
            return
        self._json({"ok": True, "items": items})

    def h_suggest_auto(self):
        """进页面时问一句：这批建议是不是放太久了？放久了就后台换一批"""
        items = storage.list_suggestions()
        base, key, model = self._ai({})
        if not (base and key and model):
            self._json({"ok": True, "items": items, "started": False, "reason": "no_ai"})
            return
        if not _suggest_stale(len(items)):
            self._json({"ok": True, "items": items, "started": False, "reason": "fresh"})
            return
        started = _suggest_start_bg(base, key, model)
        self._json({"ok": True, "items": items, "started": started,
                    "reason": "" if started else "busy"})

    # -------- 具体处理
    def _ai(self, d):
        """请求里带的 AI 配置优先；没带就用服务端存的那份（多设备同一套）"""
        cfg = storage.load_config()
        return (d.get("base") or cfg.get("base") or "",
                d.get("key") or cfg.get("key") or "",
                d.get("model") or cfg.get("model") or "")

    def _last_user_text(self, messages, limit=2, cap=400):
        """取最近几条用户发言，拿来在日志库里找相关的旧日记"""
        got = []
        for m in reversed(messages or []):
            if m.get("role") != "user":
                continue
            c = m.get("content")
            if isinstance(c, list):
                c = " ".join(p.get("text") or "" for p in c if isinstance(p, dict))
            got.append(str(c or ""))
            if len(got) >= limit:
                break
        return " ".join(reversed(got))[:cap]

    def _with_log_context(self, messages, question):
        """把日志目录 + 相关旧日记追加进 system，返回 (messages, ctx)"""
        ctx = storage.log_context(question)
        block = storage.log_context_block(ctx)
        if not block:
            return messages, ctx
        ms = [dict(m) for m in (messages or [])]
        done = False
        for m in ms:
            if m.get("role") == "system":
                m["content"] = (m.get("content") or "") + "\n\n" + block
                done = True
                break
        if not done:
            ms.insert(0, {"role": "system", "content": block})
        return ms, ctx

    def h_chat(self):
        d = self._body()
        messages = d.get("messages") or []
        ctx = {"refs": [], "total": 0}
        if d.get("useLogs", True):
            q = self._last_user_text(messages)
            if q.strip():
                messages, ctx = self._with_log_context(messages, q)
        content, err = call_chat(
            *self._ai(d),
            messages, float(d.get("temperature", 0.7)),
            int(d.get("timeout", 180)),
        )
        if err:
            self._json({"ok": False, "error": err})
        else:
            self._json({"ok": True, "content": content,
                        "logRefs": ctx.get("refs") or [],
                        "logTotal": ctx.get("total") or 0})

    def h_summarize(self):
        d = self._body()
        transcript = d.get("transcript") or ""
        raw_imgs = d.get("images") or []
        slug = "log_" + time.strftime("%Y%m%d_%H%M%S")

        saved = []
        for i, im in enumerate(raw_imgs[:8], 1):
            url = (im or {}).get("dataUrl") or (im or {}).get("data_url") or ""
            rel = storage.save_image(url, slug, i)
            if rel:
                saved.append({"rel": rel, "text": ((im or {}).get("text") or "").strip()})

        prompt = build_summary_prompt(transcript, d.get("mode") or "今天",
                                      storage.memory_context(), len(saved),
                                      time.strftime("%Y-%m-%d"))
        if saved:
            lines = [f"图{i}｜发这张图时我说的是：「{s['text'] or '（没配文字）'}」"
                     for i, s in enumerate(saved, 1)]
            prompt += "\n【我这次发的图】\n" + "\n".join(lines)

        if saved:
            parts = [{"type": "text", "text": prompt}]
            for im in raw_imgs[:8]:
                url = (im or {}).get("dataUrl") or (im or {}).get("data_url") or ""
                if url:
                    parts.append({"type": "image_url", "image_url": {"url": url}})
            messages = [{"role": "user", "content": parts}]
        else:
            messages = [{"role": "user", "content": prompt}]

        content, err = call_chat(
            *self._ai(d),
            messages, float(d.get("temperature", 0.5)),
        )
        if err:
            self._json({"ok": False, "error": err})
            return

        # AI 按「事」拆成一篇或几篇；解析不出来就整段当一篇
        drafts = parse_drafts(content)
        if not drafts:
            raw = content.strip()
            m = re.search(r"^#\s+(.+)$", raw, re.M)
            title = m.group(1).strip() if m else ""
            body = re.sub(r"^#\s+.+\n?", "", raw, count=1).strip() if m else raw
            dm = re.search(r"(20\d{2}-\d{2}-\d{2})", (title or raw[:200]))
            drafts = [{"date": dm.group(1) if dm else time.strftime("%Y-%m-%d"),
                       "approx": False, "title": title or "今天", "content": body}]

        # 把 [[IMG:n]] 换成真实相对路径；模型没插标记就放到第一篇文末
        used = {"n": 0}

        def repl(m):
            idx = int(m.group(1))
            if 1 <= idx <= len(saved):
                used["n"] += 1
                # 前后留空行：图片自成一段，不跟文字挤在同一行
                return f"\n\n![]({saved[idx - 1]['rel']})\n\n"
            return ""

        for dr in drafts:
            body = dr["content"]
            # 模型偶尔还是会写小标题/待办勾选框，这里兜底清掉，保证是一篇连贯自述
            body = re.sub(r"^#{1,6}\s+.*$", "", body, flags=re.M)
            body = re.sub(r"^\s*[-*]\s*\[[ xX]\]\s*.*$", "", body, flags=re.M)
            body = re.sub(r"\[\[\s*IMG\s*[:：]?\s*(\d+)\s*\]\]", repl, body)
            body = re.sub(r"\n{3,}", "\n\n", body)
            dr["content"] = body.strip()
        if saved and used["n"] == 0:
            drafts[0]["content"] = (drafts[0]["content"].rstrip()
                                    + "\n\n" + "\n\n".join(f"![]({s['rel']})" for s in saved) + "\n")

        self._json({"ok": True, "drafts": drafts, "eventDate": drafts[0]["date"],
                    "images": [s["rel"] for s in saved], "slug": slug})

    # ------------- 微信
    def h_wx_unbind(self):
        WX.unbind()
        self._json({"ok": True})

    def h_wx_probe(self):
        d = self._body()
        res = WX.send_probe(d.get("text") or "测试：微信通道已经接通")
        self._json(res)

    def h_wx_avatar(self):
        """把「改名字 + 换头像」那段发到微信，带图"""
        self._json(WX.send_avatar_intro())

    def h_wx_digest(self):
        d = self._body()
        self._json(wx_digest(date=(d.get("date") or "").strip() or None,
                             force=bool(d.get("force"))))

    def h_conv_get(self):
        qs = parse_qs(urlparse(self.path).query)
        date = (qs.get("date") or [""])[0].strip() or None
        self._json({"ok": True, "date": date or time.strftime("%Y-%m-%d"),
                    "items": conv_load(date)})

    def h_conv_add(self):
        d = self._body()
        text = (d.get("text") or "").strip()
        if not text:
            self._json({"ok": False, "error": "空内容"})
            return
        ok = conv_append(d.get("role") or "user", text)
        self._json({"ok": ok, "error": "" if ok else "写不进对话记录目录"})

    def h_conv_clear(self):
        p = _conv_path()
        try:
            if p.exists():
                p.unlink()
        except Exception as e:
            self._json({"ok": False, "error": str(e)})
            return
        self._json({"ok": True})

    def h_memory_add(self):
        d = self._body()
        item = storage.add_memory(d.get("text", ""), d.get("category") or "其他",
                                  d.get("source") or "手动", d.get("term") or "short")
        if not item:
            self._json({"ok": False, "error": "内容为空"})
        else:
            self._json({"ok": True, "item": item})

    def h_memory_unlock_all(self):
        """把所有锁着长期的记忆统一改成短期"""
        n = storage.unlock_all()
        self._json({"ok": True, "unlocked": n, "total": len(storage.list_memories(prune=False))})

    def h_memory_auto(self):
        """自动记忆：判断 + 直接写入（相似的自动续命）"""
        d = self._body()
        transcript = d.get("transcript") or ""
        if len(transcript.strip()) < 60:
            self._json({"ok": True, "added": [], "bumped": [], "skipped": "对话太短"})
            return
        self._json(memories_auto(transcript, *self._ai(d)))


    def h_log_image(self):
        """编辑日志时插图：dataURL → 日志/_assets/<日志id>/img_N，回一段 markdown"""
        p = urlparse(self.path).path
        lid = unquote(p[len("/api/logs/"):-len("/assets")]).strip("/")
        if not lid:
            self._json({"ok": False, "error": "缺日志 id"}, 400)
            return
        d = self._body()
        url = d.get("dataUrl") or d.get("data_url") or ""
        if not url:
            self._json({"ok": False, "error": "没有图片数据"}, 400)
            return
        if len(url) > 40 * 1024 * 1024:          # 约 30MB 原图，再大先压
            self._json({"ok": False, "error": "这张图太大了（约 30MB 以上），先压一下再传"}, 413)
            return
        rel, path = storage.save_log_image(lid, url)
        if not rel:
            self._json({"ok": False, "error": "只认 png / jpg / gif / webp / bmp 图片"}, 400)
            return
        self._json({"ok": True, "rel": rel, "md": f"![]({rel})",
                    "media": "/media/" + rel, "path": path})

    def h_log_save(self):
        d = self._body()
        # 字段名兼容：正文以前只认 markdown，别的客户端传 content 会存成空篇
        md = d.get("markdown")
        if md is None:
            md = d.get("content") or d.get("md") or ""
        res = storage.save_log(d.get("title", ""), md, d.get("tags"),
                               event_date=d.get("eventDate"), approx=bool(d.get("approx")))
        self._json({"ok": True, "item": res})

    def h_log_save_batch(self):
        """一次总结拆出来的几篇：逐篇新建，或者追加到已有的那一篇"""
        d = self._body()
        drafts = d.get("drafts") or []
        if not isinstance(drafts, list) or not drafts:
            self._json({"ok": False, "error": "没有要存的日记"}, 400)
            return
        saved = []
        for it in drafts[:8]:
            if not isinstance(it, dict):
                continue
            title = (it.get("title") or "").strip()
            md = (it.get("markdown") or it.get("content") or "").strip()
            day = (it.get("eventDate") or it.get("date") or "").strip()
            target = (it.get("targetId") or "").strip()
            if not md and not title:
                continue
            if target and it.get("mode") == "append":
                res = storage.append_log(target, md, day or None)
                if res:
                    saved.append({**res, "mode": "append"})
                    continue
            res = storage.save_log(title, md, event_date=day or None,
                                   approx=bool(it.get("approx")))
            saved.append({**res, "mode": "new"})
        self._json({"ok": True, "saved": saved, "count": len(saved)})

    def h_log_polish(self):
        """AI 辅助整理：把一篇已经在库里的日志顺一遍口气，事实一律不动"""
        d = self._body()
        text = (d.get("text") or "").strip()
        title = (d.get("title") or "").strip()
        if len(text) < 10:
            self._json({"ok": False, "error": "正文太短了，先写两句再让 AI 顺"})
            return
        prompt = build_polish_prompt(text[:6000], title)
        content, err = call_chat(
            *self._ai(d),
            [{"role": "user", "content": prompt}],
            float(d.get("temperature", 0.4)),
        )
        if err:
            self._json({"ok": False, "error": err})
            return
        raw = (content or "").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()
        m = re.search(r"\{[\s\S]*\}", raw)
        obj = None
        if m:
            try:
                obj = json.loads(m.group(0))
            except Exception:
                obj = None
        if not isinstance(obj, dict) or not (obj.get("content") or "").strip():
            self._json({"ok": False, "error": "AI 这次没给出能用的正文，再点一次试试"})
            return
        self._json({"ok": True,
                    "title": (obj.get("title") or "").strip(),
                    "content": obj["content"].strip()})

    def h_logs_import(self):
        """导入日志：.ugnote / .md / .txt / .html / .docx，或者导出时打的 .zip

        大包（绿联笔记导出来的动辄几百 MB）走「边收边写临时文件」，
        既不把整个包读进内存，也不会在上传半截时抢先回错误把连接掐断。
        """
        name = unquote(self.headers.get("X-Filename") or "import.md")
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            self._json({"ok": False, "error": "文件是空的"}, 400)
            return

        tmp_path = None
        try:
            tmp_path, got = self._recv_to_temp(n, prefix="ugimport_", factor=1.6)
            if got == 0:
                self._json({"ok": False, "error": "文件是空的"}, 400)
                return

            docs, err = importers.parse_path(name, tmp_path)
            if err:
                self._json({"ok": False, "error": err}, 400)
                return

            saved = []
            stamp = time.strftime("%Y%m%d_%H%M%S") + "_" + str(int(time.time() * 1000) % 1000)
            zips = {}          # 大包里几百张图，别一张重开一次容器
            try:
                for d in docs:
                    md = d.get("md") or ""
                    imgs = d.get("images") or []
                    if imgs:
                        sub = "_assets/import_" + stamp
                        folder = storage.LOGS / sub
                        folder.mkdir(parents=True, exist_ok=True)
                        for i, im in enumerate(imgs):
                            fn = "".join(c for c in (im.get("filename") or f"img_{i + 1}.png")
                                         if c not in '\\/:*?"<>|').strip() or f"img_{i + 1}.png"
                            if not os.path.splitext(fn)[1]:
                                fn += ".png"
                            target = folder / fn
                            if target.exists():
                                stem, ext = os.path.splitext(fn)
                                fn = f"{stem}_{i + 1}{ext}"
                                target = folder / fn
                            try:
                                blob = im.get("bytes")
                                if blob is not None:
                                    target.write_bytes(blob)
                                elif im.get("member"):
                                    zp = im["zip"]
                                    z = zips.get(zp)
                                    if z is None:
                                        z = zipfile.ZipFile(zp)
                                        zips[zp] = z
                                    # 流式拷，几十 MB 的图也不整个进内存
                                    with z.open(im["member"]) as src, open(target, "wb") as out:
                                        shutil.copyfileobj(src, out, 262144)
                                else:
                                    continue
                            except Exception:
                                continue
                            md = md.replace(importers.IMG_MARK % i, f"{sub}/{fn}")
                        md = importers.IMG_RE.sub("", md)      # 没落盘的占位别留在正文里
                    res = storage.save_log(d.get("title") or "导入的日志", md,
                                           event_date=d.get("date") or None)
                    saved.append({"id": res["id"], "title": res["title"],
                                  "eventDate": res.get("eventDate")})
            finally:
                for z in zips.values():
                    try:
                        z.close()
                    except Exception:
                        pass
            self._json({"ok": True, "count": len(saved), "items": saved})
        except SpaceShort as e:
            self._json({"ok": False, "error": e.msg()}, 507)
            return
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    def h_backup_export(self):
        d = self._body()
        # 界面没带就退回服务端存的那份，保证包里的 AI 配置永远是最新的
        res = build_backup(d.get("settings") or storage.load_config())
        self._json({"ok": True, **res})

    def _recv_to_temp(self, n, prefix="ugbody_", factor=1.0):
        """把请求体边收边写进临时文件，返回 (路径, 实收字节)。
        大包不能先判大小再回错误，否则浏览器还在上传就把连接掐了（表现为 Failed to fetch）。
        临时文件放在输出目录（NAS 的大盘上），别去挤系统盘的 %TEMP%。
        factor：除了这份临时文件，后面还要落多少（导日志还要把图片解出来，按 1.6 倍留）。"""
        d = str(OUTPUT)
        try:
            output_free = shutil.disk_usage(d).free
        except Exception:
            output_free = 0
        if output_free and output_free < n * factor:
            raise SpaceShort(int(n * factor), output_free)
        fd, path = tempfile.mkstemp(prefix=prefix, suffix=".part", dir=d)
        os.close(fd)
        got = 0
        with open(path, "wb") as out:
            while got < n:
                chunk = self.rfile.read(min(262144, n - got))
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
        return path, got

    def h_backup_import(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            self._json({"ok": False, "error": "文件是空的"}, 400)
            return
        tmp_path = None
        try:
            tmp_path, got = self._recv_to_temp(n, prefix="ugbackup_")
            if got == 0:
                self._json({"ok": False, "error": "文件是空的"}, 400)
                return
            # 直接把临时文件交给 zipfile：1GB 的备份包也不用整包读进内存
            res, err = restore_backup(tmp_path)
            if err:
                self._json({"ok": False, "error": err}, 400)
                return
            self._json({"ok": True, **res})
        except SpaceShort as e:
            self._json({"ok": False, "error": e.msg()}, 507)
            return
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    def h_export(self):
        d = self._body()
        fmt = d.get("format") or "ugnote"
        ids = d.get("ids") or []
        notebook = d.get("notebook") or "AI日志"
        section = d.get("section") or "日志"

        docs = storage.logs_markdown(ids)
        if not docs and d.get("markdown"):
            docs = [(d.get("title") or "日志", d.get("markdown"))]
        if not docs:
            self._json({"ok": False, "error": "没有可导出的日志"}, 400)
            return

        try:
            filename, size = exporters.export_file(
                fmt, docs, OUTPUT, notebook, section, base_dir=str(storage.LOGS))
        except Exception as e:
            self._json({"ok": False, "error": f"导出失败：{type(e).__name__} {e}"}, 500)
            return

        dest = OUTPUT / filename
        # 包已经落在输出目录，这里只回一个名字：前端拿 /download/ 让浏览器自己流式下载，
        # 几百 MB 的包就不会先塞进浏览器内存（以前 fetch+blob 在 1GB 上会明显吃内存）
        self._json({"ok": True, "file": filename, "size": size, "count": len(docs),
                    "format": fmt, "path": str(dest)})


def main():
    url = f"http://{HOST}:{PORT}"
    print("=" * 58)
    print("  AI 日志工坊  ·  本地服务已启动")
    print(f"  地址：{url}")
    print(f"  输出：{OUTPUT}")
    print("  关闭本窗口即停止服务")
    print("=" * 58)
    try:
        if not os.environ.get("UGNOTE_NO_BROWSER"):
            webbrowser.open(url)
    except Exception:
        pass
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    try:
        WX.start()          # 之前绑定过微信就自动恢复长轮询
        cfg = storage.load_config()      # 主动消息按上次保存的设置继续跑
        WX.configure({"enabled": _truthy(cfg.get("wx_proactive")),
                      "min": cfg.get("wx_gap_min") or 2,
                      "max": cfg.get("wx_gap_max") or 6})
        threading.Thread(target=_digest_clock, daemon=True).start()  # 每天定时提炼
    except Exception as e:
        print("微信通道启动失败：", e)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        srv.server_close()


if __name__ == "__main__":
    main()

