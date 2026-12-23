from app.collectors.reddit import parse_hot_rss

SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>r/sakartvelo</title>
  <entry>
    <author><name>/u/tester</name></author>
    <id>t3_abc123</id>
    <link href="https://www.reddit.com/r/sakartvelo/comments/abc123/hello/"/>
    <updated>2026-12-22T10:00:00+00:00</updated>
    <published>2026-12-22T09:00:00+00:00</published>
    <title>გამარჯობა &amp; მადლობა</title>
  </entry>
  <entry>
    <author><name>/u/[deleted]</name></author>
    <id>t3_def456</id>
    <link href="http://insecure.example/"/>
    <updated>2026-12-22T10:00:00+00:00</updated>
    <title>skipped: non-https link</title>
  </entry>
</feed>
"""


def test_parse_hot_rss_keeps_valid_entries_and_drops_invalid():
    items = parse_hot_rss(SAMPLE, "sakartvelo")
    assert [i.external_id for i in items] == ["abc123"]
    item = items[0]
    assert item.platform == "reddit"
    assert item.url == "https://www.reddit.com/r/sakartvelo/comments/abc123/hello/"
    assert item.title == "გამარჯობა & მადლობა"
    assert item.venue == "r/sakartvelo"
    assert item.author == "u/tester"
    assert item.published_at > 0
    # The RSS feed has no score or comment counts; they must stay empty, not zero.
    assert item.likes is None and item.comments is None


def test_moderator_removed_posts_are_skipped():
    from app.collectors.reddit import parse_archive_posts
    payload = {"data": [
        {"id": "ok1", "created_utc": 1797000000, "subreddit": "a", "title": "fine", "selftext": "text", "url": "x"},
        {"id": "rm1", "created_utc": 1797000000, "subreddit": "a", "title": "gone", "selftext": "[removed]", "url": "x"},
        {"id": "rm2", "created_utc": 1797000000, "subreddit": "a", "title": "gone", "selftext": "",
         "removed_by_category": "moderator", "url": "x"},
    ]}
    assert [i.external_id for i in parse_archive_posts(payload)] == ["ok1"]


def test_parse_apify_rows_keeps_real_metrics_and_skips_removed():
    from app.collectors.reddit import parse_apify_items
    rows = [
        {"id": "t3_ap1", "title": "Top post", "url": "https://www.reddit.com/r/batumi/comments/ap1/x/",
         "createdAt": "2026-12-23T08:00:00Z", "author": "someone", "score": 42, "numComments": 7},
        {"id": "ap2", "title": "[ Removed by moderator ]", "url": "https://www.reddit.com/r/batumi/comments/ap2/x/",
         "createdAt": "2026-12-23T08:00:00Z"},
        {"id": "ap3", "title": "no date", "url": "https://www.reddit.com/r/batumi/comments/ap3/x/"},
    ]
    items = parse_apify_items(rows, "batumi")
    assert [i.external_id for i in items] == ["ap1"]
    assert items[0].likes == 42 and items[0].comments == 7
    assert items[0].published_at > 0


def test_db_size_report_counts_wal_and_flags_limit(tmp_path):
    from app.services import db_size_report
    db = tmp_path / "x.db"
    db.write_bytes(b"0" * (2 * 1024 * 1024))
    (tmp_path / "x.db-wal").write_bytes(b"0" * (1024 * 1024))
    report = db_size_report(str(db), 2)
    assert report["db_mb"] == 3.0 and report["db_over_limit"] is True
    assert db_size_report(str(db), 0)["db_over_limit"] is False
