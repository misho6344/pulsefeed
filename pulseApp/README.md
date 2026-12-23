# PulseFeed

**სამენოვანი კონტენტის აგრეგატორი — ქართული · Русский · English**

PulseFeed აგროვებს საჯაროდ ხელმისაწვდომ კონტენტს YouTube-იდან, Reddit-იდან, RSS გამომცემლებიდან და სურვილისამებრ Instagram/X ანგარიშებიდან. მასალა მუშავდება ერთიან მონაცემთა მოდელში, ენითა და თემით კლასიფიცირდება, დუბლიკატები იფილტრება/ერთიანდება და ქვეყნდება საერთო Feed-ში.

პროექტი არის Python/FastAPI აპლიკაცია ჩაშენებული ვებ-ინტერფეისით. მომხმარებლის ანგარიში ან ავტორიზაცია Feed-ის სანახავად საჭირო არ არის.

> **მნიშვნელოვანი:** პლატფორმების საჯარო/არქივულ წყაროებს განსხვავებული განახლების სიხშირე და ხელმისაწვდომობა აქვთ. PulseFeed არ არის გარანტირებული რეალურ-დროის ასლი და ყველა პლატფორმაზე ყველა პოსტის მიღებას ვერ უზრუნველყოფს.

## შესაძლებლობები

- **ერთიანი Feed:** YouTube, Reddit და RSS/X სიახლეები ერთ სივრცეში; Instagram ემატება მხოლოდ ანგარიშების კონფიგურაციისას.
- **სამი დაფა:** Hot / Trending — ბოლო 72 საათის მასალა; Day / Top of the Day — ბოლო 24 საათის მასალა; Latest — ბოლო 7 დღის ჩანაწერები.
- **ფილტრები:** პლატფორმა, ენა, ტიპი და თემა/ჟანრი. ენა კონკრეტული მასალის თვისებაა და არა მხოლოდ წყაროს.
- **ქართული კონტენტის პრიორიტეტი:** ქართულენოვანი მასალა მრავალენოვან Feed-ში დამატებით პრიორიტეტს იღებს.
- **კლასტერები:** ერთი ამბის სხვადასხვა წყაროს ვერსიები ერთ ბარათში ერთიანდება; შესაძლებელია შესაბამისი წყაროს/პლატფორმის ვერსიის არჩევა.
- **შიდა Reader:** პოსტებისა და RSS/X მასალის დეტალური გვერდი, წყაროების ბმულები და ხელმისაწვდომი მეტრიკების ისტორია.
- **მედია:** thumbnail-ები, YouTube embed-ები და მხარდაჭერილი ვიდეო/პოსტების მედია-ბმულები.
- **Live განახლება:** Server-Sent Events (SSE) ახალი რეიტინგის/მასალის შეტყობინებისთვის.
- **წყაროს კონტროლი:** fetch-ის სტატუსი, ბოლო წარმატებული მოთხოვნა, შეცდომები, კვოტა და კოლექტორის მდგომარეობა.
- **დედუპლიკაცია და მონაცემთა მოვლა:** canonical URL, წყაროს ID, SimHash, optional multilingual embeddings და პერიოდული garbage collection.

## ტექნოლოგიური სტეკი

| ნაწილი | ტექნოლოგია |
|---|---|
| Backend / API | Python 3.11+, FastAPI, Uvicorn |
| HTTP კლიენტი | httpx, curl_cffi |
| RSS / XML | feedparser და XML parser |
| მონაცემთა ბაზა | SQLite, WAL რეჟიმი |
| სურვილისამებრ backup | Cloudflare R2, boto3 |
| Embeddings | OpenAI-compatible embeddings API (optional) |
| Frontend | პროექტში არსებული static web assets |
| ტესტები | pytest |
| დაგეგმილი refresh | GitHub Actions |
| ჰოსტინგის Blueprint | Render |

## პროექტის სტრუქტურა

- **app/** — FastAPI აპლიკაცია, კონფიგურაცია, სერვისები, მონაცემთა ბაზა, ingest, dedupe, ranking და კოლექტორები.
- **app/collectors/** — პლატფორმების კოლექტორები: YouTube, Reddit, RSS, X, Instagram და საერთო collector base.
- **config/sources.json** — RSS წყაროების registry: slug, სახელი, feed URL, საწყისი ენა, სანდოობა, ინტერვალი და უფლებების რეჟიმი.
- **web/** — სტატიკური frontend.
- **tests/** — backend/API და ლოგიკის ტესტები.
- **data/** — ლოკალური SQLite ბაზის ნაგულისხმევი მდებარეობა.
- **.github/workflows/refresh.yml** — პერიოდული RSS refresh და სურვილისამებრ embedding batch.
- **start.bat** — Windows-ზე ლოკალური გაშვების სკრიპტი.
- **render.yaml** — Render Blueprint.

## ლოკალური გაშვება — Windows

საჭიროა Python 3.11 ან უფრო ახალი.

1. ჩამოტვირთე ან დააკლონე repository და გახსენი pulseApp საქაღალდე.
2. შექმენი .env ფაილი .env.example-ის ასლით.
3. YouTube-ის ჩასართავად შეავსე YT_API_KEY.
4. გაუშვი start.bat.
5. გახსენი http://127.0.0.1:8000.

პირველ გაშვებაზე start.bat ქმნის .venv-ს, აყენებს requirements.txt-ში ჩამოთვლილ პაკეტებს და საჭიროების შემთხვევაში ქმნის .env ფაილს.

**Demo რეჟიმი:** .env-ში PULSEFEED_DEMO=1 ჩართავს სატესტო მონაცემებს. ეს რეჟიმი ინტერფეისის სანახავადაა და რეალური წყაროების მუშაობას არ ამოწმებს.

### ხელით გაშვება

PowerShell-ში, pulseApp საქაღალდიდან:

- python -m venv .venv
- .venv\Scripts\Activate.ps1
- pip install -r requirements.txt
- python -m app

ტესტებისთვის: pip install -r requirements-dev.txt და შემდეგ python -m pytest -q tests.

## მონაცემთა წყაროები

### YouTube

YouTube კოლექტორი იყენებს YouTube Data API-ს.

- რეგიონული აღმოჩენა იყენებს YT_REGIONS-ს; ნაგულისხმევი კოდებია US, GB, DE, IN, BR და GE.
- ცალკე კატეგორიული აღმოჩენა იყენებს YT_CATEGORIES-სა და YT_CATEGORY_REGIONS-ს.
- საქართველოსთვის არსებობს ცალკე საძიებო ციკლიც; ნაგულისხმევად ეძებს ბოლო 24 საათში გამოქვეყნებულ ვიდეოებს.
- აღმოჩენილი ვიდეოების საჯარო სტატისტიკა პერიოდულად ახლდება; ხელმისაწვდომი ველები მოიცავს views, likes და comments.
- YouTube-ის API კვოტა შეზღუდულია. კოდი ნაგულისხმევად ითვალისწინებს დღიურ ბიუჯეტს 9,000 ერთეულს, თუმცა რეალური მნიშვნელობა შეიძლება გარემოს ცვლადით შეიცვალოს. Render Blueprint-ში მითითებული საწყისი მნიშვნელობა ცალკეა განსაზღვრული.

რეგიონული ჩარტი ქართულენოვან შედეგებს არ იძლევა გარანტირებულად; ქართული ძიება და ენის კლასიფიკაცია ამ შეზღუდვის შესამცირებლად გამოიყენება.

### Reddit

Reddit-ის ნაგულისხმევ წყაროებში შედის საერთაშორისო თემები და საქართველოს თემატური subreddit-ები: Sakartvelo, Sakartvelo_GE, Tbilisi, Batumi და დამატებითი ქართული საზოგადოებები.

კოლექტორი იყენებს რამდენიმე საჯარო წყაროს/fallback-ს:

1. Arctic Shift — არქივის საძიებო API, როცა ხელმისაწვდომია.
2. PullPush — fallback არქივის API.
3. Reddit-ის საჯარო subreddit RSS — fallback, რომელიც პოსტების ნაწილს აბრუნებს, მაგრამ ჩვეულებრივ არ შეიცავს score/comment მეტრიკებს.
4. სურვილისამებრ Apify — თუ APIFY_TOKEN კონფიგურირებულია, შესაძლებელია subreddit-ების დღიური top-post შეგროვება.

Arctic Shift-ის მოთხოვნები შეიძლება შეფერხდეს, დაბრუნდეს 422/429/5xx ან დროებით მიუწვდომელი იყოს. ასეთ დროს კოლექტორი იყენებს fallback-ებს და შემდეგ ციკლში ხელახლა ცდის. არქივის წყარო live feed არ არის; ახალი პოსტის გამოჩენა შეიძლება დაგვიანდეს.

**დაფების განსხვავება:** Reddit-ის პოსტი შეიძლება Latest-ში ჩანდეს, მაგრამ Hot-ში არა — Hot მხოლოდ ბოლო 72 საათის მასალას მოიცავს, Day კი ბოლო 24 საათს. ეს თავისთავად კოლექტორის ჩავარდნას არ ნიშნავს.

### RSS გამომცემლები

RSS წყაროების registry ინახება config/sources.json-ში. მიმდინარე registry შეიცავს **29 ჩართულ არხს** ქართულ, რუსულ და ინგლისურ ენებზე.

ძირითადი გამომცემლები/არხები:

- საქართველო: Civil.ge (ქართული და ინგლისური), Publika, რადიო თავისუფლება, Netgazeti, ბათუმელები, ამერიკის ხმა და მისი თემატური არხები, OC Media.
- რუსულენოვანი: Meduza, BBC Russian, Настоящее Время და DW Russian.
- ინგლისურენოვანი: BBC News, The Guardian — World, Al Jazeera, NPR და The Moscow Times.

ზოგიერთ გამომცემელს რამდენიმე თემატური არხი აქვს. ზუსტი URL-ები, ენა, ინტერვალი და უფლებების რეჟიმი ყოველთვის registry-ის მიმდინარე ფაილში გადაამოწმე.

- თითოეული RSS არხი დამოუკიდებლად მუშავდება.
- ETag და If-Modified-Since ამცირებს ზედმეტ ჩამოტვირთვას.
- Feed-ის XML-ის რიგი სანდო არ არის: ჩანაწერები გამოქვეყნების თარიღით მოწმდება/სორტირდება.
- ერთი არხის შეცდომა სხვა კოლექტორებს არ აჩერებს.
- Netgazeti-ისთვის გამოიყენება curl_cffi, რადგან ჩვეულებრივი მოთხოვნა შეიძლება Cloudflare-მა დაბლოკოს.
- Civil.ge-ის ქართული და ინგლისური არხები ცალკე RSS წყაროებია.

### X

X კოლექტორი ნაგულისხმევად გამორთულია. ჩასართავად X_ACCOUNTS-ში მიუთითე ანგარიშები.

- პოსტების აღმოჩენა ხდება Twiiit RSS-ისა და Nitter mirror-ების საშუალებით; პროფილის HTML scraping აღარ არის ძირითადი გზა.
- ხელმისაწვდომი mirror-ები მოწმდება, შედეგები თარიღით სორტირდება და ასაკის ზღვარი გამოიყენება.
- X_MAX_AGE_DAYS განსაზღვრავს შენარჩუნებულ პოსტთა ასაკის მაქსიმუმს (1–90 დღე; ნაგულისხმევი 30).
- X_STALE_AFTER_DAYS განსაზღვრავს, როდის ჩაითვალოს წყარო მოძველებულად.
- RSS-ით აღმოჩენილ პოსტებზე ცალკე შეიძლება მოიძებნოს საჯარო engagement მეტრიკები; ყველა პოსტზე views/likes/comments/shares ხელმისაწვდომი არ არის.
- X-ის საჯარო წყაროები და mirror-ები არაოფიციალურია და შეიძლება დროებით გაითიშოს ან შეზღუდოს მოთხოვნები.

### Instagram

Instagram კოლექტორი ნაგულისხმევად გამორთულია. ჩასართავად მიუთითე INSTAGRAM_ACCOUNTS.

- ჯერ მოწმდება საჯარო JSON endpoint, შემდეგ გამოიყენება პროფილის HTML fallback.
- წყაროები არაოფიციალურია; 429, HTML სტრუქტურის ცვლილება ან დროებითი შეზღუდვა მოსალოდნელი რისკებია.
- ვიდეოსთვის ნახვების მეტრიკა შეიძლება ხელმისაწვდომი იყოს; ყველა პოსტზე ერთნაირი სტატისტიკა გარანტირებული არ არის.

### Facebook

Facebook კოლექტორი არ არის ჩართული. სერვერული scraping ამ პროექტში მხარდაჭერილი და საიმედო წყარო არ არის.

## Feed-ის დაფები, ფილტრები და რანჟირება

API სამ დაფას აქვეყნებს:

| დაფა | დროითი წესი | დალაგება |
|---|---|---|
| Hot | ბოლო 72 საათში გამოქვეყნებული მასალა | რეიტინგის ქულით |
| Day | ბოლო 24 საათში გამოქვეყნებული მასალა | რეიტინგის ქულით |
| Latest | მიმდინარე კანდიდატების ქრონოლოგიური სია | გამოქვეყნების დროით |

საერთო მრავალენოვანი Feed-ში თითოეული ჩანაწერი ფასდება და შემდეგ ამბის კლასტერებად/ბარათებად ფორმირდება. ძირითადი ქულაა:

**Score = D(t) × (0.35E + 0.30F + 0.20R + 0.15T)**

- **D(t)** — დროითი decay: 0.5^(ასაკი საათებში / 12). ნახევარდაშლის პერიოდი 12 საათია.
- **E** — engagement-ის პერსენტილი იმავე წყაროს ჩანაწერებთან შედარებით; ეს არ არის ყველა პლატფორმის ნედლი მოწონებების პირდაპირი შედარება.
- **F** — freshness: ბოლო 7-დღიან ფანჯარაში ჩანაწერის სიახლის კომპონენტი.
- **R** — წყაროს სანდოობა (RSS registry-ის reliability ან პლატფორმისთვის განსაზღვრული fallback მნიშვნელობა).
- **T** — თემის პრიორიტეტი.

ქართულენოვან ჩანაწერს ემატება **+0.35** ფიქსირებული პრიორიტეტი, რათა ინგლისურენოვანი წყაროების მოცულობამ ქართული კონტენტი არ ჩაახშოს. ერთ ამბავში რამდენიმე დამოუკიდებელი წყაროს გაერთიანებისას ემატება **0.08 × log2(1 + წყაროების რაოდენობა)**.

პლატფორმების ბალანსისთვის დაფაზე გამოიყენება platform floor: ერთი მაღალი მოცულობის წყარო არ უნდა ავსებდეს მთელ დაფას. საერთო Feed-ის multilingual ranker ამ ბალანსს Hot, Day და Latest დაფებზეც იყენებს. Legacy ranking path-ში ავტორის ლიმიტიც ზღუდავს ერთი ავტორის ზედმეტ გამეორებას.

**მნიშვნელოვანი ტექნიკური განსხვავება:** YouTube-ის ვიდეოები შესაბამის YouTube სექციაში ნახვების რაოდენობითაც შეიძლება დალაგდეს; საერთო Feed-ის ქულა და YouTube-ის შიდა პოპულარობის დალაგება ერთი და იგივე მექანიზმი არ არის.

Hot, Day და Latest დროით სხვადასხვა ფანჯარას იყენებს. Feed API-ის ნაგულისხმევი board არის **hot**: თუ Reddit-ის უახლესი პოსტი 72 საათზე ძველია, Reddit-ის Hot ფილტრი შეიძლება ცარიელი იყოს მაშინაც კი, როცა Reddit-ის ჩანაწერები Latest-ში ჯერ კიდევ ჩანს. Latest იყენებს ბოლო 7 დღის კანდიდატებს.

### ენები და თემები

- ენა განისაზღვრება მასალის სათაურისა და ტექსტის მიხედვით; წყაროს ენა მხოლოდ საწყისი მინიშნებაა.
- ქართული ტექსტის არსებობა სათაურში ან ტექსტში ქართულად კლასიფიკაციას ანიჭებს უპირატესობას.
- თემები: news, sports, music, gaming, entertainment, comedy, tech, science, business, education, lifestyle, animals, other.
- YouTube-ის ჟანრი მოდის ვიდეოს კატეგორიიდან; Reddit-ის — subreddit-ის რუკიდან; RSS-ის — მრავალენოვანი საკვანძო სიტყვების კლასიფიკატორიდან.
- უცნობი subreddit შეიძლება მოხვდეს other კატეგორიაში.

### დუბლიკატები და ამბების კლასტერები

დამუშავების ჯაჭვი მოიცავს:

1. URL-ის canonicalization-ს (tracking პარამეტრების მოცილება და URL-ის ნორმალიზება).
2. ერთი წყაროს იდენტიფიკატორის უნიკალურობას.
3. SimHash შედარებას; Hamming distance ≤ 3 გამოიყენება დუბლიკატის ამოსაცნობად.
4. სურვილისამებრ multilingual embeddings batch-ს; cosine similarity ≥ 0.86 შეიძლება გამოიყენებოდეს სხვადასხვა ენაზე ერთი ამბის შესაერთებლად.

ერთი წყაროს დუბლიკატი ინიშნება dup_of-ით; სხვადასხვა წყაროს ამბები cluster_id-ით ერთიანდება. Embedding მოდელი ავტომატურად არ იტვირთება და RSS ingest-ის დროს სინქრონულად არ გამოიძახება.

### უფლებები და Reader

RSS registry-ში თითოეულ წყაროს აქვს rights ველი:

- full_ok — სრული ტექსტის შენახვა/ჩვენება დაშვებულია წყაროს კონფიგურაციის მიხედვით; API-ის ლიმიტი 12,000 სიმბოლოა.
- excerpt — მაქსიმუმ 600 სიმბოლო.
- summary_only — მაქსიმუმ 280 სიმბოლო.

Reader ამ ლიმიტებს სერვერზე ამოწმებს. წყაროს ორიგინალი ბმული ცალკე ინახება და ჩანს. RSS-ის ნაგულისხმევი უფლებების რეჟიმია excerpt. უფლებების რეჟიმი არ ნიშნავს, რომ გამომცემლის საავტორო უფლებები უქმდება — გამოიყენე მხოლოდ შესაბამისი ნებართვით/პირობებით.

## API

API-ის ძირითადი მისამართი ლოკალურად არის http://127.0.0.1:8000.

| მეთოდი | Endpoint | დანიშნულება |
|---|---|---|
| GET | /healthz | liveness/readiness მდგომარეობა |
| GET | /api/v1/probe | საწყისი ქსელური probe-ის შედეგი |
| GET | /api/v1/feed | Feed, დაფები და ფილტრები |
| GET | /api/v1/item/{id} | Reader-ის დეტალური ჩანაწერი |
| GET | /api/v1/platforms | კოლექტორების სტატუსი და მეტრიკები |
| GET | /api/v1/stream | SSE განახლებები |
| GET | /metrics | Prometheus-ის ტექსტური მეტრიკები |
| POST | /internal/refresh | დაგეგმილი RSS refresh |
| POST | /internal/embeddings | სურვილისამებრ embedding batch |

Feed-ის პარამეტრები:

- board: hot, day ან latest; ნაგულისხმევია hot.
- platforms: youtube, reddit, instagram, x. Alias-ები: yt, rd, ig, tw. RSS/Civil.ge მასალა საერთო Feed-ში x/news წყაროს ჯგუფში აისახება.
- language ან lang: ენის კოდი, მაგალითად ka, ru, en.
- topic ან genre: ზემოთ ჩამოთვლილი თემებიდან ერთი.
- type: video, photo, post ან text.
- limit: გვერდის ზომა; ნაგულისხმევი მნიშვნელობა კონფიგურაციაშია.
- cursor: შემდეგი გვერდის offset.

მაგალითები:

- /api/v1/feed?board=latest&platforms=reddit&limit=5
- /api/v1/feed?board=hot&language=ka&limit=20
- /api/v1/feed?board=day&topic=news
- /api/v1/feed?platforms=youtube&type=video

თუ platforms პარამეტრი გამოტოვებულია, ყველა ხელმისაწვდომი პლატფორმა მონაწილეობს. თუ მიუთითებ ცარიელ ან უცნობი მნიშვნელობებისგან შემდგარ არჩევანს, შედეგი ცარიელი იქნება — ეს საჭიროა იმისთვის, რომ ფილტრების გაუქმებული არჩევანი შემთხვევით ყველა პლატფორმად არ გადაიქცეს.

**შენიშვნა:** /api/v1/platforms აჩვენებს კოლექტორის სტატუსს, ბოლო წარმატებას/შეცდომას, 24-საათიან მიღებულ რაოდენობას, Hot-ის Top 20-ში მონაწილეობას და დამატებით collector-specific მონაცემებს. ცარიელი Hot დაფა ყოველთვის არ ნიშნავს, რომ collector არ მუშაობს — გადაამოწმე Latest და კოლექტორის სტატუსიც.

## პერიოდული განახლება

GitHub Actions workflow .github/workflows/refresh.yml ყოველ 10 წუთში იძახებს POST /internal/refresh-ს.

- Render Environment-ში და GitHub repository secrets-ში უნდა იყოს ერთი და იგივე PULSEFEED_REFRESH_SECRET (მინიმუმ 32 სიმბოლო).
- GitHub repository secret PULSEFEED_URL უნდა მიუთითებდეს აპის საბაზო URL-ზე, მაგალითად https://pulsefeed-es7v.onrender.com.
- refresh endpoint მხოლოდ RSS collector-ების ციკლს ასრულებს და შემდეგ Feed-ს ხელახლა არანჟირებს.
- YouTube და Reddit საკუთარ collector ციკლებში მუშაობენ; Instagram/X — მხოლოდ მაშინ, როცა შესაბამისი ანგარიშებია კონფიგურირებული.
- Workflow-ში embedding batch გამორთულია, თუ PULSEFEED_EMBEDDINGS_ENABLED=true secret არ არის მითითებული.

Refresh endpoint-ის პასუხი accepted ნიშნავს, რომ ფონური დავალება მიღებულია და არა იმას, რომ ყველა წყარომ წარმატებით განახლდა. შედეგი გადაამოწმე /api/v1/platforms-სა და Render logs-ში.

## მონაცემთა ბაზა, შენახვა და retention

ნაგულისხმევი ბაზაა SQLite: data/pulsefeed.db. გამოიყენება WAL რეჟიმი და მონაცემთა ბაზის წვდომა სერიალიზებულია.

Render Free-ის ფაილური სისტემა მუდმივი შენახვის გარანტიას არ იძლევა. ამიტომ აპში დამატებულია **Cloudflare R2-ზე SQLite snapshot backup-ის სურვილისამებრ მხარდაჭერა**:

- R2_ACCOUNT_ID
- R2_ACCESS_KEY_ID
- R2_SECRET_ACCESS_KEY
- R2_BUCKET
- სურვილისამებრ R2_OBJECT_KEY (ნაგულისხმევი backups/pulsefeed.sqlite3)
- სურვილისამებრ R2_BACKUP_INTERVAL_S (ნაგულისხმევი 300 წამი; კოდი ზღუდავს 60–3600 წამამდე)

თუ ყველა აუცილებელი R2 ცვლადი შევსებულია, აპი გაშვებისას აღადგენს snapshot-ს მხოლოდ მაშინ, როცა ლოკალური ბაზა არ არსებობს/ცარიელია; შემდეგ პერიოდულად ტვირთავს თანმიმდევრულ SQLite backup-ს. Backup-ის აღდგენისას მოწმდება SQLite quick_check. თუ R2 კონფიგურაცია ნაწილობრივაა შევსებული, აპი შეცდომით ჩერდება — ეს იცავს შემთხვევითი ცარიელი ბაზით მუშაობისგან.

R2 backup არის snapshot/აღდგენის მექანიზმი და არა ცოცხალი მონაცემთა ბაზა. ბოლო snapshot-ის შემდეგ მიღებული ცვლილებები შეიძლება დაიკარგოს მოულოდნელი გათიშვისას; პერიოდული backup-ის ინტერვალი განსაზღვრავს შესაძლო დანაკარგის ფანჯარას. R2 bucket-ის შექმნა და credential-ების მართვა Cloudflare-ის ანგარიშში ცალკე ხდება.

თუ R2 არ არის კონფიგურირებული, SQLite რჩება ლოკალურ ფაილურ სისტემაში. Render Free-ზე deploy/restart-ის შემდეგ ამ მონაცემების შენარჩუნება გარანტირებული არ არის.

### მონაცემთა ავტომატური გასუფთავება

Garbage collector საათში ერთხელ ასრულებს maintenance-ს. მიმდინარე კოდში:

- RSS და source-linked მასალა იწმინდება გამოქვეყნების თარიღით 7-დღიანი ფანჯრის მიღმა.
- X-ის source-less ჩანაწერებისთვის ასაკი ითვლება first_seen_at-ით და X_MAX_AGE_DAYS-ით.
- სხვა source-less სოციალური ჩანაწერები იწმინდება first_seen_at-ის 7-დღიანი ზღვრის შემდეგ.
- snapshots-ის ისტორია ნაგულისხმევად 7 დღე ინახება.
- fetch_log და მოძველებული clusters დაახლოებით 30 დღის შემდეგ იწმინდება.
- orphan snapshots/scores/embedding რიგები და ძველი quota ledger ჩანაწერებიც იშლება.

ეს retention წესები კოდშია განსაზღვრული; ცალკე DB backup-ის შენარჩუნების ვადა Cloudflare R2 bucket-ის პოლიტიკაზეა დამოკიდებული.

## კონფიგურაცია და გარემოს ცვლადები

ძირითადი ცვლადები .env.example-შია ჩამოთვლილი.

| ცვლადი | დანიშნულება |
|---|---|
| YT_API_KEY | YouTube Data API გასაღები |
| YT_DAILY_BUDGET | დღიური კვოტის შიდა ბიუჯეტი |
| YT_REGIONS | YouTube-ის რეგიონები |
| YT_CATEGORIES | YouTube კატეგორიები |
| YT_CATEGORY_REGIONS | კატეგორიული აღმოჩენის რეგიონები |
| YT_DISCOVER_S | რეგიონული აღმოჩენის ინტერვალი |
| YT_CATEGORY_S | კატეგორიული აღმოჩენის ინტერვალი |
| YT_GEORGIA_SEARCH_S | ქართული ძიების ინტერვალი |
| YT_GEORGIA_WINDOW_H | ქართული ძიების დროითი ფანჯარა |
| REDDIT_SOURCES | დამატებითი subreddit-ები; ნაგულისხმევ წყაროებს ემატება |
| REDDIT_POLL_S | Reddit poll ინტერვალი |
| REDDIT_USER_AGENT | Reddit/არქივის მოთხოვნების User-Agent |
| APIFY_TOKEN | სურვილისამებრ Apify fallback |
| X_ACCOUNTS | X ანგარიშები; ცარიელი = გამორთული |
| X_POLL_S | X poll ინტერვალი |
| X_MAX_AGE_DAYS | X მასალის ასაკის ზღვარი |
| X_STALE_AFTER_DAYS | X წყაროს stale ზღვარი |
| INSTAGRAM_ACCOUNTS | Instagram ანგარიშები; ცარიელი = გამორთული |
| INSTAGRAM_POLL_S | Instagram poll ინტერვალი |
| CIVILGE_POLL_S | Civil.ge poll ინტერვალი |
| SOCIAL_BLOCKED_WORDS | სოციალური წყაროებიდან გამოსარიცხი სიტყვები |
| WEIGHTS | პლატფორმების წონები, მაგალითად youtube:1.0,reddit:1.0 |
| RANK_INTERVAL_S | ranking ციკლის ინტერვალი |
| DB_PATH | SQLite ფაილის მდებარეობა |
| DB_WARN_MB | ბაზის ზომის warning ზღვარი |
| PULSEFEED_DEMO | demo რეჟიმი |
| PULSEFEED_REFRESH_SECRET | დაცული internal endpoint-ების საიდუმლო |
| EMBEDDING_API_URL | OpenAI-compatible embeddings endpoint |
| EMBEDDING_API_KEY | embeddings provider-ის გასაღები |
| EMBEDDING_MODEL | embeddings მოდელის სახელი |
| R2_* | Cloudflare R2 backup-ის კონფიგურაცია |
| HOST / PORT / TRUST_PROXY | სერვერის bind და proxy პარამეტრები |

ყველა ცვლადის ზუსტი default და შეზღუდვა გადაამოწმე app/config.py-სა და .env.example-ში — ეს ფაილებია კონფიგურაციის წყარო.

## უსაფრთხოება და ოპერირება

- არასოდეს ატვირთო .env, api_key.txt, API გასაღებები ან refresh secret Git-ში.
- თუ გასაღები ოდესმე მოხვდა Git history-ში ან საჯარო commit-ში, შეცვალე ის provider-ის მხარეს; მხოლოდ ფაილის წაშლა ძველ commit-ს არ აუქმებს.
- /internal/refresh და /internal/embeddings ამოწმებს X-PulseFeed-Secret header-ს და მინიმუმ 32-სიმბოლოიან secret-ს.
- API-ზე მოქმედებს IP-ზე დაფუძნებული rate limit; SSE კავშირებსაც აქვს თითო IP ლიმიტი.
- გამოიყენება Content-Security-Policy, X-Content-Type-Options და Referrer-Policy headers.
- Reader-ის ტექსტის უფლებების ლიმიტი სერვერზე სრულდება.
- /healthz არის მსუბუქი liveness/readiness შემოწმება და არ ასრულებს მძიმე DB query-ს.
- Render-ზე აპი ჯერ HTTP პორტს ხსნის, შემდეგ ფონურად იტვირთება DB, კოლექტორები და ranking — ამიტომ საწყის ეტაპზე API შეიძლება დროებით აბრუნებდეს 503 initializing-ს.

## Render-ზე განთავსება

Repository-ის render.yaml აღწერს Render Web Service-ს:

- Root directory: pulseApp
- Build: pip install -r requirements.txt
- Start: python -m app
- Health check: /healthz
- Python: Blueprint-ში მითითებული ვერსია
- YT_API_KEY და PULSEFEED_REFRESH_SECRET უნდა შეივსოს Render Environment-ში.

Blueprint-ში autoDeploy ჩართულია, მაგრამ უკვე არსებულ Render სერვისზე რეალური auto-deploy ქცევა მის Dashboard-ის პარამეტრებზეა დამოკიდებული. თუ auto-deploy გამორთულია, merge-ის შემდეგ deploy ხელით უნდა გაუშვა.

**Free instance-ის შეზღუდვები:** სერვისი შეიძლება idle პერიოდის შემდეგ შეჩერდეს/გაიღვიძოს დაგვიანებით; ephemeral filesystem არ არის მუდმივი მონაცემთა საცავი. R2 backup-ის კონფიგურაცია ცალკე საჭიროა, თუ SQLite მონაცემების აღდგენა გინდა.

## პრობლემების დიაგნოსტიკა

| სიმპტომი | შემოწმება |
|---|---|
| Feed ცარიელია | ჯერ /healthz, შემდეგ /api/v1/platforms; სცადე board=latest და კონკრეტული platforms ფილტრი |
| Reddit Latest-ში ჩანს, Hot-ში არა | შეამოწმე გამოქვეყნების დრო: Hot 72 საათს მოიცავს, Day 24 საათს |
| Reddit არ ახლდება | /api/v1/platforms-ში last_error/last_ok; Render logs-ში Arctic Shift, PullPush და RSS fallback-ის შედეგები |
| YouTube არ ივსება | YT_API_KEY, დღიური კვოტა, YT_DAILY_BUDGET და YouTube collector-ის სტატუსი |
| RSS სიახლეები არ ახლდება | GitHub Actions workflow-ის ბოლო გაშვება, PULSEFEED_URL, PULSEFEED_REFRESH_SECRET და /api/v1/platforms |
| X/Instagram ცარიელია | შესაბამისი ACCOUNTS ცვლადი, mirror/HTTP შეცდომები და stale სტატუსი |
| API აბრუნებს 503 initializing | დაელოდე ინიციალიზაციას და შეამოწმე Render logs; მუდმივი შეცდომისას მოძებნე initialization failed |
| მონაცემები გაქრა restart/deploy-ის შემდეგ | გადაამოწმე DB_PATH და R2_* კონფიგურაცია; Render Free-ის ლოკალური დისკი ephemeral-ია |
| Embeddings არ მუშაობს | EMBEDDING_API_URL, provider key/model და PULSEFEED_EMBEDDINGS_ENABLED |

სწრაფი შემოწმების მაგალითები:

- GET https://pulsefeed-es7v.onrender.com/healthz
- GET https://pulsefeed-es7v.onrender.com/api/v1/platforms
- GET https://pulsefeed-es7v.onrender.com/api/v1/feed?board=latest&platforms=reddit&limit=5
- GET https://pulsefeed-es7v.onrender.com/api/v1/feed?board=hot&language=ka&limit=20

## ტესტები

ლოკალურად:

1. pip install -r requirements-dev.txt
2. python -m pytest -q tests

ტესტების ნაკრები მოიცავს API/feed ფილტრებს, ცარიელი პლატფორმის არჩევანს, RSS/X ერთიან ფილტრს, pagination-ს, Reader-ის rights enforcement-ს, health/metrics/platform status-ს, refresh authentication-ს და retention/garbage collection-ს.

## ცნობილი შეზღუდვები

- საჯარო endpoint-ები და RSS mirror-ები შეიძლება შეიცვალოს, დაითიშოს ან rate-limit გამოიყენოს.
- YouTube Data API-ს კვოტა შეზღუდულია.
- Reddit-ის არქივები შეიძლება დაგვიანებით განახლდეს; RSS fallback-ს engagement მეტრიკები ხშირად არ აქვს.
- X და Instagram არაოფიციალურ საჯარო წყაროებზეა დამოკიდებული.
- ენისა და ჟანრის ავტომატური კლასიფიკაცია ევრისტიკულია და შეცდომა შესაძლებელია.
- Embeddings ფუნქცია optional-ია და გარე provider-ს საჭიროებს.
- Feed-ის ქულა არის არსებული სიგნალების შედარებითი რეიტინგი და არა ინფორმაციის სანდოობის ფაქტობრივი გარანტია.

## ლიცენზია

ლიცენზიის პირობები გადაამოწმე repository-ის root-ში არსებულ LICENSE ფაილში.
