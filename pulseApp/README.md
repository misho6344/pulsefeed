# PulseFeed (ქართული / Русский / English)

ერთიანი სამენოვანი კონტენტის აგრეგატორი. აგროვებს საჯარო RSS სიახლეებს და ინარჩუნებს არსებულ YouTube/Reddit კოლექტორებს. ანგარიში, cookie და ტრეკინგი არ არის.

## გაშვება (Windows)
1. დააყენე Python 3.11 ან ახალი (python.org; ინსტალერში მონიშნე **Add Python to PATH**).
2. ამ საქაღალდეში გახსენი `.env.example`, დააკოპირე როგორც `.env` და `YT_API_KEY=`-ის შემდეგ ჩასვი შენი YouTube გასაღები.
3. ორჯერ დააწკაპუნე `start.bat`-ზე. გახსენი http://127.0.0.1:8000


RSS წყაროები პირველ გაშვებაზე დაუყოვნებლივ მოწმდება; შემდეგ თითოეული თავისი ინტერვალით ახლდება. YouTube/Reddit-ის არსებული კოლექტორები უცვლელი ციკლით მუშაობს.
ინტერფეისის სწრაფად სანახავად: `.env`-ში ჩაწერე `PULSEFEED_DEMO=1` (ყალბი მონაცემები, ინტერნეტი არ სჭირდება).

## რა ხდება შიგნით
- **YouTube**: ყოველ 10 წთ-ში `mostPopular` 6 რეგიონზე; ჟანრების ჩარტები ყოველ 20 წთ-ში 6 რეგიონზე (მათ შორის საქართველო / `GE`); ყოველ 5 წთ-ში ბოლო 26 სთ-ის ვიდეოების სტატისტიკის განახლება. დღიური ბიუჯეტი 9000 ერთეული (ლიმიტი 10 000). საქართველოს რეგიონი ზრდის ქართული კონტენტის აღმოჩენის შანსს, თუმცა YouTube-ის რეგიონული ჩარტი ყველა ვიდეოს ქართულ ენაზე ყოფნას არ უზრუნველყოფს.
- **Reddit**: საჯარო პოსტები მოდის უფასო Arctic Shift API-დან (`arctic-shift.photon-reddit.com`) — Reddit-ის ანგარიში, Cookie, API გასაღები ან გადახდა არ სჭირდება. ყოველ 5 წთ-ში მოწმდება ქართული და საერთაშორისო საბრედიტები; ენა სათაურისა და ტექსტის დამწერლობით განისაზღვრება. API არქივია და არა ოფიციალური live feed: ახალი პოსტები შეიძლება მცირე დაგვიანებით გამოჩნდეს, ხოლო სერვისს uptime გარანტია არ აქვს. ქულები/კომენტარების რაოდენობა შეიძლება დაახლოებით 36 საათის შემდეგ განახლდეს.
- **ჟანრი**: ზედა პანელში არჩევანი (ახალი ამბები, სპორტი, მუსიკა, გეიმინგი, იუმორი, ტექნოლოგიები...). YouTube-ზე ჟანრი ვიდეოს კატეგორიიდან მოდის, Reddit-ზე საბრედიტიდან (`app/genres.py`). უცნობი საბრედიტი = „სხვა".
- **რანჟირება**: საერთო Feed-ის ქულა არის `D(t) × (0.35E + 0.30F + 0.20R + 0.15T)`, სადაც `D=0.5^(ასაკი_საათებში/12)`, E წყაროს შიგნით პერსენტილია, R სტატიკური სანდოობაა. Trending მოიცავს 72 საათს; Latest — 7 დღეს. კლასტერის ქულას ემატება `0.08 × log2(1 + წყაროების რაოდენობა)`.
- **დედუპლიკაცია**: URL-ის კანონიკალიზაცია → `(source_id, external_id)` უნიკალურობა → SimHash (Hamming ≤ 3) → სურვილისამებრ batch embedding (cosine ≥ 0.86). `dup_of` მხოლოდ იმავე წყაროს დუბლიკატია; სხვადასხვა წყარო `cluster_id`-ით ერთ ბარათად ერთიანდება.
- **რეალური დრო**: SSE. სქროლისას ახალი რიგი ავტომატურად არ ჩაჯდება, გამოჩნდება ბანერი.

## მართვა
| რა | როგორ |
|---|---|
| სტატუსი | http://127.0.0.1:8000/api/v1/platforms (ბოლო წარმატება, შეცდომა, კვოტა) |
| მეტრიკები | http://127.0.0.1:8000/metrics |
| დამატებითი საბრედიტი | `.env`: `REDDIT_SOURCES=technology/new,AskCaucasus/hot` — ემატება ნაგულისხმევ წყაროებს; საქართველოს წყაროები ყოველთვის ჩართულია |
| რეგიონები | `.env`: `YT_REGIONS=US,GB,DE,IN,BR,GE` და `YT_CATEGORY_REGIONS=US,GB,DE,IN,BR,GE` |
| წონები | `.env`: `WEIGHTS=youtube:1.0,reddit:0.9` |
| ბაზის წაშლა/გადათვლა | შეაჩერე პროგრამა, წაშალე `data/` საქაღალდე |
| თუ კოლექტორი ჩავარდა | 3 ზედიზედ შეცდომა → 15 წთ პაუზა, ლოგში `ALERT`; სხვები განაგრძობენ |

**Arctic Shift-ის შეზღუდვები:** ეს დამოუკიდებელი, უფასო არქივის API-ა და uptime-ს არ იძლევა. 429-ისას სერვერი ზღუდავს მოთხოვნებს; კოლექტორი შემდეგ ციკლზე ხელახლა ცდის. Reddit-ის პირადი ანგარიში ან ავტორიზაცია არ გამოიყენება.

## Instagram და X (ახალი, ექსპერიმენტული)

Instagram და X ცალკე, ექსპერიმენტული სოციალური კოლექტორებია; სამენოვანი RSS წყაროები დამოუკიდებელ registry-driven Collector-ებს იყენებს.
ჩართვა: `.env`-ში ჩაწერე ანგარიშები (იხ. `.env.example`). ცარიელი = კოლექტორი არ ჩაირთვება.

- **Instagram**: `INSTAGRAM_ACCOUNTS=...`. ჯერ JSON endpoint, მერე პროფილის HTML ფოლბექი. ხშირად 429-ს აბრუნებს.
- **X**: `X_ACCOUNTS=...`. პროფილის HTML აღარ იპარსება: გამოიყენება Twiiit RSS და Nitter-ის სარეზერვო ფიდები. მოწმდება ყველა ხელმისაწვდომი წყარო, თარიღები სორტირდება და ირჩევა უახლესი. ბოლო `X_MAX_AGE_DAYS` დღე (1–90) რჩება; `X_STALE_AFTER_DAYS` განსაზღვრავს მოძველებულ წყაროს.
- **Civil.ge**: ქართული და ინგლისური არხები ცალკეა (`/ka/feed`, `/feed`) და ორივე RSS წყაროდ მუშავდება. Civil.ge-ის უფლებების რეჟიმია `excerpt` — ტექსტი მაქსიმუმ 600 სიმბოლო.
- **Facebook**: არ არის ჩართული. სერვერული პარსინგი არასაიმედოა; მისი შეყვანა მხოლოდ iframe-ით შეიძლება.
- X RSS-დან ტექსტური პოსტებიც მიიღება; syndication-ის მეორადი მოთხოვნა მხოლოდ RSS-ით უკვე აღმოჩენილ ID-ებზე იღებს ჩართულობის მეტრიკებს.
- ნახვები: Instagram-ზე მხოლოდ ვიდეოსთვის; X-ის საჯარო syndication პასუხი ზოგიერთ პოსტზე views/likes/comments/shares მეტრიკებს აბრუნებს, თუმცა გარანტირებული არ არის.
- მოთხოვნები გადის იმავე `fetch_with_policy`-ით: retry, backoff, Retry-After. ჩავარდნა ჩანს დაფის `/api/v1/platforms`-ზე.

**რისკი:** Instagram-ისა და X-ის საჯარო წყაროები არაოფიციალურია; mirror-ები შეიძლება დროებით გაითიშოს ან IP შეზღუდოს. X-ის RSS აღმოჩენა და syndication მეტრიკები დამოუკიდებლად ფერხდება. Civil.ge ცალკე ქართული და ინგლისური RSS წყაროა და X-ის engagement normalization-ში აღარ შედის. X პოსტები და RSS სტატიები PulseFeed-ის შიდა Reader-ში იხსნება. Instagram-ის პარსინგის ფორმატი კვლავ შეიძლება შეიცვალოს.

## ტესტები
`pip install -r requirements-dev.txt` და `python -m pytest -q tests`.

## რა არ არის (და რატომ)
იხ. `docs/DECISIONS.md`. მთავარი: საჯარო წყაროების ლატენტურობა წყაროზეა დამოკიდებული, მონაცემები SQLite-ში ინახება. ვებგვერდი მხოლოდ შენს კომპიუტერზე (127.0.0.1) ჩანს; ინტერნეტში გასატანად `HOST=0.0.0.0` და HTTPS პროქსი (Caddy/Cloudflare Tunnel) დაგჭირდება.


## სამენოვანი RSS წყაროები

წყაროების registry არის `config/sources.json`; თითოეულ არხს აქვს საკუთარი ენა, სანდოობის წონა, ინტერვალი და უფლებების რეჟიმი. ამჟამად ჩართულია 15 არხი ქართულ, რუსულ და ინგლისურ ენებზე: Civil.ge (KA/EN), Publika, რადიო თავისუფლება, Netgazeti, OC Media, Meduza, BBC Russian, Настоящее Время, DW Russian, BBC News, The Guardian World, Al Jazeera, NPR და The Moscow Times (EN).

The Moscow Times-ის ოფიციალური RSS გვერდი: https://www.themoscowtimes.com/page/rss — ინგლისური Latest Articles feed: https://www.themoscowtimes.com/rss/news.

- თითოეული RSS წყარო დამოუკიდებელი Collector-ია; ETag და If-Modified-Since ამცირებს განმეორებით ჩამოტვირთვას.
- თითო fetch იწერება `fetch_log`-ში; ერთი წყაროს შეცდომა დანარჩენ კოლექტორებს არ აჩერებს.
- Feed-ში ენა არის სტატიის აღმოჩენილი ენა; `sources.lang` არის საწყისი მინიშნება.
- `excerpt` ინახავს/აბრუნებს მაქსიმუმ 600 სიმბოლოს; `summary_only` — 280-ს; `full_ok` — მაქსიმუმ 12,000-ს. შეზღუდვა სერვერზე სრულდება.
- სტატიები იხსნება შიდა Reader-ში; წყაროების canonical ბმულები ცალკე ჩანს.
- Netgazeti Cloudflare-ის გამო `curl_cffi`-ით იტვირთება. HTML-only BM.ge, Reuters და AP P2 ეტაპამდე გადადებულია.

## პერიოდული განახლება და შენახვა

GitHub Actions workflow `.github/workflows/refresh.yml` ყოველ 10 წუთში იძახებს `POST /internal/refresh`-ს. Render Environment-ში და GitHub repository secrets-ში ერთი და იგივე ძლიერი `PULSEFEED_REFRESH_SECRET` უნდა ჩაიწეროს; GitHub-ში ასევე დაამატე `PULSEFEED_URL`.

SQLite ფაილი არის `DB_PATH`-ში (ნაგულისხმევად `data/pulsefeed.db`). Render Free-ზე persistent disk არ არის; მონაცემების მუდმივად შესანარჩუნებლად ფასიანი Render გეგმა და დისკი საჭიროა. ამ ცვლილებებით ფასიანი გეგმა ავტომატურად არ აქტიურდება.

items ინახება 7 დღე (X-ის არსებული 30-დღიანი ფანჯარა შენარჩუნებულია), clusters და fetch_log — 30 დღე. ძველი cluster snapshot რჩება და ახალი წყაროს გამოჩენისას იმავე ამბავთან ხელახლა ერთიანდება.

## სეკრეტები

არ ჩადო `.env`, `api_key.txt` ან რეალური გასაღებები Git-ში. რეპოზიტორიიდან მიმდინარე ფაილები წაშლილია, მაგრამ Git history-ში არსებული მნიშვნელობები კვლავ საჯაროა. შეცვალე YouTube API key და `.env`-ში არსებული ყველა გასაღები; შემდეგ ცალკე გაწმინდე Git history.


## Multilingual embedding batch (optional)

RSS ingest does **not** call an embedding model synchronously. New RSS items enter `embedding_queue`; the separate `POST /internal/embeddings` worker processes batches and merges clusters when cosine similarity is at least `0.86`.

To activate it:
1. Set `EMBEDDING_API_URL` to an OpenAI-compatible embeddings endpoint in Render.
2. Set `EMBEDDING_API_KEY` if the provider requires authentication.
3. Set `EMBEDDING_MODEL` to a multilingual model that supports Georgian, Russian and English. The default name is `intfloat/multilingual-e5-small`; the provider must actually host that model.
4. Add GitHub repository secret `PULSEFEED_EMBEDDINGS_ENABLED=true`.

The batch is scheduled by the existing 10-minute GitHub Actions workflow. Without a provider URL, the queue remains pending and the feature stays disabled; no model is downloaded or loaded into the web process.

## მუდმივი მონაცემთა ბაზა Render Free-ზე (Turso)

Render Free-ის ადგილობრივი ფაილური სისტემა დროებითია. მონაცემების შესანარჩუნებლად შესაძლებელია უფასო Turso Cloud libSQL ბაზის გამოყენება Embedded Replica რეჟიმით.

1. Turso-ში შექმენი Free ანგარიში და ახალი მონაცემთა ბაზა. გამოიყენე ჩვეულებრივი `turso db create pulsefeed` ბრძანება; არ დაამატო `--tursodb`, რადგან პროექტი იყენებს libSQL Embedded Replica დრაივერს.
2. მიიღე URL ბრძანებით `turso db show --url pulsefeed`.
3. შექმენი auth token ბრძანებით `turso db tokens create pulsefeed`.
4. Render-ის Environment-ში დაამატე:
   - `TURSO_DATABASE_URL` — მონაცემთა ბაზის URL
   - `TURSO_AUTH_TOKEN` — წვდომის token
   - `TURSO_SYNC_INTERVAL_S=60`
5. ახალი Deploy-ისას აპი შექმნის ადგილობრივ replica ფაილს, სინქრონიზდება Turso-სთან და schema-ს ცვლილებებსაც remote ბაზაში შეინახავს.

თუ ორივე Turso credential ცარიელია, აპი ჩვეულებრივ ადგილობრივ SQLite-ს იყენებს (ლოკალური განვითარებისა და ტესტებისთვის). თუ მხოლოდ ერთი credential არის მითითებული, აპი შეცდომით შეჩერდება, რათა შემთხვევით დროებით SQLite-ზე არ გადავიდეს.

Free გეგმის მიმდინარე ლიმიტებია 5 GB storage, 500 მილიონი row reads და 10 მილიონი row writes თვეში. ზედმეტი მოხმარების ფასიანი overage-ები არ ჩართო; პერიოდულად შეამოწმე Usage/Billing. უფასო გეგმის ლიმიტების გადაჭარბება ავტომატურად უფასოდ გარანტირებული არ არის.
