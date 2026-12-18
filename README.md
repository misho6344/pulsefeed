# PulseFeed

სამენოვანი კონტენტის აგრეგატორი FastAPI + SQLite-ზე. აპლიკაცია მდებარეობს `pulseApp/` საქაღალდეში.

- ერთიანი Feed: ქართული, რუსული და ინგლისური.
- RSS წყაროები იტვირთება `pulseApp/config/sources.json`-იდან.
- YouTube და Reddit კოლექტორების არსებული ინტეგრაცია შენარჩუნებულია.
- სტატიები იხსნება PulseFeed-ის შიდა Reader-ში; წყაროს უფლებები სერვერზე იზღუდება.
- ტესტები: `cd pulseApp && pip install -r requirements-dev.txt && python -m pytest -q tests`.

## სეკრეტები

რეალური `.env` და `api_key.txt` ფაილები რეპოზიტორიაში აღარ უნდა იყოს. ისინი წაშლილია სამუშაო ცვლილებებში და `.gitignore` იცავს მომავალ commit-ებს. **ეს არ შლის უკვე გამოქვეყნებულ Git ისტორიას** — საჯარო ისტორიაში მოხვედრილი YouTube API გასაღები და `.env`-ში არსებული ყველა გასაღები უნდა შეიცვალოს, ხოლო ძველი Git ისტორია ცალკე გაიწმინდოს.

## Render და პერიოდული განახლება

SQLite-სთვის საჭიროა persistent disk. Render Free-ზე დისკი არ არის და ფაილური სისტემა მუდმივ შენახვას არ უზრუნველყოფს. ფასიან გეგმაზე დისკის დამატება ანგარიშის მფლობელმა უნდა გააკეთოს; Blueprint-ის შეცვლა თავისთავად გეგმის განახლებას არ ახორციელებს.

პერიოდული განახლება GitHub Actions-იდან ყოველ 10 წუთში იძახებს `POST /internal/refresh`-ს. საჭიროა:
- Render Environment-ში `PULSEFEED_REFRESH_SECRET`;
- GitHub repository secrets-ში `PULSEFEED_URL` და იგივე `PULSEFEED_REFRESH_SECRET`.

დეტალები: [`pulseApp/README.md`](pulseApp/README.md).
