"""ჟანრები: ერთიანი სია YouTube-ის კატეგორიებისა და Reddit-ის საბრედიტებისთვის."""
from __future__ import annotations

GENRES = (
    "news", "sports", "music", "gaming", "entertainment", "comedy",
    "tech", "science", "business", "education", "lifestyle", "animals", "other",
)

# YouTube snippet.categoryId → ჟანრი
YT_CATEGORIES = {
    "1": "entertainment", "2": "lifestyle", "10": "music", "15": "animals", "17": "sports",
    "18": "entertainment", "19": "lifestyle", "20": "gaming", "21": "lifestyle", "22": "lifestyle",
    "23": "comedy", "24": "entertainment", "25": "news", "26": "lifestyle", "27": "education",
    "28": "tech", "29": "other", "30": "entertainment", "31": "entertainment", "32": "entertainment",
    "33": "entertainment", "34": "comedy", "35": "other", "36": "entertainment", "37": "entertainment",
    "38": "entertainment", "39": "entertainment", "40": "entertainment", "41": "entertainment",
    "42": "lifestyle", "43": "entertainment", "44": "entertainment",
}

_SUBS = {
    "news": "worldnews news politics worldpolitics upliftingnews anime_titties europe ukraine geopolitics usanews",
    "sports": "sports soccer nba nfl formula1 baseball hockey mma tennis cricket golf boxing cfb nbaspurs",
    "music": "music listentothis hiphopheads popheads indieheads metal",
    "gaming": "gaming games pcgaming playstation xbox nintendo steam leagueoflegends minecraft fortnite",
    "entertainment": "movies television netflix marvelstudios starwars anime pop_culture entertainment celebrity",
    "comedy": "funny memes jokes dankmemes me_irl comedyheaven oddlysatisfying wholesomememes",
    "tech": "technology programming gadgets apple android futurology artificial openai chatgpt",
    "science": "science space askscience physics biology astronomy chemistry",
    "education": "todayilearned explainlikeimfive askhistorians history lifeprotips youshouldknow",
    "lifestyle": "food cooking diy mildlyinteresting pics earthporn itookapicture fitness travel fashion",
    "animals": "aww cats dogs animalsbeingbros rarepuppers natureisfuckinglit",
    "business": "business wallstreetbets economics personalfinance investing stocks entrepreneur smallbusiness",
}
SUBREDDIT_GENRES = {sub: g for g, subs in _SUBS.items() for sub in subs.split()}


def genre_for_subreddit(sub: str | None) -> str:
    return SUBREDDIT_GENRES.get((sub or "").lower(), "other")


def genre_for_youtube(category_id: str | None) -> str:
    return YT_CATEGORIES.get(str(category_id or ""), "other")



def genre_for_rss(title: str | None, body: str | None) -> str:
    """Multilingual deterministic classifier, including Georgian RSS headlines."""
    text = f"{title or ''} {body or ''}".lower()
    keywords = {
        "tech": (
            "technology", "artificial intelligence", "cybersecurity", "software", "startup",
            "ტექნოლოგ", "ხელოვნური ინტელექტ", "კიბერუსაფრთხ", "პროგრამულ", "აპლიკაცი", "სტარტაპ",
            "технолог", "искусственн", "кибербезопас", "программ",
        ),
        "science": (
            "science", "scientific", "research", "study", "discovery", "climate", "environment",
            "მეცნიერ", "კვლევა", "აღმოჩენა", "ექსპერიმენტ", "ლაბორატორ", "კლიმატ", "ეკოლოგ",
            "გარემოს დაც", "биолог", "наук", "исследован", "учен", "климат",
        ),
        "business": (
            "business", "economy", "economic", "market", "finance", "company", "stocks",
            "investment", "bank", "inflation", "ბიზნეს", "ეკონომ", "ფინანს", "ბაზარ", "კომპანი",
            "ინვესტ", "საფონდო", "ბანკ", "ინფლაცი", "მეწარმ", "კომერც", "სოფლის მეურნ", "აგრო",
            "компан", "эконом", "бизнес", "финанс", "рынок", "инвест", "банк",
        ),
        "sports": (
            "sports", "football", "soccer", "basketball", "tennis", "rugby", "championship",
            "სპორტ", "ფეხბურთ", "კალათბურთ", "რაგბი", "ჩოგბურთ", "ოლიმპიად", "ჩემპიონატ", "ტურნირ",
            "спорт", "футбол", "баскетбол", "регби", "теннис",
        ),
        "education": (
            "education", "school", "university", "student", "curriculum",
            "განათლებ", "სკოლ", "უნივერსიტეტ", "სტუდენტ", "სასწავლო", "აკადემი", "ლექცი",
            "образован", "школ", "университет", "студент",
        ),
        "animals": (
            "animals", "animal", "pets", "cats", "dogs", "ცხოველ", "ძაღლ", "კატა", "ვეტერინ",
            "животн", "собак", "кошк",
        ),
        "gaming": (
            "gaming", "video game", "esports", "ვიდეოთამაშ", "გეიმინგ", "киберспорт", "видеоигр",
        ),
        "music": (
            "music", "concert", "album", "song", "მუსიკ", "კონცერტ", "ალბომ", "სიმღერ",
            "музык", "концерт", "альбом", "песн",
        ),
        "comedy": (
            "comedy", "humor", "იუმორ", "ხუმრობ", "комеди", "юмор",
        ),
        "entertainment": (
            "entertainment", "cinema", "movie", "film", "actor", "theatre", "showbiz",
            "კინო", "ფილმ", "სერიალ", "მსახიობ", "თეატრ", "შოუბიზნ", "ხელოვნ", "ლიტერატურ",
            "кино", "фильм", "сериал", "актёр", "театр",
        ),
        "lifestyle": (
            "health", "medicine", "medical", "wellness", "travel", "tourism", "food",
            "ჯანდაც", "მედიცინ", "ჯანმრთელ", "მოგზაურ", "ტურიზმ", "კვებ", "ჯანსაღ",
            "здравоохран", "медицин", "здоров", "путешеств", "туризм",
        ),
    }
    for genre, terms in keywords.items():
        if any(term in text for term in terms):
            return genre
    return "news"
