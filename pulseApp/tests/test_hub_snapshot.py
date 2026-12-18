"""Hub-ის სნეპშოტის ქეში: ერთი გენერაცია — ერთი გამოთვლა; ახალ გენერაციაზე ქეში ცარიელდება; ზღვარი."""
import json

from app.hub import Hub


def _entry(i: int) -> dict:
    return {
        "id": i, "platform": "youtube", "type": "video", "url": "u", "title": f"t{i}", "body": "",
        "author": "a", "author_url": "u", "venue": "v", "source_name": None, "lang": "ka", "genre": "music",
        "thumb_url": "t", "embed_url": None, "hls_url": None, "published_at": 1, "first_seen_at": 1,
        "stats": {"views": i}, "rate": 1.0, "provisional": False, "sources": [], "also": [], "_primary": True,
    }


def _hub(n: int) -> Hub:
    h = Hub()
    h.publish([_entry(i) for i in range(n)], [], False)
    return h


def test_snapshot_is_shared_within_one_generation():
    h = _hub(5)
    a = h.snapshot("hot", None, None, None, None, 3)
    b = h.snapshot("hot", None, None, None, None, 3)
    assert a is b
    assert [e["id"] for e in a.lst] == [4, 3, 2]          # YouTube: ნახვებით დალაგებული
    body = json.loads(f'{a.base_json},"new":[]}}')
    assert body["total"] == 5 and body["ids"] == [4, 3, 2]


def test_snapshot_refreshes_on_new_generation():
    h = _hub(2)
    first = h.snapshot("hot", None, None, None, None, 10)
    h.publish([_entry(9)], [], False)
    second = h.snapshot("hot", None, None, None, None, 10)
    assert second is not first
    assert [e["id"] for e in second.lst] == [9]


def test_snapshot_cache_is_bounded():
    h = _hub(1)
    for size in range(Hub.SNAP_CACHE_MAX + 10):
        h.snapshot("hot", None, None, None, None, size + 1)
    assert len(h._snaps) <= Hub.SNAP_CACHE_MAX
