from __future__ import annotations

import re

URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
EMOJI_RE = re.compile(
    "["
    "\U0001F600-\U0001F64F"
    "\U0001F300-\U0001F5FF"
    "\U0001F680-\U0001F6FF"
    "\U0001F1E0-\U0001F1FF"
    "\U00002700-\U000027BF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "\U00002600-\U000026FF"
    "]+",
    flags=re.UNICODE,
)

_DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]

_ABBR_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bm\b", re.IGNORECASE), "mày"),
    (re.compile(r"\bt\b", re.IGNORECASE), "tao"),
    (re.compile(r"\b(mik|mk)\b", re.IGNORECASE), "mình"),
    (re.compile(r"\bngta\b", re.IGNORECASE), "người ta"),
    (re.compile(r"\bng\b", re.IGNORECASE), "người"),
    (re.compile(r"\bmn\b", re.IGNORECASE), "mọi người"),
    (re.compile(r"\bae\b", re.IGNORECASE), "anh em"),
    (re.compile(r"\bh\b", re.IGNORECASE), "giờ"),
    (re.compile(r"\b(ko|k|kh|hk|k0)\b", re.IGNORECASE), "không"),
    (re.compile(r"\b(dc|đc)\b", re.IGNORECASE), "được"),
    (re.compile(r"\b(đg|dg)\b", re.IGNORECASE), "đang"),
    (re.compile(r"\bvs\b", re.IGNORECASE), "với"),
    (re.compile(r"\btrc\b", re.IGNORECASE), "trước"),
    (re.compile(r"\bcx\b", re.IGNORECASE), "cũng"),
    (re.compile(r"\bj\b", re.IGNORECASE), "gì"),
    (re.compile(r"\br\b", re.IGNORECASE), "rồi"),
    (re.compile(r"\bz\b", re.IGNORECASE), "vậy"),
    (re.compile(r"\bntn\b", re.IGNORECASE), "như thế nào"),
    (re.compile(r"\bbh\b", re.IGNORECASE), "bây giờ"),
    (re.compile(r"\b(bt|bth)\b", re.IGNORECASE), "bình thường"),
    (re.compile(r"\bcmt\b", re.IGNORECASE), "bình luận"),
    (re.compile(r"\brep\b", re.IGNORECASE), "trả lời"),
    (re.compile(r"\bib\b", re.IGNORECASE), "nhắn riêng"),
    (re.compile(r"\bnc\b", re.IGNORECASE), "nói chuyện"),
    (re.compile(r"\bvid\b", re.IGNORECASE), "video"),
    (re.compile(r"\bacc\b", re.IGNORECASE), "tài khoản"),
    (re.compile(r"\bad\b", re.IGNORECASE), "admin"),
]


def _read_three_digits(n: int, full_hundreds: bool) -> str:
    h = n // 100
    t = (n % 100) // 10
    u = n % 10
    parts: list[str] = []

    if h > 0 or full_hundreds:
        parts.append(f"{_DIGITS[h]} trăm")
        if t == 0 and u > 0:
            parts.append("linh")

    if t == 1:
        parts.append("mười")
    elif t > 1:
        parts.append(f"{_DIGITS[t]} mươi")

    if u > 0:
        if u == 1 and t > 1:
            parts.append("mốt")
        elif u == 5 and t >= 1:
            parts.append("lăm")
        else:
            parts.append(_DIGITS[u])

    return " ".join(parts)


def int_to_vietnamese(n: int) -> str:
    if n == 0:
        return "không"
    if n < 0:
        return "âm " + int_to_vietnamese(-n)
    if n >= 1_000_000_000_000:
        return " ".join(_DIGITS[int(ch)] for ch in str(n))

    units = ["", "nghìn", "triệu", "tỷ"]
    groups: list[int] = []
    temp = n
    while temp > 0:
        groups.append(temp % 1000)
        temp //= 1000

    parts: list[str] = []
    top_idx = len(groups) - 1
    for i in range(top_idx, -1, -1):
        g = groups[i]
        if g == 0:
            continue
        chunk = _read_three_digits(g, full_hundreds=(i < top_idx))
        if units[i]:
            chunk = f"{chunk} {units[i]}"
        parts.append(chunk)
    return " ".join(parts)


def _replace_numbers_and_units(text: str) -> str:
    unit_map = {
        "m": "mét",
        "km": "ki lô mét",
        "cm": "xen ti mét",
        "mm": "mi li mét",
        "k": "nghìn",
        "tr": "triệu",
        "kg": "ki lô gam",
        "g": "gam",
        "s": "giây",
        "p": "phút",
        "h": "giờ",
        "%": "phần trăm",
    }

    def _repl_unit(m: re.Match[str]) -> str:
        num = int(m.group(1))
        u = m.group(2).lower()
        return f" {int_to_vietnamese(num)} {unit_map.get(u, u)} "

    text = re.sub(
        r"\b(\d{1,9})\s*(km|cm|mm|kg|tr|m|k|g|s|p|h|%)\b",
        _repl_unit,
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b(\d{1,9})%", lambda m: f" {int_to_vietnamese(int(m.group(1)))} phần trăm ", text)
    text = re.sub(r"\b(\d{1,12})\b", lambda m: f" {int_to_vietnamese(int(m.group(1)))} ", text)
    return text


def clean_for_tts(text: str) -> str:
    """Chuẩn hoá văn bản mạng xã hội, số và từ viết tắt để AI đọc mượt và không bị lỗi."""
    cleaned = ZERO_WIDTH_RE.sub("", text)
    cleaned = URL_RE.sub("", cleaned)
    cleaned = EMOJI_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[@#]([A-Za-z0-9_.\u00C0-\u1EF9]+)", r"\1", cleaned)
    cleaned = _replace_numbers_and_units(cleaned)
    for pat, rep in _ABBR_RULES:
        cleaned = pat.sub(rep, cleaned)
    cleaned = re.sub(r"[!?]{2,}", lambda m: m.group(0)[0], cleaned)
    cleaned = re.sub(r"\n+", ". ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\.\s*\.", ".", cleaned)
    return cleaned.strip(" .")


def clean_author_for_tts(display_name: str, username: str) -> str:
    candidate = (display_name or username).strip()
    candidate = EMOJI_RE.sub("", candidate).strip()
    if not candidate:
        candidate = username
    return re.sub(r"[._]+", " ", candidate).strip()
