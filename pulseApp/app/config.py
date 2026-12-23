"""კონფიგურაცია: ყველაფერი გარემოს ცვლადებიდან ან .env ფაილიდან. წონები და ზღვრები აქაა, კოდში არა."""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_REDDIT_SOURCES = (
    "worldnews/hot", "technology/hot", "science/hot", "videos/hot",
    "gaming/hot", "movies/hot", "sports/hot", "music/hot", "space/hot",
    # საქართველოს თემატური საზოგადოებები — hot ფიდი
    "sakartvelo/hot", "sakartvelo_ge/hot", "tbilisi/hot", "batumi/hot",
    # დამატებითი ქართული ენის/საზოგადოების წყაროები
    "kartvelian/hot", "georgia_sakartvelo/hot", "realgeorgia/hot",
)

DEFAULT_WEIGHTS = {"youtube": 1.0, "reddit": 1.0, "instagram": 1.0, "x": 1.0, "civilge": 1.0}
DEFAULT_SOCIAL_BLOCKED = ("nsfw", "porn", "xxx", "onlyfans", "gore")


def _load_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.split(" #", 1)[0].strip().strip('"').strip("'")
        out[key.strip()] = val
    return out


def _read_api_key(path: Path) -> str:
    """Read the repository's plain-text API key file, or a KEY=value line."""
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if value.startswith("YT_API_KEY="):
            value = value.partition("=")[2].strip().strip('"').strip("'")
        return value
    return ""


def _bool(v: str) -> bool:
    return v.strip().lower() in ("1", "true", "yes", "on")


def _csv(v: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in v.split(",") if x.strip())


def _weights(v: str) -> dict[str, float]:
    out = dict(DEFAULT_WEIGHTS)
    for part in _csv(v):
        name, _, num = part.partition(":")
        try:
            out[name.strip().lower()] = float(num)
        except ValueError:
            continue
    return out


@dataclass(frozen=True)
class Config:
    # --- სერვერი
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: str = str(ROOT / "data" / "pulsefeed.db")
    db_warn_mb: int = 400  # log a warning when the database file exceeds this size
    demo: bool = False
    trust_proxy: bool = False            # ჰოსტინგზე (Render) რეალური IP მოდის X-Forwarded-For-იდან
    refresh_secret: str = ""
    embedding_api_url: str = ""
    embedding_api_key: str = ""
    embedding_model: str = "intfloat/multilingual-e5-small"

    # --- YouTube
    yt_api_key: str = ""
    yt_regions: tuple[str, ...] = ("US", "GB", "DE", "IN", "BR", "GE")
    yt_daily_budget: int = 9000          # ოფიციალური ლიმიტი 10 000; 1000 რეზერვია
    yt_discover_s: int = 600
    yt_refresh_s: int = 300
    yt_refresh_max: int = 300
    # ჟანრების მიხედვით ცალკე შეგროვება (mostPopular თითქმის მხოლოდ გეიმინგს/მუსიკას იძლევა): 1 ერთეული თითო (კატეგორია×რეგიონი)
    yt_categories: tuple[str, ...] = ("10", "17", "20", "25", "28", "23", "24", "27", "15", "26")
    yt_category_regions: tuple[str, ...] = ("US", "GB", "DE", "IN", "BR", "GE")
    yt_category_s: int = 1200
    yt_georgia_search_s: int = 3600   # ქართული ძიება ყოველ საათში (24 ძიება დღეში)
    yt_georgia_window_h: int = 24     # მხოლოდ ბოლო 24 სთ-ში დადებული ვიდეოები

    # --- Reddit
    reddit_sources: tuple[str, ...] = DEFAULT_REDDIT_SOURCES
    reddit_poll_s: int = 300
    reddit_user_agent: str = "pulsefeed/1.0 (personal self-hosted aggregator)"

    # --- Instagram და X (უავტორიზაციო საჯარო გვერდები; ცარიელი = გამორთულია)
    instagram_accounts: tuple[str, ...] = ()
    instagram_poll_s: int = 900
    x_accounts: tuple[str, ...] = ()
    x_poll_s: int = 900
    x_max_age_days: int = 30             # X-ის პოსტების ასაკის ზღვარი
    x_stale_after_days: int = 3
    civilge_poll_s: int = 900
    social_blocked_words: tuple[str, ...] = DEFAULT_SOCIAL_BLOCKED

    # --- რანჟირება
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    ema_alpha: float = 0.4
    gravity: float = 1.5
    min_samples: int = 2
    rank_interval_s: int = 300
    hot_fresh_min: int = 45              # დაფაზე მხოლოდ ისინი, ვისი სტატისტიკა ამაზე ახალია
    hot_ttl_h: int = 26                  # "დღის" დაფის ფანჯარა
    max_age_h: int = 168                 # ამაზე ძველი პოსტი დაფაზე არ ჩანს
    author_cap: int = 3
    author_cap_window: int = 100
    board_size: int = 500
    page_size: int = 60

    # --- API
    rate_ip_per_min: int = 120
    sse_max_per_ip: int = 3
    nsfw_filter: bool = True
    retention_days: int = 14
    snapshot_retention_days: int = 7


def load_config(**overrides) -> Config:
    # ცარიელი გარემოს ცვლადი (მაგ. ჰოსტინგის პანელში დაუწერელი) .env-ის მნიშვნელობას არ აუქმებს
    env = {**_load_dotenv(ROOT / ".env"), **{k: v for k, v in os.environ.items() if v != ""}}
    g = env.get
    on_render = bool(g("RENDER"))        # Render ამ ცვლადს ავტომატურად აყენებს: ხელით კონფიგურაცია არ სჭირდება
    cfg = Config(
        host=g("HOST", "0.0.0.0" if on_render else "127.0.0.1"),
        port=int(g("PORT", "8000")),
        db_path=g("DB_PATH", str(ROOT / "data" / "pulsefeed.db")),
        db_warn_mb=int(g("DB_WARN_MB", "400")),
        demo=_bool(g("PULSEFEED_DEMO", "0")),
        trust_proxy=_bool(g("TRUST_PROXY", "1" if on_render else "0")),
        refresh_secret=g("PULSEFEED_REFRESH_SECRET", "").strip(),
        embedding_api_url=g("EMBEDDING_API_URL", "").strip(),
        embedding_api_key=g("EMBEDDING_API_KEY", "").strip(),
        embedding_model=g("EMBEDDING_MODEL", "intfloat/multilingual-e5-small").strip(),
        yt_api_key=g("YT_API_KEY", "").strip() or _read_api_key(ROOT / "api"),
        yt_regions=_csv(g("YT_REGIONS", "US,GB,DE,IN,BR,GE")),
        yt_daily_budget=int(g("YT_DAILY_BUDGET", "9000")),
        yt_discover_s=int(g("YT_DISCOVER_S", "600")),
        yt_refresh_s=int(g("YT_REFRESH_S", "300")),
        yt_refresh_max=int(g("YT_REFRESH_MAX", "300")),
        yt_categories=_csv(g("YT_CATEGORIES", "10,17,20,25,28,23,24,27,15,26")),
        yt_category_regions=_csv(g("YT_CATEGORY_REGIONS", "US,GB,DE,IN,BR,GE")),
        yt_category_s=int(g("YT_CATEGORY_S", "1200")),
        yt_georgia_search_s=int(g("YT_GEORGIA_SEARCH_S", "3600")),
        yt_georgia_window_h=int(g("YT_GEORGIA_WINDOW_H", "24")),
        reddit_sources=tuple(dict.fromkeys((*DEFAULT_REDDIT_SOURCES, *_csv(g("REDDIT_SOURCES", ""))))),
        reddit_poll_s=int(g("REDDIT_POLL_S", "300")),
        reddit_user_agent=g("REDDIT_USER_AGENT", "pulsefeed/1.0 (personal self-hosted aggregator)"),
        instagram_accounts=_csv(g("INSTAGRAM_ACCOUNTS", "")),
        instagram_poll_s=int(g("INSTAGRAM_POLL_S", "900")),
        x_accounts=_csv(g("X_ACCOUNTS", "")),
        x_poll_s=int(g("X_POLL_S", "900")),
        x_max_age_days=max(1, min(90, int(g("X_MAX_AGE_DAYS", "30")))),
        x_stale_after_days=max(1, min(30, int(g("X_STALE_AFTER_DAYS", "3")))),
        civilge_poll_s=max(300, min(3600, int(g("CIVILGE_POLL_S", "900")))),
        social_blocked_words=_csv(g("SOCIAL_BLOCKED_WORDS", ",".join(DEFAULT_SOCIAL_BLOCKED))),
        weights=_weights(g("WEIGHTS", "")),
        gravity=float(g("GRAVITY", "1.5")),
        min_samples=int(g("MIN_SAMPLES", "2")),
        rank_interval_s=int(g("RANK_INTERVAL_S", "300")),
        hot_ttl_h=int(g("HOT_TTL_H", "26")),
        rate_ip_per_min=int(g("RATE_IP_PER_MIN", "120")),
        sse_max_per_ip=int(g("SSE_MAX_PER_IP", "3")),
        nsfw_filter=_bool(g("NSFW_FILTER", "true")),
    )
    return replace(cfg, **overrides) if overrides else cfg
