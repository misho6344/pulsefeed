# PulseFeed

რეალურ დროში მზარდი კონტენტის აგრეგატორი (YouTube + Reddit). აპლიკაცია `pulseApp/` საქაღალდეშია.

გაშვება: `pulseApp/README.md`. მოკლედ: `pulseApp/.env`-ში `YT_API_KEY=...`, მერე `pulseApp/start.bat`.
ტესტები: `cd pulseApp && pip install -r requirements-dev.txt && python -m pytest -q tests`.

> ⚠ ამ სატესტო რეპოში `.env` და `api_key.txt` კომიტშია. სატესტოდ ეს ნებადართულია, მაგრამ გასაღები git-ის ისტორიაში რჩება:
> რეალურ გამოყენებამდე შეცვალე (Google Cloud Console → Credentials) და ორივე ფაილი `.gitignore`-ში გადაიტანე.
