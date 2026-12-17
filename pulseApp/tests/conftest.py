import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Config  # noqa: E402
from app.db import DB  # noqa: E402
from app.dedupe import SimhashIndex  # noqa: E402
from app.ingest import Ingestor  # noqa: E402
from app.metrics import Metrics  # noqa: E402
from app.ranker import Ranker  # noqa: E402
from app.ranking import engagement  # noqa: E402

os.environ.setdefault("PROBE", "0")  # ტესტები რეალურ ქსელს არ ეხება
NOW = 1_800_000_000


@pytest.fixture
def cfg(tmp_path):
    return Config(db_path=str(tmp_path / "t.db"), yt_api_key="test-key", rate_ip_per_min=1000)


@pytest.fixture
def db(cfg):
    d = DB(cfg.db_path)
    yield d
    d.close()


@pytest.fixture
def stack(db, cfg):
    m = Metrics()
    idx = SimhashIndex()
    return {"db": db, "cfg": cfg, "metrics": m, "index": idx,
            "ingestor": Ingestor(db, cfg, idx, m), "ranker": Ranker(db, cfg, m)}


def add_item(db, platform, ext, *, published, author="a", title=None, nsfw=0, dup_of=None, first_seen=None, itype="video"):
    cur = db.execute(
        "INSERT INTO items (platform, external_id, url, author, type, title, published_at, first_seen_at, is_nsfw, dup_of)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (platform, ext, f"https://example.com/{platform}/{ext}", author, itype, title or f"title {ext}",
         published, first_seen or published, nsfw, dup_of),
    )
    return cur.lastrowid


def add_snap(db, item_id, ts, views=None, likes=0, comments=0, shares=None):
    db.execute(
        "INSERT INTO snapshots (item_id, taken_at, views, likes, comments, shares, e) VALUES (?,?,?,?,?,?,?)",
        (item_id, ts, views, likes, comments, shares, engagement(views, likes, comments, shares)),
    )
