"""საერთო დამხმარეები Instagram და X კოლექტორებისთვის: JSON-ის ამოღება HTML-იდან, ფილტრები, დრო."""
from __future__ import annotations

import json
from datetime import datetime

from ..models import RawItem


def extract_balanced(text: str, from_idx: int, open_ch: str) -> object | None:
    """პირველი სრული JSON მასივი/ობიექტი `open_ch`-იდან. სტრიქონებსა და escape-ებს ითვალისწინებს."""
    close_ch = "}" if open_ch == "{" else "]"
    start = text.find(open_ch, from_idx)
    if start == -1:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except ValueError:
                    return None
    return None


def passes_filters(title: str, body: str, thumb: str | None, blocked_words: tuple[str, ...]) -> bool:
    """ბრიფის წესები: ცარიელი სათაური ან thumbnail → გამოტოვება; blocked-word → გამოტოვება."""
    if not title.strip() or not thumb:
        return False
    haystack = f"{title} {body}".lower()
    return not any(w and w.lower() in haystack for w in blocked_words)


def clean_caption(text: str | None) -> str:
    """HTML ტეგები ამოღება, ზედმეტი სფეისების შეკუმშვა და ~200 სიმბოლოზე მოჭრა."""
    import re
    import html as htmlmod

    plain = htmlmod.unescape(re.sub(r"<[^>]*>", " ", text or ""))
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain if len(plain) <= 200 else plain[:199].rstrip() + "…"


def title_from(caption: str) -> str:
    return " ".join(caption.split()[:12])


def epoch_or_none(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_x_date(value: str | None) -> int | None:
    """X-ის ფორმატი: 'Thu Dec 17 10:00:00 +0000 2026'."""
    if not value:
        return None
    try:
        return int(datetime.strptime(value, "%a %b %d %H:%M:%S %z %Y").timestamp())
    except ValueError:
        return None


def make_raw(**kw) -> RawItem:
    return RawItem(**kw)
