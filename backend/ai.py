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
import os
import re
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
    for pattern, precision in DATE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        year = int(match.group(1))
        if year < 1800 or year > 2200:
            continue
        if precision == "day":
            month, day = _clamp(int(match.group(2)), int(match.group(3)))
        elif precision == "month":
            month, day = _clamp(int(match.group(2)), 1)
        else:
            season = re.search(r"(\d{4})\s*年\s*(春|夏|秋|冬)", text)
            if season:
                month = SEASON_MONTH[season.group(2)]
                day = 1
                return "%04d-%02d-%02d" % (year, month, day), "season"
            month, day = 1, 1
        return "%04d-%02d-%02d" % (year, month, day), precision
    return None, None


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


def make_title(text, category):
    # Drop a leading date so the title describes the event, not the date.
    cleaned = DATE_PREFIX.sub("", text.strip())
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


def parse_local(text, persons=None):
    text = (text or "").strip()
    category = find_category(text)
    date, precision = find_date(text)
    person_ids, person_names = match_persons(text, persons)
    notes = []
    if not date:
        notes.append("没有识别到日期，请手动填写")
    elif precision == "season":
        notes.append("只提到季节，已按该季节的第一个月折算，请确认具体日期")
    elif precision != "day":
        notes.append("日期只精确到%s，请确认具体哪一天" % ("月" if precision == "month" else "年"))
    if category == "other":
        notes.append("没有识别到类别，已设为「其他」")
    return {
        "title": make_title(text, category),
        "category": category,
        "event_date": date,
        "end_date": None,
        "emotion": find_emotion(text),
        "place_name": find_place(text),
        "summary": text,
        "insight": find_insight(text),
        "person_ids": person_ids,
        "person_names": person_names,
        "notes": notes,
        "engine": "local",
    }


# Known providers: the name is only a label, base_url and model decide where the
# sentence goes. DeepSeek is the default because it is cheap and Chinese-native.
PROVIDERS = {
    "deepseek": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
}


def ai_settings():
    config = get_config("ai", {}) or {}
    if not isinstance(config, dict):
        config = {}
    provider = str(config.get("provider") or "deepseek").strip().lower()
    preset = PROVIDERS.get(provider, {})
    return {
        "provider": provider,
        "base_url": str(config.get("base_url") or preset.get("base_url") or "").strip().rstrip("/"),
        "model": str(config.get("model") or preset.get("model") or "").strip(),
        "api_key": str(config.get("api_key") or "").strip(),
        "timeout": float(config.get("timeout") or 30),
    }


def ai_ready():
    settings = ai_settings()
    return (
        settings["provider"] != "off"
        and bool(settings["base_url"])
        and bool(settings["model"])
        and bool(settings["api_key"])
    )


AI_SYSTEM = (
    "你是个人传记整理助手。用户会用一句话描述一段人生经历，你只把它整理成结构化字段，"
    "绝不编造用户没说的时间、地点、人物或感受。"
    "只输出一个 JSON 对象，键为：title, category, event_date, end_date, emotion, place_name, summary, insight。"
    "category 只能是 birth/growth/kindergarten/school/university/study/friendship/work/"
    "marriage/child/family/parting/death/other 之一。"
    "emotion 只能是 joy/anger/sorrow/delight/mixed/calm/unspecified 之一。"
    "event_date 用 YYYY-MM-DD；不知道具体日期就填空字符串。"
    "summary 用一两句话转述，insight 是当时怎么面对、留下什么感悟，没有就留空。"
)


def call_ai(text, timeout=20):
    """OpenAI-compatible chat completion. Raises ValueError with a readable message."""
    settings = ai_settings()
    key = settings["api_key"]
    if not key:
        raise ValueError("AI 未配置：请在 config/config.json 的 ai.api_key 里填入密钥")
    body = {
        "model": settings["model"],
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": AI_SYSTEM},
            {"role": "user", "content": text},
        ],
    }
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
        content = payload["choices"][0]["message"]["content"]
    except Exception:
        raise ValueError("AI 返回格式不对")
    return parse_ai_json(content)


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


def draft_event(text, persons=None):
    """Local parse first, then let the AI refine it when one is configured."""
    local = parse_local(text, persons)
    if not ai_ready():
        return local

    try:
        refined = call_ai(text)
    except ValueError as exc:
        local["notes"].append(str(exc) + "，已改用本地解析")
        local["engine"] = "local-fallback"
        return local

    merged = dict(local)
    merged["engine"] = "ai"
    for field in ("title", "category", "event_date", "end_date", "emotion", "place_name", "summary", "insight"):
        value = refined.get(field)
        if not isinstance(value, str) or not value.strip():
            continue
        # A bare year is not a title; keep the sentence-derived one instead.
        if field == "title" and re.fullmatch(r"\d{4}(-\d{1,2}(-\d{1,2})?)?", value.strip()):
            continue
        merged[field] = value.strip()
    if merged["category"] not in {item for item, _ in CATEGORY_RULES} | {"death"}:
        merged["category"] = local["category"]
    if merged["emotion"] not in {item for item, _ in EMOTION_RULES} | {"unspecified"}:
        merged["emotion"] = local["emotion"]
    date = merged.get("event_date") or ""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        merged["event_date"] = local["event_date"]
    merged["notes"] = []
    return merged
