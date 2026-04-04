"""
bot/format_adapter.py — конвертация TG HTML → VK plain text,
разбивка длинных сообщений.
"""
from __future__ import annotations

import html
import re

VK_MSG_LIMIT = 4096


def html_to_plain(text: str) -> str:
    """Убрать HTML-теги, оставив чистый текст."""
    s = text
    s = re.sub(r"<b>(.*?)</b>", r"\1", s, flags=re.S)
    s = re.sub(r"<strong>(.*?)</strong>", r"\1", s, flags=re.S)
    s = re.sub(r"<i>(.*?)</i>", r"\1", s, flags=re.S)
    s = re.sub(r"<em>(.*?)</em>", r"\1", s, flags=re.S)
    s = re.sub(r"<code>(.*?)</code>", r"\1", s, flags=re.S)
    s = re.sub(r"<pre>(.*?)</pre>", r"\1", s, flags=re.S)
    s = re.sub(r"<a\s+href=['\"]([^'\"]*)['\"]>(.*?)</a>", r"\2 (\1)", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    return s


def split_message(text: str, limit: int = VK_MSG_LIMIT) -> list[str]:
    """Разбить текст на куски по limit символов, стараясь резать по \\n."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    while text:
        if len(text) <= limit:
            parts.append(text)
            break
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts
