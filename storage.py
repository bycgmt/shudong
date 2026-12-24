#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
storage.py —— 本地数据：记忆库 + 日志库（纯标准库，JSON 落盘）
"""

import json
import os
import re
import time
import hashlib
import difflib
import threading
from pathlib import Path

ROOT = Path(__file__).parent
DATA = Path(os.environ.get("UGNOTE_DATA_DIR") or (ROOT / "data"))
LOGS = Path(os.environ.get("UGNOTE_LOGS_DIR") or (ROOT / "日志"))
ASSETS = LOGS / "_assets"
DATA.mkdir(parents=True, exist_ok=True)
LOGS.mkdir(parents=True, exist_ok=True)
ASSETS.mkdir(parents=True, exist_ok=True)

MEM_FILE = DATA / "memories.json"
MEM_ARCHIVE = DATA / "memories_archive.json"
LOG_INDEX = DATA / "logs_index.json"
TODO_FILE = DATA / "todos.json"
SUGG_FILE = DATA / "suggestions.json"
SUGG_META = DATA / "suggest_meta.json"
CONFIG_FILE = DATA / "config.json"

# AI 接口配置：存在服务端，任何设备 / 浏览器打开都是同一份
CONFIG_FIELDS = ("base", "key", "model", "mode", "density", "notebook", "section",
                 "wx_persona", "wx_proactive", "wx_gap_min", "wx_gap_max", "wx_digest_hour",
                 "wx_digest_min", "wx_debounce", "wx_asr_base", "wx_asr_key", "wx_asr_model",
                 "auto_sum", "autoSum", "useLogs", "tour", "auth_age")

_lock = threading.RLock()

# ---------------------------------------------------------------- 记忆衰减参数
HALF_LIFE_DAYS = 90.0      # 记忆"亮度"每 90 天折半
KEEP_SCORE = 0.6           # 低于这个分数且超过 GRACE_DAYS 天 -> 归档
GRACE_DAYS = 21            # 新记忆的保护期，避免刚记下就被判定过期
MAX_WEIGHT = 5             # 反复提到的记忆权重上限
SIM_MERGE = 0.60           # 相似度达到这个就当作同一条，加权续命

# 自动记忆里"可以被允许锁长期"的硬锚点：只有生日、纪念日、结亲与出身这类
# 一辈子不变的事。亲属词单独出现不够——"老婆目前待业"是会变的状态，不该锁。
ANCHOR_RE = re.compile(
    r"(生日|纪念日|周年|结婚|领证|认识|相识|在一起|出生|籍贯|老家|"
    r"生肖|属相|星座|周岁|年龄)")



def now_ms():
    return int(time.time() * 1000)


def _load(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_config():
    """AI 地址/密钥/模型等配置（服务端保存，多设备共用）"""
    d = _load(CONFIG_FILE, {})
    return d if isinstance(d, dict) else {}


def save_config(cfg):
    with _lock:
        _save(CONFIG_FILE, cfg)
    return cfg


def _norm(text):
    """去标点/空白/大小写，用于判重"""
    return "".join(c for c in (text or "").lower()
                   if c.isalnum() or c == "%" or ord(c) > 0x4e00)


def _similar(a, b):
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


# ---------------------------------------------------------------- 记忆库

def _age_days(item):
    ts = item.get("updatedAt") or item.get("createdAt") or now_ms()
    return max(0.0, (now_ms() - ts) / 86400000.0)


def score_of(item):
    """亮度分：权重 × 时间衰减。长期记忆（term=long）不衰减，永远亮着"""
    if (item.get("term") or "short") == "long":
        return 5.0
    w = max(1, int(item.get("weight") or 1))
    return w * (0.5 ** (_age_days(item) / HALF_LIFE_DAYS))


def prune_memories():
    """把过暗的短期记忆归档（长期记忆不参与；只移不删）"""
    with _lock:
        items = _load(MEM_FILE, [])
        if not items:
            return []
        keep, gone = [], []
        for it in items:
            if (it.get("term") or "short") == "long":
                keep.append(it)
                continue
            if _age_days(it) > GRACE_DAYS and score_of(it) < KEEP_SCORE:
                gone.append(it)
            else:
                keep.append(it)
        if gone:
            arch = _load(MEM_ARCHIVE, [])
            for g in gone:
                g["archivedAt"] = now_ms()
            arch.extend(gone)
            _save(MEM_ARCHIVE, arch)
            _save(MEM_FILE, keep)
        return [g.get("text", "") for g in gone]


def list_memories(prune=True):
    if prune:
        prune_memories()
    with _lock:
        items = _load(MEM_FILE, [])
    for it in items:
        it["score"] = round(score_of(it), 3)
        it["ageDays"] = round(_age_days(it), 1)
    return sorted(items, key=lambda x: x.get("score", 0), reverse=True)


def archived_memories():
    return _load(MEM_ARCHIVE, [])


def _bump(items, idx, weight_add=1):
    it = items[idx]
    it["weight"] = min(MAX_WEIGHT, int(it.get("weight") or 1) + weight_add)
    it["updatedAt"] = now_ms()
    return it


def add_memory(text, category="其他", source="手动", term="short"):
    """加一条；若已有高度相似的，就当作"又被提到一次"，加权续命"""
    text = (text or "").strip()
    if not text:
        return None
    term = "long" if (term or "").lower() in ("long", "长期") else "short"
    with _lock:
        items = _load(MEM_FILE, [])
        for i, it in enumerate(items):
            if _similar(text, it.get("text", "")) >= SIM_MERGE:
                bumped = _bump(items, i)
                if term == "long":
                    bumped["term"] = "long"
                _save(MEM_FILE, items)
                bumped["repeated"] = True
                return bumped
        mid = "mem_" + hashlib.sha256((text + str(now_ms())).encode()).hexdigest()[:12]
        item = {
            "id": mid,
            "text": text,
            "category": category or "其他",
            "term": term,
            "source": source,
            "createdAt": now_ms(),
            "updatedAt": now_ms(),
            "weight": 1,
        }
        items.append(item)
        _save(MEM_FILE, items)
        return item


def update_memory(mid, text=None, category=None, weight=None, term=None):
    with _lock:
        items = _load(MEM_FILE, [])
        for it in items:
            if it["id"] == mid:
                if text is not None and text.strip():
                    it["text"] = text.strip()
                if category:
                    it["category"] = category
                if weight is not None:
                    it["weight"] = max(1, min(MAX_WEIGHT, int(weight)))
                if term:
                    it["term"] = "long" if str(term).lower() in ("long", "长期") else "short"
                it["updatedAt"] = now_ms()
                _save(MEM_FILE, items)
                return it
    return None


def delete_memory(mid):
    with _lock:
        items = _load(MEM_FILE, [])
        rest = [i for i in items if i["id"] != mid]
        if len(rest) == len(items):
            return False
        _save(MEM_FILE, rest)
        return True


def _archive_items(gone):
    """从记忆库移入归档（不真删，留痕可查）"""
    if not gone:
        return
    arch = _load(MEM_ARCHIVE, [])
    for g in gone:
        g["archivedAt"] = now_ms()
    arch.extend(gone)
    _save(MEM_ARCHIVE, arch)


PAST_RE = re.compile(r"(去年|前年|当年|小时候|多年前|好几年|上个月|上上个月|"
                     r"前些日子|以前|那次|旧公司|老东家)")


def _is_past_only(text):
    """带明确过去时间的句子是回忆，不是现状变化：不动记忆库"""
    return bool(PAST_RE.search(text or ""))


def _find_idx(items, ref):
    """ref 可以是记忆 id，也可以是 1-based 序号；找不到返回 -1"""
    if ref is None:
        return -1
    s = str(ref).strip()
    for i, it in enumerate(items):
        if it.get("id") == s:
            return i
    try:
        n = int(s) - 1
        return n if 0 <= n < len(items) else -1
    except ValueError:
        return -1


def merge_memories(new_items, existing=None):
    """
    自动写入。每条候选可以带三种意图：
      dup:        这条是已有第 N 条的复述/强化 -> 只加权续命，不新增
      supersedes: 这条推翻了第 N 条旧事实 -> 旧条移入归档，写入新事实
      （都没有）  那就是新事实

    自动写入默认不锁长期：只有命中 ANCHOR_RE 的硬锚点（生日/纪念日/亲属关系等）
    才允许 term=long，其余一律 short，靠"被反复提到"加权变亮。
    返回 {"added": [...], "bumped": [...], "removed": [...]}
    """
    added, bumped, removed, skipped = [], [], [], []
    with _lock:
        items = _load(MEM_FILE, [])
        for cand in new_items:
            text = (cand.get("text") or "").strip()
            if not text:
                continue

            # 0) 说的时间在过去：这是回忆，不覆盖任何现状
            if _is_past_only(text):
                skipped.append(text)
                continue

            # 1) 新事实推翻了旧事实：旧条归档删掉
            sup = cand.get("supersedes") or []
            if isinstance(sup, (str, int)):
                sup = [sup]
            for ref in sup:
                idx = _find_idx(items, ref)
                if idx < 0:
                    continue
                gone = items.pop(idx)
                removed.append(gone.get("text", ""))
                _archive_items([gone])

            # 2) 明确说"这是已有那条的复述"：只加权
            dup = cand.get("dup")
            if dup is not None:
                idx = _find_idx(items, dup)
                if idx >= 0:
                    b = _bump(items, idx)
                    bumped.append(b.get("text", text))
                    continue

            # 3) 相似度兜底：同一件事换个说法，不新增
            hit, best = -1, 0.0
            for i, it in enumerate(items):
                s = _similar(text, it.get("text", ""))
                if s > best:
                    best, hit = s, i
            if best >= SIM_MERGE:
                b = _bump(items, hit)
                bumped.append(b.get("text", text))
                continue

            # 4) 真新事实
            term = "long" if (str(cand.get("term") or "").lower() in ("long", "长期")
                              and ANCHOR_RE.search(text)) else "short"
            mid = "mem_" + hashlib.sha256((text + str(now_ms())).encode()).hexdigest()[:12]
            items.append({
                "id": mid,
                "text": text,
                "category": cand.get("category") or "其他",
                "term": term,
                "source": cand.get("source") or "AI自动",
                "createdAt": now_ms(),
                "updatedAt": now_ms(),
                "weight": 1,
            })
            added.append(text)
        if added or bumped or removed:
            _save(MEM_FILE, items)
    return {"added": added, "bumped": bumped, "removed": removed, "skipped": skipped}


def unlock_all():
    """把所有锁着长期的记忆改成短期（用户想收回"永不衰减"的身份时用）"""
    with _lock:
        items = _load(MEM_FILE, [])
        n = 0
        for it in items:
            if (it.get("term") or "short") == "long":
                it["term"] = "short"
                n += 1
        if n:
            _save(MEM_FILE, items)
    return n



def memory_context(limit=32):
    """拼成给 AI 的长期记忆段落：长期记忆永远带上，短期只带还够亮的"""
    items = list_memories(prune=True)
    longs = [i for i in items if (i.get("term") or "short") == "long"]
    shorts = [i for i in items
              if (i.get("term") or "short") != "long" and i.get("score", 0) >= KEEP_SCORE]
    bright = (longs + shorts)[:limit]
    if not bright:
        return ""
    lines = []
    for it in bright:
        tag = "长期" if (it.get("term") or "short") == "long" else "近期"
        lines.append(f"- [{tag}/{it.get('category') or '其他'}] {it['text']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 日志库

def _today():
    return time.strftime("%Y-%m-%d")


def _date_of(it):
    """日志的事件日期：先看 eventDate，其次看标题/文件名开头的日期，最后退回生成日期"""
    d = (it.get("eventDate") or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
        return d
    for s in (it.get("title") or "", it.get("id") or ""):
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", s.strip())
        if m:
            return m.group(1)
    ts = it.get("createdAt") or 0
    return time.strftime("%Y-%m-%d", time.localtime(ts / 1000)) if ts else "0000-00-00"


def list_logs():
    """按「事情发生的日期」倒序，而不是按生成时间"""
    with _lock:
        items = _load(LOG_INDEX, [])
    for it in items:
        it["day"] = _date_of(it)
    return sorted(items, key=lambda x: (x["day"], x.get("updatedAt", 0)), reverse=True)


def _rebuild_index():
    """索引丢了就按文件重建（文件名开头的日期当作事件日期）"""
    items = []
    for p in sorted(LOGS.glob("*.md")):
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", p.stem)
        items.append({
            "id": p.stem,
            "title": p.stem,
            "createdAt": int(p.stat().st_mtime * 1000),
            "updatedAt": int(p.stat().st_mtime * 1000),
            "eventDate": m.group(1) if m else "",
            "size": p.stat().st_size,
        })
    _save(LOG_INDEX, items)
    return items


def search_logs(q="", frm="", to=""):
    """
    搜日志：关键词（标题 + 正文）和时间范围（按事情发生的日期，含首尾）。
    返回 {"items": [...], "total": n, "q": ..., "from": ..., "to": ...}
    命中的条目带 snippet（关键词周围的一小段原文），列表里直接能看到命中位置。
    """
    q = (q or "").strip()
    frm = (frm or "").strip()
    to = (to or "").strip()
    items = list_logs()
    if frm:
        items = [it for it in items if it["day"] >= frm]
    if to:
        items = [it for it in items if it["day"] <= to]
    if not q:
        return {"items": items, "total": len(items)}

    needle = q.lower()
    hits = []
    for it in items:
        title = (it.get("title") or "")
        body = get_log(it.get("id") or "") or ""
        where_title = needle in title.lower()
        if not where_title and needle not in body.lower():
            continue
        item = dict(it)
        item["hitTitle"] = where_title
        low = body.lower()
        pos = low.find(needle)
        if pos >= 0:
            start = max(0, pos - 30)
            end = min(len(body), pos + len(q) + 40)
            piece = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body[start:end])
            piece = re.sub(r"\s+", " ", piece).strip()
            item["snippet"] = ("…" if start > 0 else "") + piece + ("…" if end < len(body) else "")
        hits.append(item)
    return {"items": hits, "total": len(hits), "q": q, "from": frm, "to": to}


def save_log(title, markdown, tags=None, event_date=None, approx=False):
    with _lock:
        title = (title or "").strip() or time.strftime("%Y-%m-%d 日志")
        safe = "".join(c for c in title if c not in '\\/:*?"<>|\n\r\t').strip()
        base_lid = safe or ("日志-" + str(now_ms()))
        lid, path = base_lid, LOGS / (base_lid + ".md")
        n = 1
        while path.exists():          # 不同天撞了同一个标题，别把旧篇覆盖掉
            n += 1
            lid = f"{base_lid} · {n}"
            path = LOGS / (lid + ".md")
        body = (markdown or "").strip()
        # 标题由 title 字段/文件名承载，正文不再重复写一行 `# 标题`（阅读页顶部已经有标题栏）
        path.write_text(body, encoding="utf-8")

        # 事件日期：优先用传进来的，其次用标题里的日期，最后用今天
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", title.strip())
        ev = (event_date or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", ev):
            ev = m.group(1) if m else _today()

        items = _load(LOG_INDEX, [])
        found = False
        for it in items:
            if it["id"] == lid:
                it["updatedAt"] = now_ms()
                it["title"] = title
                it["eventDate"] = ev
                it["size"] = path.stat().st_size
                it["approx"] = bool(approx)
                if tags is not None:
                    it["tags"] = tags
                found = True
        if not found:
            items.append({
                "id": lid,
                "title": title,
                "createdAt": now_ms(),
                "updatedAt": now_ms(),
                "eventDate": ev,
                "size": path.stat().st_size,
                "tags": tags or [],
                "approx": bool(approx),
            })
        _save(LOG_INDEX, items)
        return {"id": lid, "title": title, "eventDate": ev, "approx": bool(approx),
                "path": str(path)}


def append_log(lid, markdown, event_date=None):
    """往已有的一篇里补一段（同一天又聊到的事，或者补记旧事）"""
    with _lock:
        path = LOGS / (lid + ".md")
        if not path.exists():
            return None
        old = path.read_text(encoding="utf-8")
        add = (markdown or "").strip()
        if not add:
            return {"id": lid, "title": lid, "eventDate": event_date or "", "added": 0}
        # 追加的应该是正文自然续段：不插「## 补充」这类小标题，直接空一行接在后面
        old = old.rstrip() + "\n\n" + add + "\n"
        path.write_text(old, encoding="utf-8")

        items = _load(LOG_INDEX, [])
        cur = None
        for it in items:
            if it.get("id") == lid:
                it["updatedAt"] = now_ms()
                it["size"] = path.stat().st_size
                ev = (event_date or "").strip()
                if re.match(r"^\d{4}-\d{2}-\d{2}$", ev):
                    it["eventDate"] = ev
                cur = it
        _save(LOG_INDEX, items)
        return {"id": lid, "title": (cur or {}).get("title") or lid,
                "eventDate": (cur or {}).get("eventDate") or "", "added": len(add)}


def update_log(lid, title=None, markdown=None, event_date=None):
    """改旧日志：正文、标题（会连带改文件名）、事件日期"""
    with _lock:
        old_path = LOGS / (lid + ".md")
        items = _load(LOG_INDEX, [])
        cur = next((i for i in items if i.get("id") == lid), None)
        body = markdown if markdown is not None else (
            old_path.read_text(encoding="utf-8") if old_path.exists() else "")

        title = (title or "").strip()
        # 标题由「文件名 + 阅读页标题栏」承载：正文里那行 `# 标题` 要去掉，
        # 否则每保存一次就多一行，阅读页顶上已经显示过一次了
        head, _, rest = body.partition("\n")
        if head.startswith("# "):
            baked = head[2:].strip()
            if baked and baked in (title, (cur or {}).get("title") or "", lid):
                body = rest.lstrip("\n")

        final_title = title or (cur or {}).get("title") or lid
        # 标题掉了日期前缀会让文件名和 id 一起丢掉日期，索引和排序就乱了：补回来
        old_title = (cur or {}).get("title") or ""
        ev_pre = (event_date or "").strip() or (cur or {}).get("eventDate") or ""
        if (re.match(r"^\d{4}-\d{2}-\d{2}", old_title)
                and not re.match(r"^\d{4}-\d{2}-\d{2}", final_title)
                and re.match(r"^\d{4}-\d{2}-\d{2}$", ev_pre)):
            final_title = ev_pre + " " + final_title
        safe = "".join(c for c in final_title if c not in '\\/:*?"<>|\n\r\t').strip() or lid

        path = LOGS / (safe + ".md")
        path.write_text(body, encoding="utf-8")
        if old_path != path and old_path.exists():
            old_path.unlink()

        ev = (event_date or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", ev):
            ev = (cur or {}).get("eventDate") or ""
        if not ev:
            m = re.match(r"^(\d{4}-\d{2}-\d{2})", final_title)
            ev = m.group(1) if m else _today()

        if cur:
            cur.update({"id": safe, "title": final_title, "eventDate": ev,
                        "updatedAt": now_ms(), "size": path.stat().st_size})
        else:
            items.append({
                "id": safe, "title": final_title,
                "createdAt": now_ms(), "updatedAt": now_ms(),
                "eventDate": ev, "size": path.stat().st_size, "tags": [],
            })
        _save(LOG_INDEX, items)
        return {"id": safe, "title": final_title, "eventDate": ev, "path": str(path)}


def get_log(lid):
    path = LOGS / (lid + ".md")
    if not path.exists():
        for it in list_logs():
            if it.get("title") == lid:
                p2 = LOGS / (it["id"] + ".md")
                if p2.exists():
                    return p2.read_text(encoding="utf-8")
        return None
    return path.read_text(encoding="utf-8")


def delete_log(lid):
    with _lock:
        path = LOGS / (lid + ".md")
        if path.exists():
            path.unlink()
        items = [i for i in _load(LOG_INDEX, []) if i["id"] != lid]
        _save(LOG_INDEX, items)
        return True


# ------------------------------------------- 访谈时给 AI 的「日志库上下文」
# 目录（最近 N 篇的日期+标题）每次带，正文只在跟这次聊天相关时才带，
# 这样 AI 知道你写过什么，不会把你聊过的事当成第一次听说再问一遍。

_LOG_CACHE = {"key": None, "rows": []}

# 这些两字组合几乎不承载信息，检索正文时先剔掉，免得「今天」「我们」把不相关的日记全捞上来
_STOP_GRAMS = {
    "今天", "昨天", "明天", "后天", "前天", "最近", "现在", "以后", "之前", "上次",
    "我们", "你们", "他们", "她们", "自己", "我的", "你的", "他的", "她的",
    "这个", "那个", "这些", "那些", "这样", "那样", "什么", "怎么", "为什么",
    "因为", "所以", "但是", "然后", "如果", "就是", "不是", "还是", "可以",
    "应该", "可能", "需要", "知道", "觉得", "感觉", "已经", "有点", "比较",
    "非常", "真的", "其实", "一个", "一下", "一些", "时候", "开始", "结束",
    "还有", "没有", "起来", "出来", "过来", "回来", "好的", "好吧", "还行",
    "嗯嗯", "哈哈", "不过", "而且", "或者", "虽然", "东西", "事情",
}


def _plain_text(md, cap=3200):
    """去掉图片语法和 markdown 记号，只留能拿来匹配的文字"""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", md or "")
    t = re.sub(r"`[^`]*`", " ", t)
    t = re.sub(r"[#>*_\[\]()|\\-]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:cap]


def _q_grams(text, cap=70):
    """提问切词：中文按 2-gram，英文/数字按词，去掉停用组合"""
    segs = re.findall(r"[\u4e00-\u9fa5]+|[A-Za-z][A-Za-z0-9._]*|[0-9]+", (text or "").lower())
    out = []
    for s in segs:
        if re.match(r"^[a-z0-9]", s):
            if len(s) >= 2:
                out.append(s)
        else:
            for i in range(len(s) - 1):
                g = s[i:i + 2]
                if g not in _STOP_GRAMS:
                    out.append(g)
    seen, res = set(), []
    for g in out:
        if g in seen:
            continue
        seen.add(g)
        res.append(g)
        if len(res) >= cap:
            break
    return res


def _log_rows():
    """日志正文的纯文本缓存：索引变了（新增/编辑/删除）才重读"""
    items = list_logs()
    key = (len(items),
           max((i.get("updatedAt", 0) for i in items), default=0),
           max((i.get("createdAt", 0) for i in items), default=0))
    if _LOG_CACHE["key"] == key:
        return _LOG_CACHE["rows"]
    rows = []
    for it in items:
        plain = _plain_text(get_log(it.get("id")) or "")
        title = it.get("title") or it.get("id") or ""
        rows.append({"id": it.get("id"), "day": it["day"], "title": title,
                     "short": _short_title(title),
                     "title_l": title.lower(), "text": plain})
    _LOG_CACHE["key"] = key
    _LOG_CACHE["rows"] = rows
    return rows


def _short_title(t):
    """标题里常自带日期，显示时去掉前缀，免得「2026-11-17 2026-11-17 xxx」"""
    s = re.sub(r"^(?:\d{4}-\d{2}-\d{2}|[0-9]{1,2}月[0-9]{1,2}日|[0-9]{1,2}\.[0-9]{1,2}日?)\s*",
               "", t or "").strip()
    return s or (t or "")


def _index_rows(rows, days=90, cap=60, floor=15):
    """
    常驻目录：最近 days 天内写过的日记；库里还少的时候退回「最近 floor 篇」。
    这样早期只有几篇时目录很短，用几年后也不会无限变长（最多 cap 条）。
    """
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    recent = [r for r in rows if r["day"] >= cutoff]
    if len(recent) >= 8:
        return recent[:cap], f"最近 {days} 天内写的"
    return rows[:floor], "最近的"


def log_context(question="", days=90, cap=60, recall_n=3, per_chars=800, max_scan=200):
    """
    给访谈用的日志上下文：
      index  —— 最近 index_n 篇的「日期 + 标题」，让 AI 知道写过什么
      recall —— 跟这句提问最相关的旧日记正文摘录（2-gram 命中数打分）
      refs   —— 这次实际喂了哪几篇（前端拿来提示）
    命中 2 个字眼以上的先取；只命中 1 个的只补 1 篇，免得闲聊也捞一堆无关日记。
    """
    rows = _log_rows()
    total = len(rows)
    if not total:
        return {"index": "", "recall": "", "refs": [], "total": 0}

    idx, span = _index_rows(rows, days=days, cap=cap)
    index_txt = "\n".join(f"- {r['day']}　{r['short']}" for r in idx)

    qg = _q_grams(question)
    picked = []
    if len(qg) >= 2:
        scored = []
        for r in rows[:max_scan]:
            hit = sum(1 for g in qg if g in r["title_l"] or g in r["text"])
            if hit:
                scored.append((hit, r["day"], r))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        strong = [s[2] for s in scored if s[0] >= 2][:recall_n]
        weak = [s[2] for s in scored if s[0] == 1][:max(0, 1 if strong else recall_n)]
        picked = strong + weak

    recall_txt = "\n\n".join(
        f"《{r['day']} {r['short']}》\n{r['text'][:per_chars]}" for r in picked)
    return {"index": index_txt, "recall": recall_txt, "total": total,
            "span": span, "idxCount": len(idx),
            "refs": [{"day": r["day"], "title": r["short"]} for r in picked]}


def log_context_block(ctx):
    """把 log_context() 的结果拼成给模型看的一段话"""
    if not ctx or not ctx.get("total"):
        return ""
    if ctx.get("idxCount") and ctx["idxCount"] >= ctx["total"]:
        parts = [f"【我写过的日记 · 目录】（共 {ctx['total']} 篇，全列在下面）", ctx["index"]]
    else:
        parts = [f"【我写过的日记 · 目录】（共 {ctx['total']} 篇；下面是{ctx.get('span') or '最近的'}"
                 f" {ctx.get('idxCount') or ''} 篇，更早的也存在，只是没列出来）", ctx["index"]]
    if ctx.get("recall"):
        parts += ["", "【这次聊天可能用得上的旧日记 · 原文摘录】", ctx["recall"]]
    parts += ["", "【怎么用这份目录】",
              "1. 目录里出现过的人、事、数字、安排，你已经知道了，别当成第一次听说再问一遍。",
              "2. 要补细节或确认变化时一句话带过就行，比如「你上次提到……现在还是这样吗」，不要复述大段日记。",
              "3. 他这次说的和日记里不一样（换工作、计划改了、时间变了），以这次说的为准，不要拿日记反驳他。",
              "4. 不要把日记原文成段念出来，也不要提「根据你的日志」这种机器味的话。"]
    return "\n".join(parts)


def logs_markdown(ids):
    """按 ids 取出 [(title, markdown)]，ids 为空则取全部"""
    all_logs = list_logs()
    picked = all_logs if not ids else [i for i in all_logs if i["id"] in ids]
    out = []
    for it in picked:
        md = get_log(it["id"])
        if md:
            out.append((it["title"], md))
    return out


def set_weight_default():
    pass


# ---------------------------------------------------------------- 日志配图

def save_image(data_url, slug, index):
    """把 dataURL 落地成 日志/_assets/<slug>/img_N.ext，返回 md 里用的相对路径"""
    import base64
    import re as _re
    m = _re.match(r"data:image/([a-zA-Z0-9.+-]+);base64,(.+)", data_url or "", _re.S)
    if not m:
        return None
    kind = m.group(1).lower()
    ext = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "gif": "gif",
           "webp": "webp", "bmp": "png"}.get(kind, "png")
    try:
        raw = base64.b64decode(m.group(2))
    except Exception:
        return None
    d = ASSETS / slug
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"img_{index}.{ext}"
    path.write_bytes(raw)
    return f"_assets/{slug}/img_{index}.{ext}"


def _asset_slug(lid):
    """日志 id 变成能当目录名的一串字符：去掉非法字符，太长就截断"""
    s = "".join(c for c in (lid or "") if c not in '\\/:*?"<>|\n\r\t').strip()
    s = re.sub(r"\s+", "_", s)
    return (s[:60] or ("log_" + time.strftime("%Y%m%d_%H%M%S")))


def next_image_index(slug):
    """这篇日志的配图目录里下一个可用编号（图上一次传了几张都不会覆盖）"""
    d = ASSETS / slug
    n = 0
    if d.exists():
        for p in d.glob("img_*"):
            m = re.match(r"img_(\d+)", p.stem)
            if m:
                n = max(n, int(m.group(1)))
    return n + 1


def save_log_image(lid, data_url):
    """
    手工编辑日志时插图：落到 日志/_assets/<日志id>/img_N.ext，
    返回 (markdown 相对路径, 绝对路径)；不是合法图片就返回 (None, None)
    """
    slug = _asset_slug(lid)
    rel = save_image(data_url, slug, next_image_index(slug))
    if not rel:
        return None, None
    return rel, str((LOGS / rel).resolve())


def media_file(rel):
    """把 _assets/... 相对路径解析成磁盘文件，限制在 日志/ 目录内且只允许图片"""
    rel = (rel or "").replace("\\", "/").lstrip("/")
    if ".." in rel:
        return None
    p = (LOGS / rel).resolve()
    try:
        p.relative_to(LOGS.resolve())
    except ValueError:
        return None
    if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
        return None
    return p if p.exists() else None


# ---------------------------------------------------------------- 建议 + 待办

def _new_id(prefix):
    return prefix + hashlib.sha256((prefix + str(now_ms()) + str(time.time())).encode()).hexdigest()[:10]


def list_suggestions():
    with _lock:
        items = _load(SUGG_FILE, [])
    return [i for i in items if i.get("status") == "open"]


def list_suggestions_all():
    with _lock:
        return _load(SUGG_FILE, [])


def save_suggestions(cands):
    """用最新一批建议替换还没处理的那批；已 done/dropped 的历史留着"""
    old = list_suggestions_all()
    keep = [i for i in old if i.get("status") != "open"]
    fresh = []
    for c in cands:
        text = (c.get("text") or "").strip()
        if not text:
            continue
        fresh.append({
            "id": _new_id("sug_"),
            "text": text,
            "type": c.get("type") or "其他",
            "reason": (c.get("reason") or "").strip(),
            "status": "open",
            "createdAt": now_ms(),
        })
    with _lock:
        _save(SUGG_FILE, keep + fresh)
    return fresh


def suggest_last_at():
    """上次生成建议的时间（秒）。没有就返回 0，代表还没生成过"""
    d = _load(SUGG_META, {})
    try:
        return int((d or {}).get("last_at") or 0)
    except Exception:
        return 0


def set_suggest_last_at(ts=None):
    with _lock:
        _save(SUGG_META, {"last_at": int(ts if ts is not None else time.time())})


def drop_suggestion(sid):
    with _lock:
        items = _load(SUGG_FILE, [])
        for it in items:
            if it.get("id") == sid:
                it["status"] = "dropped"
                it["updatedAt"] = now_ms()
                _save(SUGG_FILE, items)
                return it
    return None


def accept_suggestion(sid):
    """把一条建议变成待办，建议本身标记为 done"""
    with _lock:
        items = _load(SUGG_FILE, [])
        target = None
        for it in items:
            if it.get("id") == sid and it.get("status") == "open":
                target = it
                it["status"] = "done"
                it["updatedAt"] = now_ms()
                break
        if not target:
            return None
        _save(SUGG_FILE, items)
    todo = add_todo(target.get("text"), source="suggestion", note=target.get("reason"))
    return todo


def list_todos():
    with _lock:
        items = _load(TODO_FILE, [])
    items.sort(key=lambda x: (1 if x.get("done") else 0, -int(x.get("createdAt") or 0)))
    return items


def add_todo(text, source="manual", note=""):
    text = (text or "").strip()
    if not text:
        return None
    item = {
        "id": _new_id("todo_"),
        "text": text,
        "note": note or "",
        "done": False,
        "source": source,
        "createdAt": now_ms(),
    }
    with _lock:
        items = _load(TODO_FILE, [])
        items.append(item)
        _save(TODO_FILE, items)
    return item


def update_todo(tid, done=None, text=None, note=None):
    """改待办：勾完成、改文字、改备注都走这里（只传想改的字段）"""
    with _lock:
        items = _load(TODO_FILE, [])
        for it in items:
            if it.get("id") != tid:
                continue
            if done is not None:
                it["done"] = bool(done)
                it["doneAt"] = now_ms() if it["done"] else None
            if text is not None:
                t = str(text).strip()
                if t:
                    it["text"] = t
                    it["updatedAt"] = now_ms()
            if note is not None:
                it["note"] = str(note).strip()
                it["updatedAt"] = now_ms()
            _save(TODO_FILE, items)
            return it
    return None


def delete_todo(tid):
    with _lock:
        items = _load(TODO_FILE, [])
        rest = [i for i in items if i.get("id") != tid]
        if len(rest) == len(items):
            return False
        _save(TODO_FILE, rest)
        return True


def find_todo(sid):
    """按 id 找待办。AI 在微信里只会看到截短的那段 id，所以后缀匹配也算"""
    s = (sid or "").strip()
    if not s:
        return None
    for t in list_todos():
        full = t.get("id") or ""
        if full == s or full == "todo_" + s or full.endswith(s):
            return t
    return None


def todo_context(limit=20):
    """给 AI 看的待办清单：只列没做完的，带一小截 id，方便它指哪一条"""
    items = [t for t in list_todos() if not t.get("done")][:limit]
    if not items:
        return ""
    lines = []
    for t in items:
        tid = (t.get("id") or "").replace("todo_", "")
        tip = (t.get("note") or "").strip()
        lines.append("- [%s] %s%s" % (tid, t.get("text") or "", ("（备注：" + tip + "）") if tip else ""))
    return "\n".join(lines)
