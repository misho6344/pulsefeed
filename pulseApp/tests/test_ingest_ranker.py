from app.models import RawItem
from tests.conftest import NOW, add_item, add_snap


def raw(ext, platform="youtube", title="A fairly long unique title about space travel today", **kw):
    base = dict(platform=platform, external_id=ext, url=f"https://example.com/{platform}/{ext}", type="video",
                published_at=NOW - 3600, title=title, author="auth", views=100, likes=10, comments=1)
    base.update(kw)
    return RawItem(**base)


# ---------------------------- ingest -----------------------------------
def test_new_item_then_update_creates_one_row_two_snapshots(stack):
    ing, db = stack["ingestor"], stack["db"]
    r1 = ing.ingest([raw("v1")], now=NOW)
    assert (r1.new, r1.snapshots) == (1, 1)
    r2 = ing.ingest([raw("v1", views=150)], now=NOW + 120)
    assert (r2.new, r2.updated, r2.snapshots) == (0, 1, 1)
    assert db.one("SELECT COUNT(*) c FROM items")["c"] == 1
    assert db.one("SELECT COUNT(*) c FROM snapshots")["c"] == 2


def test_unchanged_stats_not_written_until_gap_passes(stack):
    ing, db = stack["ingestor"], stack["db"]
    ing.ingest([raw("v1")], now=NOW)
    assert ing.ingest([raw("v1")], now=NOW + 60).snapshots == 0
    assert ing.ingest([raw("v1")], now=NOW + 301).snapshots == 1       # ≥ 300 წმ — მაინც ვწერთ (სიჩქარე 0-ია, ესეც ინფორმაციაა)
    assert db.one("SELECT COUNT(*) c FROM snapshots")["c"] == 2


def test_youtube_georgian_title_is_not_overridden_by_english_description(stack):
    ing, db = stack["ingestor"], stack["db"]
    item = raw(
        "mixed-georgian",
        title="ქართული ვიდეო საქართველოს შესახებ",
        body=("This is a long English description with many words. " * 25),
        lang="en",
    )
    ing.ingest([item], now=NOW)
    row = db.one("SELECT lang, lang_detected FROM items WHERE external_id='mixed-georgian'")
    assert row["lang_detected"] == "ka"
    assert row["lang"] == "ka"



def test_reddit_georgian_title_is_not_overridden_by_long_english_body(stack):
    ing, db = stack["ingestor"], stack["db"]
    item = raw(
        "mixed-reddit-georgian",
        "reddit",
        title="ქართული ამბები თბილისში",
        body=("This is a long English description with many words. " * 25),
        lang="en",
    )
    ing.ingest([item], now=NOW)
    row = db.one(
        "SELECT lang, lang_detected FROM items WHERE external_id='mixed-reddit-georgian'"
    )
    assert row["lang_detected"] == "ka"
    assert row["lang"] == "ka"



def test_youtube_audio_language_is_used_when_title_is_latin(stack):
    ing, db = stack["ingestor"], stack["db"]
    item = raw(
        "audio-ka",
        title="A new video from the channel",
        body="A short English description with enough words to be detected as English.",
        lang="ka-GE",
    )
    ing.ingest([item], now=NOW)
    row = db.one("SELECT lang, lang_detected FROM items WHERE external_id='audio-ka'")
    assert row["lang_detected"] == "ka"
    assert row["lang"] == "ka"


def test_cross_platform_story_is_clustered_not_marked_dup_of(stack):
    ing, db = stack["ingestor"], stack["db"]
    title = "Scientists discover a new species of deep sea octopus near the Pacific ridge"
    ing.ingest([raw("y1", "youtube", title)], now=NOW)
    res = ing.ingest([raw("r1", "reddit", title + "!")], now=NOW + 10)
    assert res.duplicates == 0
    y = db.one("SELECT id, cluster_id FROM items WHERE external_id='y1'")
    r = db.one("SELECT dup_of, cluster_id FROM items WHERE external_id='r1'")
    assert y["cluster_id"] is not None
    assert r["cluster_id"] == y["cluster_id"]
    assert r["dup_of"] is None


def test_platform_and_language_filters_select_the_matching_cluster_member(stack):
    from app.hub import Hub

    ing, rk = stack["ingestor"], stack["ranker"]
    title = "ქართული ვიდეო საქართველოს ტექნოლოგიურ სიახლეებზე"
    ing.ingest([raw("yt-cluster", "youtube", title, lang="ka")], now=NOW)
    ing.ingest([raw("rd-cluster", "reddit", title + "!", lang="ka")], now=NOW + 10)

    boards = rk.run_multilingual_once(now=NOW + 20)
    cards = [card for card in boards.latest if card["title"].startswith(title)]
    assert len(cards) == 1  # Story clustering stays intact; platform filters select its member.
    hub = Hub()
    hub.publish(boards.hot, boards.day, boards.provisional, boards.latest)

    youtube = hub.filtered("latest", {"youtube"}, None, "ka")
    reddit = hub.filtered("latest", {"reddit"}, None, "ka")
    assert len(youtube) == len(reddit) == 1
    assert youtube[0]["platform"] == "youtube" and youtube[0]["type"] == "video"
    assert reddit[0]["platform"] == "reddit"
    assert youtube[0]["id"] != reddit[0]["id"]
    assert hub.facets("latest", None, None, None, None)["platform"]["youtube"] == 1
    assert hub.facets("latest", None, None, None, None)["platform"]["reddit"] == 1




def test_language_filter_projects_georgian_cluster_member_not_english_primary():
    from app.hub import Hub

    cluster = {
        "id": 10, "platform": "youtube", "type": "video",
        "title": "English original", "lang": "en",
        "url": "https://youtube.com/watch?v=abc123XYZ_-",
        "sources": [{"name": "Georgian source", "lang": "ka"}],
        "also": [{
            "id": 11, "platform": "reddit", "type": "post",
            "title": "ქართული პოსტი", "lang": "ka",
            "url": "https://reddit.com/r/sakartvelo/comments/abc123/",
        }],
    }
    hub = Hub()
    hub.publish([cluster], [cluster], False, [cluster])

    georgian = hub.filtered("day", {"youtube", "reddit"}, None, "ka")
    georgian_reddit = hub.filtered("day", {"reddit"}, None, "ka")
    georgian_youtube = hub.filtered("day", {"youtube"}, None, "ka")

    assert len(georgian) == 1 and georgian[0]["id"] == 11
    assert len(georgian_reddit) == 1 and georgian_reddit[0]["platform"] == "reddit"
    assert georgian_youtube == []



def test_youtube_cards_are_ordered_by_views_in_hot_and_day_but_latest_stays_chronological():
    from app.hub import Hub

    entries = [
        {"id": 1, "platform": "youtube", "stats": {"views": 100}},
        {"id": 2, "platform": "reddit", "stats": {"views": 9000}},
        {"id": 3, "platform": "youtube", "stats": {"views": 900}},
        {"id": 4, "platform": "reddit", "stats": {"views": 8000}},
        {"id": 5, "platform": "youtube", "stats": {"views": 500}},
    ]
    hub = Hub()
    hub.publish(entries, entries, False, entries)

    hot = hub.filtered("hot", None, None, None)
    day = hub.filtered("day", None, None, None)
    latest = hub.filtered("latest", None, None, None)

    assert [card["id"] for card in hot] == [3, 2, 5, 4, 1]
    assert [card["id"] for card in day] == [3, 2, 5, 4, 1]
    assert [card["id"] for card in hub.filtered("hot", {"youtube"}, None, None)] == [3, 5, 1]
    assert [card["id"] for card in latest] == [1, 2, 3, 4, 5]

def test_combined_feed_prefers_georgian_member_of_a_cluster(stack):
    from app.hub import Hub

    cluster = {
        "id": 1, "platform": "youtube", "type": "video", "title": "English version",
        "url": "https://youtube.com/watch?v=abc123XYZ_-", "lang": "en",
        "published_at": NOW, "stats": {"views": 1000},
        "also": [{
            "id": 2, "platform": "reddit", "type": "post", "title": "ქართული ვერსია",
            "url": "https://reddit.com/r/sakartvelo/comments/abc123/", "lang": "ka",
            "published_at": NOW, "stats": {"views": None},
        }],
    }
    hub = Hub()
    hub.publish([cluster], [cluster], False, [cluster])

    combined = hub.filtered("hot", {"youtube", "reddit"}, None, None)
    youtube_only = hub.filtered("hot", {"youtube"}, None, None)
    reddit_only = hub.filtered("hot", {"reddit"}, None, None)

    assert len(combined) == len(youtube_only) == len(reddit_only) == 1
    assert combined[0]["id"] == 2 and combined[0]["lang"] == "ka"
    assert youtube_only[0]["id"] == 1
    assert reddit_only[0]["id"] == 2
    # Latest keeps the primary chronological item instead of substituting an older translation.
    assert hub.filtered("latest", {"youtube", "reddit"}, None, None)[0]["id"] == 1


def test_georgian_content_receives_a_ranking_boost(stack):
    ing, db, ranker = stack["ingestor"], stack["db"], stack["ranker"]
    ing.ingest([
        raw(
            "english-ranking",
            "youtube",
            title="A detailed English report about a new public transport project",
            published_at=NOW - 3600, views=1000, likes=100, comments=10,
        ),
        raw(
            "georgian-ranking",
            "reddit",
            title="თბილისში საზოგადოებრივი ტრანსპორტის ახალი პროექტი",
            type="post",
            published_at=NOW - 3600, views=1000, likes=100, comments=10,
        ),
    ], now=NOW)

    boards = ranker.run_multilingual_once(now=NOW)
    georgian_id = db.one(
        "SELECT id FROM items WHERE external_id='georgian-ranking'"
    )["id"]

    assert boards.hot[0]["id"] == georgian_id
    assert boards.day[0]["id"] == georgian_id


def test_distinct_titles_are_not_duplicates(stack):
    ing = stack["ingestor"]
    ing.ingest([raw("a", title="Rocket launch from the coast of Florida tonight at nine")], now=NOW)
    res = ing.ingest([raw("b", title="Tutorial: baking sourdough bread at home for beginners")], now=NOW)
    assert res.duplicates == 0


def test_short_titles_never_deduped(stack):
    ing = stack["ingestor"]
    ing.ingest([raw("a", title="wow")], now=NOW)
    assert ing.ingest([raw("b", title="wow")], now=NOW).duplicates == 0


def test_invalid_items_are_skipped_and_sanitised(stack):
    ing, db = stack["ingestor"], stack["db"]
    res = ing.ingest([
        raw("bad1", url="javascript:alert(1)"),
        raw("bad2", published_at=0),
        raw("ok", thumb_url="javascript:evil()", author_url="data:x", embed_url="ftp://x", published_at=NOW + 99999,
            views=-5, likes="12"),
    ], now=NOW)
    assert res.new == 1 and res.skipped == 2
    row = db.one("SELECT * FROM items WHERE external_id='ok'")
    assert row["thumb_url"] is None and row["author_url"] is None and row["embed_url"] is None
    assert row["published_at"] == NOW                                    # მომავალი დრო მოჭრილია
    snap = db.one("SELECT views, likes FROM snapshots")
    assert snap["views"] == 0 and snap["likes"] == 12


def test_index_reloads_from_db(stack, db, cfg):
    from app.dedupe import SimhashIndex
    from app.ingest import Ingestor
    title = "Scientists discover a new species of deep sea octopus near the Pacific ridge"
    stack["ingestor"].ingest([raw("y1", title=title)], now=NOW)
    fresh = Ingestor(db, cfg, SimhashIndex(), stack["metrics"])
    assert fresh.load_index(now=NOW + 5) == 1
    assert fresh.ingest([raw("r1", "reddit", title)], now=NOW + 10).duplicates == 0
    assert db.one("SELECT COUNT(DISTINCT cluster_id) c FROM items WHERE external_id IN ('y1','r1')")["c"] == 1


# ---------------------------- ranker -----------------------------------
def grow(db, item, start_ts, steps, step_s, d_likes, views=None, v_step=0):
    for k in range(steps):
        add_snap(db, item, start_ts + k * step_s, views=None if views is None else views + k * v_step,
                 likes=100 + k * d_likes, comments=10)


def test_item_needs_two_snapshots(stack):
    db, rk = stack["db"], stack["ranker"]
    i = add_item(db, "youtube", "one", published=NOW - 3600)
    add_snap(db, i, NOW - 60, views=100, likes=5)
    boards = rk.run_once(now=NOW)
    # დაფა ცარიელია, ამიტომ ვადამდელი ჩანაწერი ჩანს, მაგრამ მონიშნულია
    assert [e["id"] for e in boards.hot] == [i] and boards.hot[0]["provisional"] and boards.provisional


def test_fast_riser_beats_slow_one(stack):
    db, rk = stack["db"], stack["ranker"]
    fast = add_item(db, "reddit", "fast", published=NOW - 7200, author="f")
    slow = add_item(db, "reddit", "slow", published=NOW - 7200, author="s")
    grow(db, fast, NOW - 1800, 4, 600, d_likes=80)
    grow(db, slow, NOW - 1800, 4, 600, d_likes=2)
    ids = [e["id"] for e in rk.run_once(now=NOW).hot]
    assert ids == [fast, slow]


def test_young_item_beats_old_item_with_same_velocity(stack):
    db, rk = stack["db"], stack["ranker"]
    young = add_item(db, "reddit", "young", published=NOW - 1800, author="y")
    old = add_item(db, "reddit", "old", published=NOW - 40 * 3600, author="o")
    for i in (young, old):
        grow(db, i, NOW - 1800, 4, 600, d_likes=20)
    ids = [e["id"] for e in rk.run_once(now=NOW).hot]
    assert ids == [young, old]


def test_cross_platform_normalisation_keeps_both_platforms_on_top(stack):
    """YouTube-ის სიჩქარე 100× მეტია, მაგრამ z-ნორმალიზაციის გამო Reddit-ის ლიდერიც ტოპშია."""
    db, rk = stack["db"], stack["ranker"]
    yt, rd = [], []
    for k in range(10):
        i = add_item(db, "youtube", f"y{k}", published=NOW - 3600, author=f"yc{k}")
        grow(db, i, NOW - 1800, 4, 600, d_likes=2000 * (k + 1), views=10_000, v_step=50_000)
        yt.append(i)
        j = add_item(db, "reddit", f"r{k}", published=NOW - 3600, author=f"ru{k}")
        grow(db, j, NOW - 1800, 4, 600, d_likes=20 * (k + 1))
        rd.append(j)
    top4 = [e["platform"] for e in rk.run_once(now=NOW).hot[:4]]
    assert "reddit" in top4 and "youtube" in top4
    top = rk.run_once(now=NOW).hot
    assert {top[0]["id"], top[1]["id"]} == {yt[-1], rd[-1]}


def test_author_cap_in_top_100(stack):
    db, rk = stack["db"], stack["ranker"]
    for k in range(6):
        i = add_item(db, "reddit", f"s{k}", published=NOW - 3600, author="spammer")
        grow(db, i, NOW - 1800, 4, 600, d_likes=500 - k)
    for k in range(3):
        i = add_item(db, "reddit", f"n{k}", published=NOW - 3600, author=f"normal{k}")
        grow(db, i, NOW - 1800, 4, 600, d_likes=1 + k)
    hot = rk.run_once(now=NOW).hot
    assert sum(1 for e in hot if e["author"] == "spammer") == 3
    assert len(hot) == 6


def test_nsfw_and_duplicates_excluded(stack, cfg):
    db, rk = stack["db"], stack["ranker"]
    ok = add_item(db, "reddit", "ok", published=NOW - 3600, author="a")
    nsfw = add_item(db, "reddit", "nsfw", published=NOW - 3600, author="b", nsfw=1)
    dup = add_item(db, "youtube", "dup", published=NOW - 3600, author="c")
    cluster = db.execute(
        "INSERT INTO clusters(created_at,updated_at,title,summary) VALUES(?,?,?,?)",
        (NOW, NOW, "Shared story", "Shared summary"),
    ).lastrowid
    db.execute("UPDATE items SET cluster_id=? WHERE id IN (?,?)", (cluster, ok, dup))
    for i in (ok, nsfw, dup):
        grow(db, i, NOW - 1800, 4, 600, d_likes=50)
    hot = rk.run_multilingual_once(now=NOW).hot
    assert len(hot) == 1
    assert hot[0]["source_count"] == 2
    assert len(hot[0]["also"]) == 1


def test_stale_items_leave_hot_but_stay_on_day_board(stack):
    db, rk = stack["db"], stack["ranker"]
    i = add_item(db, "reddit", "stale", published=NOW - 5 * 3600, author="a")
    j = add_item(db, "reddit", "live", published=NOW - 5 * 3600, author="b")
    grow(db, i, NOW - 4 * 3600, 4, 600, d_likes=50)         # ბოლო კადრი 3.5 სთ-ის წინაა
    grow(db, j, NOW - 1800, 4, 600, d_likes=10)
    boards = rk.run_once(now=NOW)
    assert [e["id"] for e in boards.hot if not e["provisional"]] == [j]
    assert {e["id"] for e in boards.day} == {i, j}


def test_day_board_uses_cumulative_engagement_without_decay(stack):
    db, rk = stack["db"], stack["ranker"]
    big = add_item(db, "reddit", "big", published=NOW - 20 * 3600, author="a")
    small = add_item(db, "reddit", "small", published=NOW - 600, author="b")
    grow(db, big, NOW - 1800, 4, 600, d_likes=5)             # ბევრი ლაიქი, ნელი ზრდა
    for k in range(4):
        add_snap(db, small, NOW - 1800 + k * 600, likes=1 + k, comments=0)
    day = rk.run_once(now=NOW).day
    assert day[0]["id"] == big


def test_incremental_state_matches_full_recompute(stack):
    """ორ ნაწილად დამუშავება იგივე სიჩქარეს იძლევა, რასაც ერთბაშად."""
    db, rk = stack["db"], stack["ranker"]
    i = add_item(db, "reddit", "inc", published=NOW - 3600, author="a")
    add_snap(db, i, NOW - 3000, likes=0)
    add_snap(db, i, NOW - 2400, likes=30)
    rk.run_once(now=NOW - 2300)
    add_snap(db, i, NOW - 1800, likes=50)
    add_snap(db, i, NOW - 1200, likes=100)
    rk.run_once(now=NOW)
    v_inc = db.one("SELECT velocity, n FROM scores WHERE item_id=?", (i,))

    from app.config import Config
    from app.db import DB
    from app.metrics import Metrics
    from app.ranker import Ranker
    db2 = DB(":memory:")
    j = add_item(db2, "reddit", "inc", published=NOW - 3600, author="a")
    for ts, likes in ((NOW - 3000, 0), (NOW - 2400, 30), (NOW - 1800, 50), (NOW - 1200, 100)):
        add_snap(db2, j, ts, likes=likes)
    Ranker(db2, Config(), Metrics()).run_once(now=NOW)
    v_full = db2.one("SELECT velocity, n FROM scores WHERE item_id=?", (j,))
    assert v_inc["n"] == v_full["n"] == 4
    assert abs(v_inc["velocity"] - v_full["velocity"]) < 1e-6


def test_latency_metric_recorded(stack):
    db, rk, m = stack["db"], stack["ranker"], stack["metrics"]
    i = add_item(db, "reddit", "lat", published=NOW - 3600, first_seen=NOW - 100, author="a")
    grow(db, i, NOW - 1800, 4, 600, d_likes=10)
    rk.run_once(now=NOW)
    assert m.latency_p95() == 100


def test_cold_start_pads_both_boards_with_single_snapshot_items(stack):
    db, rk = stack["db"], stack["ranker"]
    ready = add_item(db, "reddit", "ready", published=NOW - 3600, author="r")
    grow(db, ready, NOW - 1800, 4, 600, d_likes=30)
    young = []
    for k in range(5):
        i = add_item(db, "youtube", f"young{k}", published=NOW - 3600, author=f"y{k}")
        add_snap(db, i, NOW - 60, views=1000 * (k + 1), likes=10)
        young.append(i)
    boards = rk.run_once(now=NOW)
    for lst in (boards.hot, boards.day):
        assert lst[0]["id"] == ready and not lst[0]["provisional"]          # რეალური რეიტინგი ყოველთვის პირველია
        assert {e["id"] for e in lst[1:]} == set(young) and all(e["provisional"] for e in lst[1:])
    assert boards.provisional is True


def test_ingest_persists_hls_url_and_ranker_exposes_it(stack):
    ing, db, rk = stack["ingestor"], stack["db"], stack["ranker"]
    hls = "https://v.redd.it/abc123/HLSPlaylist.m3u8?token=valid"
    ing.ingest([raw("reddit-hls", platform="reddit", hls_url=hls)], now=NOW)
    row = db.one("SELECT hls_url FROM items WHERE external_id='reddit-hls'")
    assert row["hls_url"] == hls
    item_id = db.one("SELECT id FROM items WHERE external_id='reddit-hls'")["id"]
    loaded = rk._load_items({item_id})
    assert loaded[item_id]["hls_url"] == hls


def test_civilge_article_and_x_post_share_cluster_not_item_identity(stack):
    from app.models import RawItem

    ing, db = stack["ingestor"], stack["db"]
    canonical = "https://civil.ge/archives/987654"
    article = RawItem(
        platform="civilge", external_id="987654", url=canonical, canonical_url=canonical,
        type="post", published_at=NOW - 600, title="Stray dog law update",
        body="Civil Georgia article text", author="Civil Georgia",
    )
    x_post = RawItem(
        platform="x", external_id="tweet987654", url="https://x.com/CivilGe/status/123456",
        canonical_url=canonical, type="post", published_at=NOW - 500,
        title="Civil Georgia post", body="Article link", author="CivilGe", likes=42, comments=5,
    )
    first = ing.ingest([article], now=NOW)
    second = ing.ingest([x_post], now=NOW + 60)
    assert first.new == 1
    assert second.new == 1 and second.updated == 0
    rows = db.query("SELECT platform, canonical_url, cluster_id, dup_of FROM items ORDER BY id")
    assert len(rows) == 2
    assert rows[0]["platform"] == "civilge" and rows[1]["platform"] == "x"
    assert rows[0]["canonical_url"] == rows[1]["canonical_url"] == canonical
    assert rows[0]["cluster_id"] == rows[1]["cluster_id"]
    assert rows[0]["dup_of"] is None and rows[1]["dup_of"] is None
    snap = db.one("SELECT likes, comments FROM snapshots WHERE item_id=(SELECT id FROM items WHERE platform='x')")
    assert snap["likes"] == 42 and snap["comments"] == 5


def test_civilge_refresh_does_not_erase_existing_x_metrics(stack):
    from app.models import RawItem

    ing, db = stack["ingestor"], stack["db"]
    canonical = "https://civil.ge/archives/987655"
    x_post = RawItem(
        platform="x", external_id="tweet987655", url="https://x.com/CivilGe/status/123457",
        canonical_url=canonical, type="post", published_at=NOW - 700,
        title="Civil Georgia post", body="Article link", author="CivilGe", likes=42, comments=5,
    )
    article = RawItem(
        platform="x", external_id="civilge:987655", url=canonical, canonical_url=canonical,
        type="photo", published_at=NOW - 600, title="Stray dog law update",
        body="Civil Georgia article text", author="Civil Georgia", venue="Civil.ge RSS",
    )
    ing.ingest([x_post], now=NOW)
    ing.ingest([article], now=NOW + 60)
    row = db.one("SELECT platform, external_id, url FROM items")
    assert row["platform"] == "x"
    assert row["external_id"] == "tweet987655" and row["url"] == "https://x.com/CivilGe/status/123457"
    snap = db.one("SELECT likes, comments FROM snapshots ORDER BY taken_at DESC LIMIT 1")
    assert snap["likes"] == 42 and snap["comments"] == 5


def test_civilge_article_merges_into_x_item_and_keeps_x_metrics(stack):
    ing, db = stack["ingestor"], stack["db"]
    canonical = "https://civil.ge/archives/987654"
    x_item = RawItem(platform="x", external_id="123456789", url="https://x.com/CivilGe/status/123456789",
                     canonical_url=canonical, type="post", published_at=NOW - 600,
                     title="CivilGe update", body="Short X post text", author="CivilGe",
                     views=120, likes=15, comments=2, shares=3)
    article = RawItem(platform="x", external_id="civilge:987654", url=canonical,
                      canonical_url=canonical, type="post", published_at=NOW - 590,
                      title="Full Civil.ge article title", body="Longer Civil.ge article excerpt",
                      author="Civil Georgia", author_url="https://civil.ge/",
                      venue="Civil.ge RSS", genre="news")
    ing.ingest([x_item], now=NOW)
    ing.ingest([article], now=NOW + 10)
    rows = db.query("SELECT * FROM items WHERE canonical_url=?", (canonical,))
    assert len(rows) == 1
    assert rows[0]["platform"] == "x"
    assert rows[0]["external_id"] == "123456789"
    assert rows[0]["body"] == "Longer Civil.ge article excerpt"
    snap = db.one("SELECT likes, comments, shares FROM snapshots WHERE item_id=?", (rows[0]["id"],))
    assert (snap["likes"], snap["comments"], snap["shares"]) == (15, 2, 3)


def test_civilge_first_then_x_still_creates_one_x_item(stack):
    ing, db = stack["ingestor"], stack["db"]
    canonical = "https://civil.ge/archives/987655"
    article = RawItem(platform="x", external_id="civilge:987655", url=canonical,
                      canonical_url=canonical, type="post", published_at=NOW - 600,
                      title="Civil.ge article", body="Article text", author="Civil Georgia",
                      venue="Civil.ge RSS", genre="news")
    x_item = RawItem(platform="x", external_id="987654321", url="https://x.com/CivilGe/status/987654321",
                     canonical_url=canonical, type="post", published_at=NOW - 590,
                     title="X post", body="X post text", author="CivilGe",
                     views=200, likes=20, comments=3, shares=4)
    ing.ingest([article], now=NOW)
    ing.ingest([x_item], now=NOW + 10)
    rows = db.query("SELECT * FROM items WHERE canonical_url=?", (canonical,))
    assert len(rows) == 1 and rows[0]["platform"] == "x"
    assert rows[0]["external_id"] == "civilge:987655"
    assert db.one("SELECT COUNT(*) c FROM snapshots WHERE item_id=? AND likes IS NOT NULL", (rows[0]["id"],))["c"] == 1


# ---------------------- platform floor regression ----------------------
def test_platform_floor_reserves_each_platform_before_global_score_fill():
    from app.ranker import _with_platform_floor

    items = [
        *[({"id": f"yt{i}", "platform": "youtube"}, 100 - i) for i in range(8)],
        *[({"id": f"rd{i}", "platform": "reddit"}, 20 - i) for i in range(8)],
    ]
    items.sort(key=lambda item: item[1], reverse=True)

    selected = _with_platform_floor(items, size=6, floor=2)

    assert len(selected) == 6
    assert sum(item[0]["platform"] == "youtube" for item in selected) >= 2
    assert sum(item[0]["platform"] == "reddit" for item in selected) >= 2
    assert [item[1] for item in selected] == sorted(
        (item[1] for item in selected), reverse=True
    )


def test_platform_floor_handles_zero_size_and_more_platforms_than_slots():
    from app.ranker import _with_platform_floor

    items = [
        ({"id": "yt", "platform": "youtube"}, 30),
        ({"id": "rd", "platform": "reddit"}, 20),
        ({"id": "rss", "platform": "rss"}, 10),
    ]

    assert _with_platform_floor(items, size=0, floor=2) == []
    selected = _with_platform_floor(items, size=2, floor=2)
    assert {item[0]["platform"] for item in selected} == {"youtube", "reddit"}


def test_provisional_candidates_are_included_in_platform_floor_selection(stack):
    from dataclasses import replace
    from app.ranker import Ranker

    db, cfg, metrics = stack["db"], stack["cfg"], stack["metrics"]
    cfg = replace(cfg, board_size=6, author_cap=10, author_cap_window=100)

    for k in range(5):
        item = add_item(db, "youtube", f"ready-yt-{k}", published=NOW - 3600, author=f"ready-{k}")
        grow(db, item, NOW - 1800, 4, 600, d_likes=20 + k * 5)

    # Three high-scoring provisional YouTube items would previously consume
    # the single remaining hot/day slot before the Reddit provisional item.
    for k in range(3):
        item = add_item(db, "youtube", f"young-yt-{k}", published=NOW - 1800, author=f"young-yt-{k}")
        add_snap(db, item, NOW - 60, views=1000 * (k + 1), likes=100 * (k + 1))
    reddit = add_item(
        db, "reddit", "young-reddit", published=NOW - 1800,
        author="young-reddit", itype="post",
    )
    add_snap(db, reddit, NOW - 60, likes=5)

    boards = Ranker(db, cfg, metrics).run_once(now=NOW)

    assert len(boards.hot) == 6
    assert len(boards.day) == 6
    assert any(item["id"] == reddit and item["provisional"] for item in boards.hot)
    assert any(item["id"] == reddit and item["provisional"] for item in boards.day)
    assert boards.provisional is True
