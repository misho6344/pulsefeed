"""ტექსტური დედუპლიკაცია: 64-ბიტიანი simhash + ინდექსი.
Hamming ≤ 3 → დუბლიკატი. ინდექსი 4 ზოლად (4×16 ბიტი) იყოფა: თუ ორი ჰეშის მანძილი ≤ 3-ია,
ერთი ზოლი აუცილებლად ემთხვევა (ქათამის ბუდის პრინციპი), ამიტომ ძებნა ბრუტფორსს არ საჭიროებს."""
from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict

MIN_TOKENS = 4          # უფრო მოკლე ტექსტზე simhash არასანდოა
MAX_DISTANCE = 3
_TOKEN = re.compile(r"\w+", re.UNICODE)
_BANDS = 4
_BAND_BITS = 16
_BAND_MASK = (1 << _BAND_BITS) - 1


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def simhash(text: str) -> int | None:
    toks = tokens(text)
    if len(toks) < MIN_TOKENS:
        return None
    weights = Counter(toks)
    acc = [0] * 64
    for tok, w in weights.items():
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "big")
        for i in range(64):
            acc[i] += w if (h >> i) & 1 else -w
    out = 0
    for i in range(64):
        if acc[i] > 0:
            out |= 1 << i
    return out


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


class SimhashIndex:
    """მეხსიერებაში ინდექსი კანონიკური (არა-დუბლიკატი) ელემენტებისთვის."""

    def __init__(self) -> None:
        self._bands: list[dict[int, set[int]]] = [defaultdict(set) for _ in range(_BANDS)]
        self._entries: dict[int, tuple[int, int]] = {}   # item_id -> (hash, ts)

    def __len__(self) -> int:
        return len(self._entries)

    @staticmethod
    def _keys(h: int) -> list[int]:
        return [(h >> (i * _BAND_BITS)) & _BAND_MASK for i in range(_BANDS)]

    def add(self, item_id: int, h: int, ts: int) -> None:
        if item_id in self._entries:
            return
        self._entries[item_id] = (h, ts)
        for band, key in zip(self._bands, self._keys(h)):
            band[key].add(item_id)

    def find(self, h: int, max_distance: int = MAX_DISTANCE) -> int | None:
        best: tuple[int, int] | None = None   # (distance, id)
        seen: set[int] = set()
        for band, key in zip(self._bands, self._keys(h)):
            for cid in band.get(key, ()):
                if cid in seen:
                    continue
                seen.add(cid)
                d = hamming(h, self._entries[cid][0])
                if d <= max_distance and (best is None or (d, cid) < best):
                    best = (d, cid)
        return best[1] if best else None

    def prune(self, older_than_ts: int) -> int:
        stale = [i for i, (_, ts) in self._entries.items() if ts < older_than_ts]
        for i in stale:
            h, _ = self._entries.pop(i)
            for band, key in zip(self._bands, self._keys(h)):
                s = band.get(key)
                if s is not None:
                    s.discard(i)
                    if not s:
                        del band[key]
        return len(stale)
