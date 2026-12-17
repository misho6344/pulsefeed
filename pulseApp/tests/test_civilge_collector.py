from app.collectors.civilge import parse_civilge_feed


def test_civilge_rss_parses_article_canonical_date_and_image():
    xml = """<?xml version="1.0"?>
    <rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
      <channel><item>
        <title>Stray dog law update</title>
        <link>https://civil.ge/archives/987654</link>
        <guid>https://civil.ge/archives/987654</guid>
        <pubDate>Thu, 17 Dec 2026 19:22:00 +0000</pubDate>
        <description><![CDATA[Georgia news story]]></description>
        <media:content url="https://civil.ge/wp-content/uploads/example.jpg" medium="image"/>
      </item></channel>
    </rss>"""
    items = parse_civilge_feed(xml, now=1797537600)
    assert len(items) == 1
    item = items[0]
    assert item.platform == "x"
    assert item.external_id == "civilge:987654"
    assert item.canonical_url == "https://civil.ge/archives/987654"
    assert item.thumb_url == "https://civil.ge/wp-content/uploads/example.jpg"
