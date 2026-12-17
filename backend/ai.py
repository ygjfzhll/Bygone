"""Turn a sentence into a life-event draft.

Two engines:

* `local` — pure regex/keyword rules, always available, nothing leaves the
  machine. This is the default.
* `ai` — an OpenAI-compatible chat endpoint, only used when the user configures
  one. Only the sentence itself is sent: never photos, coordinates or the
  archive.

The result is a *draft*: nothing is written to the database. The UI shows the
fields, the user edits and confirms, so no memory is fabricated silently.
"""

import json
import secrets
import os
import re
import time
import urllib.error
import urllib.request

from backend.config_store import get_config

CATEGORY_RULES = (
    ("birth", ("出生", "生于", "降生")),
    ("kindergarten", ("幼儿园",)),
    ("school", ("小学", "中学", "初中", "高中", "上学", "入学", "毕业", "高考", "中考")),
    ("university", ("大学", "读研", "研究生", "留学")),
    ("study", ("学习", "考试", "补课", "读书", "自学")),
    ("work", ("工作", "上班", "入职", "公司", "辞职", "创业", "升职", "同事", "领导")),
    ("marriage", ("结婚", "婚礼", "领证", "订婚", "求婚")),
    ("child", ("生子", "女儿", "儿子", "出生的时候", "怀孕", "宝宝")),
    ("family", ("搬家", "家庭", "父母", "爸妈", "爷爷", "奶奶", "外婆", "外公")),
    ("friendship", ("发小", "朋友", "同学", "同桌", "兄弟", "闺蜜")),
    ("parting", ("离别", "去世", "离开", "送别", "葬礼", "分手", "告别")),
)

EMOTION_RULES = (
    ("joy", ("开心", "高兴", "快乐", "兴奋", "幸福", "喜")),
    ("anger", ("生气", "愤怒", "气死", "恼火")),
    ("sorrow", ("难过", "伤心", "哭", "悲伤", "失落", "痛")),
    ("delight", ("痛快", "爽", "惊喜", "乐")),
    ("calm", ("平静", "踏实", "安稳", "安静")),
    ("mixed", ("复杂", "五味杂陈", "又说不上", "说不清")),
)

DATE_PATTERNS = (
    (re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]"), "day"),
    (re.compile(r"(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})"), "day"),
    (re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月"), "month"),
    (re.compile(r"(\d{4})\s*[-/.]\s*(\d{1,2})(?!\s*[-/.]\s*\d)"), "month"),
    (re.compile(r"(\d{4})\s*年"), "year"),
)

SEASON_MONTH = {"春": 4, "夏": 7, "秋": 10, "冬": 1}

PLACE_PATTERN = re.compile(r"在([\u4e00-\u9fa5A-Za-z0-9·]{2,14})")
INSIGHT_HINT = re.compile(r"(学会|明白|懂得|后来|发现|才知道|记住)")

# "在杭州市西湖区读书" should yield the place, not the verb glued to it.
PLACE_TAILS = (
    "读书", "上学", "工作", "生活", "上班", "玩", "住", "吃饭", "出生", "结婚",
    "认识", "遇到", "学习", "考试", "出差", "旅行", "看病", "长大", "待着", "呆了",
)
VERB_TAIL = re.compile(
    r"(?:读书|上学|上课|上班|工作|生活|玩耍|散步|跑步|翻出去|翻墙|吃饭|睡觉|长大|出生|"
    r"结婚|认识|遇到|学习|考试|出差|旅行|看病|玩|住|呆|待|走|跑)$"
)


def _clamp(month, day):
    month = max(1, min(12, month))
    day = max(1, min(28 if month == 2 else 30 if month in (4, 6, 9, 11) else 31, day))
    return month, day


def find_date(text):
    """First usable date, plus whether it is day-precise."""
    dates = find_dates(text)
    if not dates:
        return None, None
    return dates[0][1], dates[0][2]


def find_dates(text):
    """Every date in the sentence, left to right: [(start, iso, precision)]."""
    found = []
    taken = []
    for pattern, precision in DATE_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < other_end and other_start < end for other_start, other_end in taken):
                continue
            year = int(match.group(1))
            if year < 1800 or year > 2200:
                continue
            if precision == "day":
                month, day = _clamp(int(match.group(2)), int(match.group(3)))
            elif precision == "month":
                month, day = _clamp(int(match.group(2)), 1)
            else:
                tail = text[match.end():match.end() + 2]
                season = next((ch for ch in tail if ch in SEASON_MONTH), None)
                if season:
                    month, day = SEASON_MONTH[season], 1
                    precision = "season"
                else:
                    month, day = 1, 1
            found.append((start, "%04d-%02d-%02d" % (year, month, day), precision))
            taken.append((start, end))
    # "2010 到 2014 年": the first year is written without 年.
    for match in re.finditer(r"(?<!\d)(\d{4})(?!\d)", text):
        start, end = match.span()
        if any(start < other_end and other_start < end for other_start, other_end in taken):
            continue
        year = int(match.group(1))
        if 1800 <= year <= 2200:
            found.append((start, "%04d-01-01" % year, "year"))
            taken.append((start, end))
    found.sort()
    return found



def find_category(text):
    for category, words in CATEGORY_RULES:
        if any(word in text for word in words):
            return category
    return "other"


def find_emotion(text):
    for emotion, words in EMOTION_RULES:
        if any(word in text for word in words):
            return emotion
    return "unspecified"


def find_place(text):
    for match in PLACE_PATTERN.finditer(text):
        candidate = match.group(1).strip("的了，,。和跟与是")
        # "在院子里和发小一起玩" stops at the conjunction, not after it.
        for cut in ("和", "跟", "与", "及", "、", "，", "。", " ", "被", "把", "让", "给"):
            index = candidate.find(cut)
            if index >= 2:
                candidate = candidate[:index]
        # Peel a trailing verb phrase: "学校后墙翻出去" -> "学校后墙".
        for _ in range(2):
            stripped = VERB_TAIL.sub("", candidate)
            if stripped == candidate or len(stripped) < 2:
                break
            candidate = stripped
        candidate = candidate.strip("的了")
        if 2 <= len(candidate) <= 10:
            return candidate
    return None


def find_insight(text):
    for sentence in re.split(r"[。！？!?\n]", text):
        if INSIGHT_HINT.search(sentence):
            return sentence.strip()
    return None


DATE_PREFIX = re.compile(r"^\s*\d{4}\s*年\s*(?:[春夏秋冬](?:天|季)?\s*)?(?:\d{1,2}\s*月\s*)?(?:\d{1,2}\s*[日号]\s*)?[，,、\s]*")
# "2010 年到 2014 年" / "2010年9月1日到2014年6月30日" is one span, not two to split on.
_DATE_TOKEN = (
    r"(?:\d{4}\s*年(?:\s*\d{1,2}\s*月)?(?:\s*\d{1,2}\s*[日号])?"
    r"|\d{4}\s*[-/.]\s*\d{1,2}(?:\s*[-/.]\s*\d{1,2})?"
    r"|\d{4})"
)
DATE_RANGE_PREFIX = re.compile(
    r"^\s*(?:从\s*)?" + _DATE_TOKEN + r"\s*(?:到|至|~|—|–|-)\s*" + _DATE_TOKEN + r"\s*[，,、\s]*"
)
RANGE_JOIN = re.compile(r"(到|至|~|—|–|一直|直到)")
SENTENCE_SPLIT = re.compile(r"[。；;\n]")
CLAUSE_SPLIT = re.compile(r"[，,]")


def make_title(text, category):
    # Drop a leading date so the title describes the event, not the date.
    cleaned = DATE_RANGE_PREFIX.sub("", text.strip())
    cleaned = DATE_PREFIX.sub("", cleaned)
    head = re.split(r"[，,。；;！!？?\n]", cleaned)[0].strip(" 的了，,。")
    if 2 <= len(head) <= 24:
        return head
    labels = {
        "school": "上学的一段", "university": "大学的一段", "work": "工作的一段",
        "marriage": "结婚", "child": "孩子出生", "family": "家里的一段",
        "friendship": "和朋友的一段", "parting": "一次告别", "birth": "出生",
    }
    return labels.get(category, "一段经历")


def match_persons(text, persons):
    ids = []
    names = []
    seen = set()
    for person in persons or []:
        name = (person.get("name") or "").strip()
        if name and name in text and person["id"] not in seen:
            seen.add(person["id"])
            ids.append(person["id"])
            names.append(name)
    return ids, names


def opens_with_range(piece):
    """True when the piece starts with "到 2014 年" rather than a new thing.

    Only the words before the first date matter: "2007 年全家搬到了杭州"
    contains 到 *after* its date and is still a separate event.
    """
    dates = find_dates(piece)
    if not dates:
        return False
    return bool(RANGE_JOIN.search(piece[:dates[0][0]]))


def split_segments(text):
    """Cut a sentence into the smallest spans that each describe one thing.

    "2010 年入学，2014 年毕业" becomes two segments; "2010 年到 2014 年读书"
    stays one, because the dates are joined by a range word.
    """
    segments = []
    current = ""
    for clause in [part for part in SENTENCE_SPLIT.split(text) if part.strip()]:
        for piece in CLAUSE_SPLIT.split(clause):
            piece = piece.strip()
            if not piece:
                continue
            if find_dates(piece) and find_dates(current) and not opens_with_range(piece):
                segments.append(current.strip(" ，,"))
                current = piece
            else:
                current = (current + "，" + piece) if current else piece
        if current:
            segments.append(current.strip(" ，,"))
            current = ""
    return [segment for segment in segments if segment]


def build_item(segment, dates, persons, notes, index=0):
    category = find_category(segment)
    person_ids, person_names = match_persons(segment, persons)
    date = dates[0][1] if dates else None
    end_date = dates[1][1] if len(dates) >= 2 else None
    precision = dates[0][2] if dates else None
    prefix = "" if index == 0 else "第 %d 件事：" % (index + 1)
    if not date:
        notes.append(prefix + "没有识别到日期，请手动填写")
    elif precision == "season":
        notes.append(prefix + "只提到季节，已按该季节的第一个月折算，请确认具体日期")
    elif precision != "day":
        notes.append(
            prefix + "日期只精确到%s，请确认具体哪一天" % ("月" if precision == "month" else "年")
        )
    if category == "other":
        notes.append(prefix + "没有识别到类别，已设为「其他」")
    return {
        "kind": "period" if end_date and end_date != date else "event",
        "title": make_title(segment, category),
        "category": category,
        "event_date": date,
        "end_date": end_date,
        "emotion": find_emotion(segment),
        "place_name": find_place(segment),
        "summary": segment,
        "insight": find_insight(segment),
        "person_ids": person_ids,
        "person_names": person_names,
    }


def parse_local(text, persons=None):
    text = (text or "").strip()
    notes = []
    everything = find_dates(text)
    if len(everything) <= 1:
        items = [build_item(text, everything, persons, notes)]
    else:
        items = []
        for index, segment in enumerate(split_segments(text)):
            segment_dates = find_dates(segment)
            if not segment_dates:
                continue
            items.append(build_item(segment, segment_dates, persons, notes, index))
        if not items:
            items = [build_item(text, everything, persons, notes)]
    return {
        "kind": "multiple" if len(items) > 1 else items[0]["kind"],
        "items": items,
        "notes": notes,
        "engine": "local",
    }


# Known providers: the name is only a label, base_url and model decide where the
# sentence goes. DeepSeek is the default because it is cheap and Chinese-native.
PROVIDERS = {
    "deepseek": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
}


def _one_model(item, fallback=None):
    item = dict(item or {})
    fallback = fallback or {}
    provider = str(item.get("provider") or fallback.get("provider") or "custom").strip().lower()
    preset = PROVIDERS.get(provider, {})
    role = str(item.get("role") or "primary").strip().lower()
    if role not in ("primary", "secondary"):
        role = "primary"
    return {
        "id": str(item.get("id") or secrets.token_hex(8)),
        "name": str(item.get("name") or item.get("model") or "未命名模型").strip(),
        "role": role,
        "provider": provider,
        "base_url": str(item.get("base_url") or preset.get("base_url") or "").strip().rstrip("/"),
        "model": str(item.get("model") or preset.get("model") or "").strip(),
        "api_key": str(item.get("api_key") or "").strip(),
        "timeout": float(item.get("timeout") or fallback.get("timeout") or 30),
        "temperature": parse_temperature(item.get("temperature", fallback.get("temperature"))),
        "enabled": item.get("enabled", True) is not False,
    }


def normalize_ai_config(config):
    """Accept the old single-model setting and the new model list."""
    config = dict(config or {})
    raw_models = config.get("models")
    if isinstance(raw_models, list) and raw_models:
        models = [_one_model(item, config) for item in raw_models]
    else:
        models = [_one_model(config)] if config.get("model") or config.get("base_url") else []
    return {"models": models}


def ai_config():
    from backend.settings_store import save_setting, seed_setting
    raw = seed_setting("ai") or {}
    normalized = normalize_ai_config(raw)
    if not isinstance(raw.get("models"), list):
        save_setting("ai", normalized)
    return normalized


def save_models(models):
    from backend.settings_store import save_setting
    save_setting("ai", {"models": [_one_model(item) for item in models]})


def model_by_id(model_id):
    for item in ai_config()["models"]:
        if item["id"] == model_id:
            return item
    return None


def ai_settings():
    models = [item for item in ai_config()["models"] if item["enabled"] and item["role"] == "primary"]
    if not models:
        models = [item for item in ai_config()["models"] if item["enabled"]]
    if models:
        return models[0]
    return _one_model({})


def public_models():
    rows = []
    for item in ai_config()["models"]:
        shown = dict(item)
        shown["has_key"] = bool(shown.pop("api_key"))
        rows.append(shown)
    return rows


def parse_temperature(value):
    """None means "do not send temperature", which reasoning models require."""
    if value is None or value == "":
        return 0.2
    if isinstance(value, str) and value.strip().lower() in {"off", "none", "null", "-"}:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.2


def merge_model(current, values):
    """Fold one model form into one stored model.

    An empty api_key means "keep the saved one"; the literal "clear" removes it.
    """
    merged = dict(current or {})
    for field in ("name", "role", "provider", "base_url", "model"):
        value = values.get(field)
        if value is not None:
            merged[field] = str(value).strip()
    if values.get("enabled") is not None:
        merged["enabled"] = bool(values.get("enabled"))
    temperature = values.get("temperature")
    if temperature is not None:
        text = str(temperature).strip()
        if text.lower() in {"off", "none", "null", "-"}:
            merged["temperature"] = "off"
        elif text == "":
            merged["temperature"] = ""
        else:
            try:
                merged["temperature"] = float(text)
            except (TypeError, ValueError):
                raise ValueError("温度要是数字，或者 off")
            if not 0 <= merged["temperature"] <= 2:
                raise ValueError("温度要在 0 到 2 之间")
    timeout = values.get("timeout")
    if timeout is not None:
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            raise ValueError("超时要是数字")
        if not 1 <= timeout <= 300:
            raise ValueError("超时要在 1 到 300 秒之间")
        merged["timeout"] = timeout
    key = values.get("api_key")
    if key is not None and isinstance(key, str):
        key = key.strip()
        if key.lower() == "clear":
            merged["api_key"] = ""
        elif key:
            merged["api_key"] = key
    return merged


def merge_ai_config(current, values):
    return merge_model(current, values)


def ai_ready():
    settings = ai_settings()
    return (
        settings["provider"] != "off"
        and bool(settings["base_url"])
        and bool(settings["model"])
        and bool(settings["api_key"])
    )


AI_SYSTEM = (
    "你是个人传记整理助手。用户会用一句话描述人生经历，你只把它整理成结构化字段，"
    "绝不编造用户没说的时间、地点、人物或感受。"
    "先判断这句话里有几件事：kind 只能是 event（一件事）、period（从某时到某时的一段时间）、"
    "multiple（互不相关的多件事）。"
    "只输出一个 JSON 对象：{\"kind\": \"...\", \"items\": [ ... ]}，"
    "items 里每一项的键为 title, kind, category, event_date, end_date, emotion, place_name, summary, insight。"
    "一句话里出现两个时间点：如果它们是「从 A 到 B 的一段时期」，返回一条 period，"
    "event_date 放开始、end_date 放结束；如果各自是独立的事，返回 multiple 和对应条数的 items，"
    "每条 event 只填自己的 event_date，end_date 留空。"
    "category 只能是 birth/growth/kindergarten/school/university/study/friendship/work/"
    "marriage/child/family/parting/death/other 之一。"
    "emotion 只能是 joy/anger/sorrow/delight/mixed/calm/unspecified 之一。"
    "日期用 YYYY-MM-DD；不知道具体日期就填空字符串。"
    "summary 用一两句话转述，insight 是当时怎么面对、留下什么感悟，没有就留空。"
)


def chat_completion(settings, messages, timeout=20, max_tokens=None):
    """POST one OpenAI-compatible chat completion and return the message text."""
    key = settings["api_key"]
    if not key:
        raise ValueError("AI 未配置：请先填入密钥")
    body = {"model": settings["model"], "messages": messages}
    temperature = settings.get("temperature")
    if temperature is not None:
        # Reasoning models (o1/o3/gpt-5) reject temperature, so it stays optional.
        body["temperature"] = float(temperature)
    if max_tokens:
        body["max_tokens"] = int(max_tokens)
    request = urllib.request.Request(
        settings["base_url"] + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
    )
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", "Bearer " + key)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ValueError("AI 返回 %s" % exc.code)
    except Exception as exc:
        raise ValueError("AI 连接失败：%s" % exc)
    try:
        return payload["choices"][0]["message"]["content"]
    except Exception:
        raise ValueError("AI 返回格式不对")


def call_ai(text, timeout=20, settings=None):
    """Ask the model to structure one sentence. Raises ValueError with a readable message."""
    settings = settings or ai_settings()
    content = chat_completion(
        settings,
        [
            {"role": "system", "content": AI_SYSTEM},
            {"role": "user", "content": text},
        ],
        timeout=timeout,
    )
    return parse_ai_json(content)


def probe_connection(settings=None, timeout=None):
    """Send the smallest possible request so the user can check a key and endpoint."""
    settings = settings or ai_settings()
    started = time.time()
    content = chat_completion(
        settings,
        [{"role": "user", "content": "ping"}],
        timeout=timeout or min(settings.get("timeout") or 30, 20),
        max_tokens=16,
    )
    return {
        "ok": True,
        "latency_ms": int((time.time() - started) * 1000),
        "reply": (content or "").strip()[:40],
    }


def parse_ai_json(content):
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI 没有返回 JSON")
    return json.loads(text[start:end + 1])


VALID_CATEGORIES = {item for item, _ in CATEGORY_RULES} | {"death"}
VALID_EMOTIONS = {item for item, _ in EMOTION_RULES} | {"unspecified"}
DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
BARE_DATE_TITLE = re.compile(r"^\d{4}(-\d{1,2}(-\d{1,2})?)?$")


def merge_item(base, raw, persons):
    merged = dict(base)
    for field in ("title", "category", "event_date", "end_date", "emotion", "place_name", "summary", "insight"):
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            continue
        # A bare year is not a title; keep the sentence-derived one instead.
        if field == "title" and BARE_DATE_TITLE.match(value.strip()):
            continue
        merged[field] = value.strip()

    if merged.get("category") not in VALID_CATEGORIES:
        merged["category"] = base["category"]
    if merged.get("emotion") not in VALID_EMOTIONS:
        merged["emotion"] = base["emotion"]
    for field in ("event_date", "end_date"):
        value = merged.get(field) or ""
        if value and not DATE_ONLY.match(value):
            merged[field] = base.get(field)
        if not value:
            merged[field] = base.get(field)

    # A year-only date usually comes back as January 1st; the sentence parser
    # knows a nicer default for spans (a school year starts in September).
    for field in ("event_date", "end_date"):
        value = merged.get(field) or ""
        base_value = base.get(field) or ""
        if value.endswith("-01-01") and base_value and not base_value.endswith("-01-01"):
            merged[field] = base_value

    kind = raw.get("kind") if raw.get("kind") in ("event", "period") else base.get("kind", "event")
    merged["kind"] = kind
    if not base.get("end_date"):
        # This item's own words only carry one date; never let the model widen
        # it into a span by echoing the other date from the same sentence.
        merged["end_date"] = None
        merged["kind"] = "event"
    elif merged.get("end_date") and merged["end_date"] != merged.get("event_date"):
        merged["kind"] = "period"
    else:
        merged["kind"] = "event"
        merged["end_date"] = None

    # The AI never sees the person list, so always re-match on the final text.
    text = " ".join(part for part in (merged.get("title"), merged.get("summary")) if part)
    person_ids, person_names = match_persons(text, persons)
    merged["person_ids"] = person_ids
    merged["person_names"] = person_names
    if not merged.get("summary"):
        merged["summary"] = base.get("summary") or ""
    return merged


def draft_event(text, persons=None, user_id=None):
    """Local parse first, then let the AI refine it when one is configured.

    `user_id` charges the daily AI budget. Running out is not an error: the
    local parser already produced a usable draft, so the response says which
    engine ran and why. A caller without a user (tests, the CLI) is uncharged.
    """
    local = parse_local(text, persons)
    if not ai_ready():
        return local

    if user_id is not None:
        from backend.quota import ai_allow, ai_remaining

        if not ai_allow(user_id):
            remaining, used, quota = ai_remaining(user_id)
            local["notes"].append(
                "今天的 AI 生成次数用完了（%d/%d），已改用本地解析，明天恢复" % (used, quota)
            )
            local["engine"] = "local-quota"
            local["ai_quota"] = {"quota": quota, "used": used, "remaining": remaining}
            return local

    candidates = [item for item in ai_config()["models"] if item["enabled"] and item["base_url"] and item["model"] and item["api_key"]]
    ordered = [item for item in candidates if item["role"] == "primary"] + [item for item in candidates if item["role"] != "primary"]
    refined = None
    last_error = None
    for settings in ordered:
        try:
            refined = call_ai(text, timeout=settings["timeout"], settings=settings)
            from backend.admin_ops import record_model_call
            record_model_call(settings["model"], settings["role"], True)
            break
        except ValueError as exc:
            from backend.admin_ops import record_model_call
            record_model_call(settings["model"], settings["role"], False)
            last_error = exc
    if refined is None:
        local["notes"].append(str(last_error or "没有可用模型") + "，已改用本地解析")
        local["engine"] = "local-fallback"
        return local

    # Charged only after the model actually answered: a refused or broken call
    # should not eat the user's daily budget.
    if user_id is not None:
        from backend.quota import ai_record

        ai_record(user_id)

    raw_items = refined.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        # Older prompts (or a plain object) still describe a single item.
        raw_items = [refined] if refined.get("title") else []

    if not raw_items:
        local["notes"].append("AI 没有给出可用的条目，已改用本地解析")
        local["engine"] = "local-fallback"
        return local

    merged = []
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            continue
        base = dict(local["items"][index]) if index < len(local["items"]) else dict(local["items"][0])
        if index >= len(local["items"]):
            base.update({"title": "", "summary": "", "person_ids": [], "person_names": []})
        merged.append(merge_item(base, raw, persons))

    if not merged:
        local["notes"].append("AI 没有给出可用的条目，已改用本地解析")
        local["engine"] = "local-fallback"
        return local

    result = {
        "kind": "multiple" if len(merged) > 1 else merged[0]["kind"],
        "items": merged,
        "notes": [],
        "engine": "ai",
    }
    if user_id is not None:
        from backend.quota import ai_remaining

        remaining, used, quota = ai_remaining(user_id)
        result["ai_quota"] = {"quota": quota, "used": used, "remaining": remaining}
    return result


def draft_document(text, persons=None):
    """Split a resume or timeline document into editable drafts."""
    pieces = [piece.strip() for piece in re.split(r"\n\s*\n|(?<=[。！？])\s*(?=\d{4})", text or "") if piece.strip()]
    if not pieces:
        raise ValueError("文档里没有可识别的内容")
    items = []
    notes = []
    for piece in pieces[:30]:
        draft = draft_event(piece, persons)
        for item in draft.get("items") or []:
            if item.get("event_date"):
                items.append(item)
        notes.extend(draft.get("notes") or [])
    if not items:
        raise ValueError("没有识别出带日期的经历")
    return {"kind": "multiple", "items": items, "notes": notes[:5], "engine": "document"}
