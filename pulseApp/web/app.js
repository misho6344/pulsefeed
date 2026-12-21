"use strict";
/* PulseFeed ფრონტი. DOM მხოლოდ createElement/textContent-ით იგება — სერვერიდან მოსული ტექსტი არასდროს ხდება HTML. */
(function () {
  var I18N = {
    ka: {
      sidebarEyebrow: "შენი არჩევანი", sidebarTitle: "მოარგე ფიდი", sidebarHint: "აირჩიე წყაროები და თემები, რომლებიც გაინტერესებს.",
      platformsTitle: "პლატფორმები", multiSelect: "რამდენიმე არჩევა შეიძლება", filtersTitle: "დამატებითი ფილტრები",
      filterType: "კონტენტის ტიპი", filterGenre: "თემა", filterLang: "ენა", sidebarFootnote: "ფილტრები მყისიერად აახლებს შენს ნაკადს.",
      feedEyebrow: "შერჩეული კონტენტი", feedTitle: "შენი კონტენტის ნაკადი", feedSubtitle: "საინტერესო ამბები სხვადასხვა პლატფორმიდან — ერთ სივრცეში.",
      allGenres: "ყველა ჟანრი", noLang: "ენის გარეშე", g_news: "ახალი ამბები", g_sports: "სპორტი", g_music: "მუსიკა", g_gaming: "გეიმინგი", g_entertainment: "გასართობი", g_comedy: "იუმორი", g_tech: "ტექნოლოგიები", g_science: "მეცნიერება", g_business: "ბიზნესი", g_education: "განათლება", g_lifestyle: "ცხოვრების სტილი", g_animals: "ცხოველები", g_other: "სხვა",
      skip: "გადასვლა კონტენტზე", theme: "თემა", hot: "ტრენდული", day: "დღის ტოპი", pause: "პაუზა", resume: "გაგრძელება",
      allTypes: "ყველა ტიპი", video: "ვიდეო", photo: "ფოტო", post: "პოსტი", text: "ტექსტი", allLangs: "ყველა ენა",
      footer: "კონტენტი ეკუთვნის შესაბამის ავტორებს. ტრეკინგი, cookie და ანალიტიკა არ გამოიყენება.",
      selectPlatform: "კონტენტის სანახავად მონიშნე მინიმუმ ერთი პლატფორმა.", noMatch: "ამ ფილტრებით არაფერი მოიძებნა", noMatchHint: "სცადე სხვა ჟანრი/ენა ან გასუფთავე ფილტრები.", reset: "ფილტრების გასუფთავება", updating: "განახლება…", loading: "იტვირთება…", shown: "ფიდში", updated: "ბოლო განახლება", next: "შემდეგი", inDb: "ბოლო 24 სთ-ში", items: "ელემენტი", quota: "კვოტა", rankedAt: "რეიტინგი", live: "პირდაპირ", paused: "შეჩერებულია", reconnecting: "ვუკავშირდები…",
      views: "ნახვა", likes: "მოწონება", comments: "კომენტარი", perHour: "/სთ", also: "ასევე", readStory: "სტატიის წაკითხვა", sources: "წყაროები",
      newer: "ახალი განახლებები — ჩვენება", warming: "ვაგროვებთ პირველ მონაცემებს — რეიტინგი რამდენიმე წუთში დაიხვეწება.",
      emptyTitle: "ჯერ ცარიელია", emptyBody: "პირველი კადრები ~5 წუთში გამოჩნდება. თუ ცარიელი დარჩა, გადაამოწმე .env (YT_API_KEY) და ტერმინალის ლოგი.",
      play: "ვიდეოს ჩართვა", viewPost: "პოსტის ნახვა", close: "დახურვა", loadingPost: "კონტენტი იტვირთება…", noArchivedText: "ტექსტი არქივში არ არის შენახული.", openReddit: "Reddit-ზე გახსნა", openYoutube: "YouTube-ზე ნახვა", justNow: "ახლა", m: "წთ", h: "სთ", d: "დღე", ago: "წინ", error: "კავშირის შეცდომა", videoUnavailable: "ვიდეო ვერ ჩაიტვირთა",
    },
    en: {
      sidebarEyebrow: "YOUR PREFERENCES", sidebarTitle: "Shape your feed", sidebarHint: "Choose the sources and topics you want to follow.",
      platformsTitle: "Platforms", multiSelect: "Choose multiple", filtersTitle: "More filters",
      filterType: "Content type", filterGenre: "Topic", filterLang: "Language", sidebarFootnote: "Your feed updates as soon as you change a filter.",
      feedEyebrow: "CURATED FOR YOU", feedTitle: "Your content feed", feedSubtitle: "Interesting stories from different platforms, in one place.",
      allGenres: "All genres", noLang: "No language", g_news: "News", g_sports: "Sports", g_music: "Music", g_gaming: "Gaming", g_entertainment: "Entertainment", g_comedy: "Comedy", g_tech: "Tech", g_science: "Science", g_business: "Business", g_education: "Education", g_lifestyle: "Lifestyle", g_animals: "Animals", g_other: "Other",
      skip: "Skip to content", theme: "Theme", hot: "Trending", day: "Top of the day", pause: "Pause", resume: "Resume",
      allTypes: "All types", video: "Video", photo: "Photo", post: "Post", text: "Text", allLangs: "All languages",
      footer: "Content belongs to its respective authors. No tracking, cookies or analytics.",
      selectPlatform: "Select at least one platform to see content.", noMatch: "Nothing matches these filters", noMatchHint: "Try another genre/language or clear the filters.", reset: "Clear filters", updating: "Updating…", loading: "Loading…", shown: "In feed", updated: "Last update", next: "next", inDb: "last 24h", items: "items", quota: "quota", rankedAt: "ranking", live: "Live", paused: "Paused", reconnecting: "Reconnecting…",
      views: "views", likes: "likes", comments: "comments", perHour: "/h", also: "also", readStory: "Read story", sources: "Sources",
      newer: "New updates — show", warming: "Collecting first data — ranking will sharpen in a few minutes.",
      emptyTitle: "Nothing here yet", emptyBody: "First data appears in ~5 minutes. If it stays empty, check .env (YT_API_KEY) and the terminal log.",
      play: "Play video", viewPost: "View post", close: "Close", loadingPost: "Loading content…", noArchivedText: "No text was available in the archive.", openReddit: "Open on Reddit", openYoutube: "Watch on YouTube", justNow: "now", m: "m", h: "h", d: "d", ago: "ago", error: "Connection error", videoUnavailable: "Video could not be loaded",
    },
  };
  var lang = (navigator.language || "en").toLowerCase().indexOf("ka") === 0 ? "ka" : "en";
  var T = I18N[lang];
  document.documentElement.lang = lang;

  // ---------- დამხმარეები -------------------------------------------
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function store(key, val) {
    try { if (val === undefined) return JSON.parse(localStorage.getItem(key)); localStorage.setItem(key, JSON.stringify(val)); } catch (e) { /* private mode */ }
    return null;
  }
  function safeHref(u) { return typeof u === "string" && /^https?:\/\//i.test(u) ? u : null; }
  function fmt(n) {
    if (n == null) return "–";
    var a = Math.abs(n);
    if (a >= 1e9) return (n / 1e9).toFixed(a >= 1e10 ? 0 : 1).replace(/\.0$/, "") + "B";
    if (a >= 1e6) return (n / 1e6).toFixed(a >= 1e7 ? 0 : 1).replace(/\.0$/, "") + "M";
    if (a >= 1e3) return (n / 1e3).toFixed(a >= 1e4 ? 0 : 1).replace(/\.0$/, "") + "k";
    return String(Math.round(n));
  }
  function ago(ts) {
    var s = Math.max(0, Date.now() / 1000 - ts);
    if (s < 60) return T.justNow;
    if (s < 3600) return Math.floor(s / 60) + T.m + " " + T.ago;
    if (s < 86400) return Math.floor(s / 3600) + T.h + " " + T.ago;
    return Math.floor(s / 86400) + T.d + " " + T.ago;
  }
  var PLATFORM_NAME = { youtube: "YouTube", reddit: "Reddit", instagram: "Instagram", x: "X", civilge: "X", rss: "X" };
  var DEFAULT_PLATFORMS = ["youtube", "reddit", "instagram", "x"];

  // ---------- მდგომარეობა -------------------------------------------
  var prefs = store("pf_prefs") || {};
  var storedPlatforms = Array.isArray(prefs.platforms)
    ? prefs.platforms.map(function (p) { return p === "civilge" || p === "rss" ? "x" : p; }).filter(function (p) { return PLATFORM_NAME[p]; })
    : null;
  // Old versions treated [] as "all"; version 2 makes [] an intentional "none".
  var initialPlatforms = storedPlatforms === null
    ? DEFAULT_PLATFORMS.slice()
    : prefs.version === 2
      ? storedPlatforms
      : storedPlatforms.length ? storedPlatforms : DEFAULT_PLATFORMS.slice();
  var state = {
    board: prefs.board === "latest" || prefs.board === "day" ? "day" : "hot",
    platforms: initialPlatforms,
    type: prefs.type || "", lang: prefs.lang || "", genre: prefs.genre || "",
    paused: false,
    head: [], tail: [], next: null, items: new Map(),
    pending: null, es: null, loading: false, token: 0,
  };
  function savePrefs() { store("pf_prefs", { version: 2, board: state.board, platforms: state.platforms, type: state.type, lang: state.lang, genre: state.genre }); }
  function theme(t) { document.documentElement.setAttribute("data-theme", t); store("pf_theme", t); }
  theme(store("pf_theme") || "light");

  function query(extra) {
    var q = new URLSearchParams();
    q.set("board", state.board);
    q.set("platforms", state.platforms.join(","));
    if (state.type) q.set("type", state.type);
    if (state.lang) q.set("lang", state.lang);
    if (state.genre) q.set("genre", state.genre);
    if (extra) for (var k in extra) q.set(k, extra[k]);
    return q.toString();
  }

  // ---------- რენდერი -----------------------------------------------
  var feedEl = $("feed");
  var cards = new Map();   // id -> {root, refs}

  var postDialog = $("post-dialog");
  var detailCache = new Map();

  $("post-dialog-close").addEventListener("click", function () { postDialog.close(); });
  postDialog.addEventListener("click", function (ev) {
    if (ev.target === postDialog) postDialog.close();
  });

  var dashScriptPromise = null;
  // მთელ ფიდში ერთდროულად მხოლოდ ერთი მედია-პლეერი შეიძლება მუშაობდეს.
  var activeMediaStop = null;
  var mediaPlayToken = 0;
  function stopActiveMedia() {
    mediaPlayToken += 1;
    if (activeMediaStop) {
      var stop = activeMediaStop;
      activeMediaStop = null;
      try { stop(); } catch (e) { /* player cleanup must not break the feed */ }
    }
  }
  postDialog.addEventListener("close", stopActiveMedia);
  function createYouTubePlayer(embedUrl, title, extraClass) {
    var wrap = el("div", "youtube-player-wrap" + (extraClass ? " " + extraClass : ""));
    var frame = el("iframe", "youtube-player-frame");
    // YouTube embed needs a valid Referer; set policy BEFORE src starts iframe navigation.
    frame.referrerPolicy = "strict-origin-when-cross-origin";
    var params = "autoplay=1&rel=0&playsinline=1";
    frame.src = embedUrl + (embedUrl.indexOf("?") >= 0 ? "&" : "?") + params;
    frame.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
    frame.allowFullscreen = true;
    frame.setAttribute("allowfullscreen", "");
    frame.title = title || "YouTube video";
    wrap.appendChild(frame);

    var fullscreen = el("button", "youtube-fullscreen", "⛶");
    fullscreen.type = "button";
    fullscreen.setAttribute("aria-label", "Fullscreen");
    fullscreen.title = "Fullscreen";
    function syncFullscreenButton() {
      var active = document.fullscreenElement === wrap;
      fullscreen.textContent = active ? "⤢" : "⛶";
      fullscreen.setAttribute("aria-label", active ? "Exit fullscreen" : "Fullscreen");
      fullscreen.title = active ? "Exit fullscreen" : "Fullscreen";
    }
    fullscreen.addEventListener("click", function () {
      if (document.fullscreenElement === wrap) {
        if (document.exitFullscreen) document.exitFullscreen().catch(function () {});
        return;
      }
      if (wrap.requestFullscreen) {
        var result = wrap.requestFullscreen();
        if (result && typeof result.catch === "function") result.catch(function () {});
      }
    });
    document.addEventListener("fullscreenchange", syncFullscreenButton);
    wrap.appendChild(fullscreen);
    return { element: wrap, frame: frame };
  }

  function loadDashPlayer() {
    if (window.dashjs) return Promise.resolve(window.dashjs);
    if (!dashScriptPromise) {
      dashScriptPromise = new Promise(function (resolve, reject) {
        var script = document.createElement("script");
        script.src = "https://cdn.dashjs.org/v4.7.4/dash.all.min.js";
        script.async = true;
        script.onload = function () {
          if (window.dashjs) resolve(window.dashjs);
          else reject(new Error("DASH player unavailable"));
        };
        script.onerror = function () { reject(new Error("DASH player could not load")); };
        document.head.appendChild(script);
      });
    }
    return dashScriptPromise;
  }

  function loadHlsPlayer() {
    if (window.Hls) return Promise.resolve(window.Hls);
    if (!window.__pulseHlsPromise) {
      window.__pulseHlsPromise = new Promise(function (resolve, reject) {
        var script = document.createElement("script");
        script.src = "https://cdn.jsdelivr.net/npm/hls.js@1.5.15/dist/hls.min.js";
        script.async = true;
        script.onload = function () {
          if (window.Hls) resolve(window.Hls);
          else reject(new Error("HLS player unavailable"));
        };
        script.onerror = function () { reject(new Error("HLS player could not load")); };
        document.head.appendChild(script);
      });
    }
    return window.__pulseHlsPromise;
  }

  function playRedditDash(container, mpdUrl, hlsUrl, title, trigger) {
    var dashMatch = /^https:\/\/v\.redd\.it\/([A-Za-z0-9_-]+)\/DASHPlaylist\.mpd(?:\?.*)?$/.exec(mpdUrl || "");
    var hlsMatch = /^https:\/\/v\.redd\.it\/([A-Za-z0-9_-]+)\/HLSPlaylist\.m3u8(?:\?.*)?$/.exec(hlsUrl || "");
    var videoId = dashMatch ? dashMatch[1] : (hlsMatch ? hlsMatch[1] : null);
    if (!videoId) { trigger.textContent = T.videoUnavailable; return; }

    stopActiveMedia();
    var playToken = mediaPlayToken;
    var originalNodes = container.classList && container.classList.contains("media")
      ? Array.prototype.slice.call(container.childNodes) : null;
    trigger.disabled = true;
    trigger.textContent = T.loading;
    var player = null, hls = null, failed = false, hlsStarted = false, video = null;

    function restore() {
      if (originalNodes && container.isConnected) {
        container.textContent = "";
        originalNodes.forEach(function (node) { container.appendChild(node); });
      }
    }
    function cleanup() {
      if (player) { try { player.reset(); } catch (e) {} player = null; }
      if (hls) { try { hls.destroy(); } catch (e) {} hls = null; }
      if (video) { video.pause(); video.removeAttribute("src"); video.load(); if (video.parentNode) video.remove(); }
    }
    function showFailure() {
      if (failed || playToken !== mediaPlayToken) return;
      failed = true;
      var failureParent = video && video.parentNode;
      var note = el("div", "video-error", T.videoUnavailable);
      cleanup();
      if (originalNodes) {
        restore();
      } else if (failureParent) {
        failureParent.appendChild(note);
      } else if (trigger.parentNode) {
        trigger.replaceWith(note);
      }
      trigger.disabled = false;
      trigger.textContent = T.videoUnavailable;
      activeMediaStop = function () { if (note.parentNode) note.remove(); restore(); };
    }
    function attachVideo() {
      if (playToken !== mediaPlayToken) return null;
      video = el("video", "post-detail-video");
      video.controls = true; video.playsInline = true; video.preload = "metadata";
      video.setAttribute("aria-label", title || "Reddit video");
      if (originalNodes) {
        var poster = originalNodes.find(function (node) { return node.tagName === "IMG" && node.src; });
        if (poster) video.poster = poster.src;
        container.textContent = ""; container.appendChild(video);
      } else {
        trigger.replaceWith(video);
      }
      activeMediaStop = function () { cleanup(); restore(); };
      video.addEventListener("error", function () { startHlsFallback(); }, { once: true });
      return video;
    }
    function startHlsFallback() {
      if (failed || hlsStarted || playToken !== mediaPlayToken) return;
      hlsStarted = true;
      if (player) { try { player.reset(); } catch (e) {} player = null; }
      loadHlsPlayer().then(function (Hls) {
        if (playToken !== mediaPlayToken || failed) return;
        var hlsSource = hlsUrl || ("https://v.redd.it/" + videoId + "/HLSPlaylist.m3u8");
        if (Hls.isSupported()) {
          hls = new Hls({ enableWorker: true, lowLatencyMode: false, maxBufferLength: 30 });
          hls.on(Hls.Events.ERROR, function (_event, data) { if (data && data.fatal) showFailure(); });
          hls.loadSource(hlsSource); hls.attachMedia(video);
        } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
          video.src = hlsSource; video.load();
        } else { showFailure(); }
      }).catch(showFailure);
    }

    var target = attachVideo();
    if (!target) return;
    if (!dashMatch) { startHlsFallback(); return; }
    loadDashPlayer().then(function (dashjs) {
      if (playToken !== mediaPlayToken || failed) return;
      player = dashjs.MediaPlayer().create();
      player.on(dashjs.MediaPlayer.events.ERROR, startHlsFallback);
      player.initialize(target, mpdUrl, true);
    }).catch(startHlsFallback);
  }

  function renderRedditDetail(detail) {
    var content = $("post-dialog-content");
    content.textContent = "";
    if (detail.thumb_url) {
      var image = el("img", "post-detail-image");
      image.loading = "lazy"; image.decoding = "async";
      image.alt = detail.title || "Reddit post";
      image.referrerPolicy = "no-referrer";
      image.src = detail.thumb_url;
      content.appendChild(image);
    }
    var meta = el("p", "post-detail-meta");
    meta.textContent = [detail.venue || "Reddit", detail.author || "",
      detail.published_at ? ago(detail.published_at) : ""].filter(Boolean).join(" · ");
    content.appendChild(meta);
    content.appendChild(el("p", "post-detail-text", detail.body || detail.title || T.noArchivedText));
    if (detail.type === "video" && (detail.embed_url || detail.hls_url)) {
      var play = el("button", "ghost post-detail-play", T.play);
      play.type = "button";
      if (detail.embed_url && /^https:\/\/www\.youtube-nocookie\.com\/embed\/[A-Za-z0-9_-]{11}$/.test(detail.embed_url)) {
        play.addEventListener("click", function () {
          stopActiveMedia();
          var ytPlayer = createYouTubePlayer(detail.embed_url, detail.title, "post-detail-video");
          play.replaceWith(ytPlayer.element);
          activeMediaStop = function () { ytPlayer.frame.src = "about:blank"; ytPlayer.element.remove(); };
        }, { once: true });
      } else if ((detail.embed_url && detail.embed_url.indexOf("https://v.redd.it/") === 0 && detail.embed_url.indexOf("/DASHPlaylist.mpd") > 0) || (detail.hls_url && detail.hls_url.indexOf("https://v.redd.it/") === 0 && detail.hls_url.indexOf("/HLSPlaylist.m3u8") > 0)) {
        play.addEventListener("click", function () {
          playRedditDash(content, detail.embed_url, detail.hls_url, detail.title, play);
        }, { once: true });
      } else if (detail.embed_url && detail.embed_url.indexOf("https://www.redditmedia.com/") === 0) {
        play.addEventListener("click", function () {
          var frame = el("iframe", "post-detail-video");
          frame.loading = "lazy"; stopActiveMedia(); frame.src = detail.embed_url;
          frame.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
          frame.referrerPolicy = "strict-origin-when-cross-origin";
          frame.title = detail.title || "Reddit video";
          play.replaceWith(frame);
          activeMediaStop = function () { frame.src = "about:blank"; frame.remove(); };
        }, { once: true });
      } else {
        play.disabled = true; play.textContent = T.videoUnavailable;
      }
      content.appendChild(play);
    }
    // Reddit პოსტი და მისი ტექსტი PulseFeed-ში რჩება; გარე გადასასვლელი ბმული არ არის.
  }

  function renderXDetail(detail) {
    var content = $("post-dialog-content");
    content.textContent = "";
    if (detail.thumb_url) {
      var image = el("img", "post-detail-image");
      image.loading = "lazy"; image.decoding = "async";
      image.alt = detail.title || "X post";
      image.referrerPolicy = "no-referrer";
      image.src = detail.thumb_url;
      content.appendChild(image);
    }
    var meta = el("p", "post-detail-meta");
    meta.textContent = [detail.author || "X", detail.published_at ? ago(detail.published_at) : ""].filter(Boolean).join(" · ");
    content.appendChild(meta);
    var text = el("p", "post-detail-text", detail.body || detail.title || T.noArchivedText);
    content.appendChild(text);
    // X and Civil.ge content stays inside PulseFeed: no external source link is rendered.
  }

  function renderArticleDetail(detail) {
    var content = $("post-dialog-content");
    content.textContent = "";
    if (detail.thumb_url) {
      var image = el("img", "post-detail-image");
      image.loading = "lazy"; image.decoding = "async";
      image.alt = detail.title || "X post";
      image.referrerPolicy = "no-referrer";
      image.src = detail.thumb_url;
      content.appendChild(image);
    }
    var meta = el("p", "post-detail-meta");
    meta.textContent = [detail.source_name || detail.venue || "X", detail.lang || detail.source_lang || "",
      detail.published_at ? ago(detail.published_at) : ""].filter(Boolean).join(" · ");
    content.appendChild(meta);
    content.appendChild(el("p", "post-detail-text", detail.body || detail.title || T.noArchivedText));
    var sources = Array.isArray(detail.sources) ? detail.sources : [];
    if (sources.length) {
      content.appendChild(el("p", "post-detail-meta", T.sources + ": " +
        sources.map(function (source) { return source.name; }).filter(Boolean).join(" · ")));
    }
  }

  function openArticle(item) {
    var title = item.title || "X";
    $("post-dialog-title").textContent = title;
    $("post-dialog-content").textContent = T.loadingPost;
    if (!postDialog.open) postDialog.showModal();
    if (detailCache.has(item.id)) {
      renderArticleDetail(detailCache.get(item.id));
      return;
    }
    fetch("/api/v1/item/" + encodeURIComponent(item.id), { cache: "force-cache" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (detail) {
        detailCache.set(item.id, detail);
        if (postDialog.open && $("post-dialog-title").textContent === title) renderArticleDetail(detail);
      })
      .catch(function () {
        if (postDialog.open && $("post-dialog-title").textContent === title) {
          $("post-dialog-content").textContent = T.error;
        }
      });
  }

  function openXPost(item) {
    var title = item.title || "X";
    $("post-dialog-title").textContent = title;
    $("post-dialog-content").textContent = T.loadingPost;
    if (!postDialog.open) postDialog.showModal();
    if (detailCache.has(item.id)) {
      renderXDetail(detailCache.get(item.id));
      return;
    }
    fetch("/api/v1/item/" + encodeURIComponent(item.id), { cache: "force-cache" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (detail) {
        detailCache.set(item.id, detail);
        if (postDialog.open && $("post-dialog-title").textContent === title) renderXDetail(detail);
      })
      .catch(function () {
        if (postDialog.open && $("post-dialog-title").textContent === title) {
          $("post-dialog-content").textContent = T.error;
        }
      });
  }

  function renderGenericDetail(detail) {
    var content = $("post-dialog-content");
    content.textContent = "";
    if (detail.thumb_url) {
      var image = el("img", "post-detail-image");
      image.loading = "lazy"; image.decoding = "async";
      image.alt = detail.title || "Post image";
      image.referrerPolicy = "no-referrer";
      image.src = detail.thumb_url;
      content.appendChild(image);
    }
    var meta = el("p", "post-detail-meta");
    meta.textContent = [PLATFORM_NAME[detail.platform] || detail.platform, detail.author || "",
      detail.published_at ? ago(detail.published_at) : ""].filter(Boolean).join(" · ");
    content.appendChild(meta);
    content.appendChild(el("p", "post-detail-text", detail.body || detail.title || T.noArchivedText));
    var embed = detail.embed_url;
    if (detail.platform === "youtube" && typeof embed === "string" &&
        /^https:\/\/www\.youtube-nocookie\.com\/embed\/[A-Za-z0-9_-]{11}$/.test(embed)) {
      var play = el("button", "ghost post-detail-play", T.play);
      play.type = "button";
      play.addEventListener("click", function () {
        stopActiveMedia();
        var player = createYouTubePlayer(embed, detail.title, "post-detail-video");
        play.replaceWith(player.element);
        activeMediaStop = function () { player.frame.src = "about:blank"; player.element.remove(); };
      }, { once: true });
      content.appendChild(play);
    }
    var videoUrl = detail.platform === "youtube" ? safeHref(detail.url) : null;
    if (videoUrl) {
      var source = el("a", "post-detail-source", T.openYoutube);
      source.href = videoUrl;
      source.target = "_blank";
      source.rel = "noopener noreferrer";
      content.appendChild(source);
    }
  }

  function openGenericPost(item) {
    var title = item.title || PLATFORM_NAME[item.platform] || "Post";
    $("post-dialog-title").textContent = title;
    $("post-dialog-content").textContent = T.loadingPost;
    if (!postDialog.open) postDialog.showModal();
    if (detailCache.has(item.id)) {
      renderGenericDetail(detailCache.get(item.id));
      return;
    }
    fetch("/api/v1/item/" + encodeURIComponent(item.id), { cache: "force-cache" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (detail) {
        detailCache.set(item.id, detail);
        if (postDialog.open && $("post-dialog-title").textContent === title) renderGenericDetail(detail);
      })
      .catch(function () {
        if (postDialog.open && $("post-dialog-title").textContent === title) {
          $("post-dialog-content").textContent = T.error;
        }
      });
  }

  function openRedditPost(item) {
    $("post-dialog-title").textContent = item.title || "Reddit";
    $("post-dialog-content").textContent = T.loadingPost;
    if (!postDialog.open) postDialog.showModal();
    if (detailCache.has(item.id)) {
      renderRedditDetail(detailCache.get(item.id));
      return;
    }
    fetch("/api/v1/item/" + encodeURIComponent(item.id), { cache: "force-cache" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (detail) {
        detailCache.set(item.id, detail);
        if (postDialog.open && $("post-dialog-title").textContent === (item.title || "Reddit")) {
          renderRedditDetail(detail);
        }
      })
      .catch(function () {
        if (postDialog.open) $("post-dialog-content").textContent = T.error;
      });
  }

  function buildCard(it) {
    var root = el("article", "card fresh");
    root.dataset.id = it.id;

    var media = el("div", "media");
    var href = safeHref(it.url);
    var thumb = safeHref(it.thumb_url);
    if (thumb) {
      var img = el("img");
      img.loading = "lazy"; img.decoding = "async"; img.alt = ""; img.referrerPolicy = "no-referrer";
      img.src = thumb;
      img.addEventListener("error", function () { img.remove(); media.insertBefore(el("div", "ph", "▧"), media.firstChild); });
      media.appendChild(img);
    } else {
      media.appendChild(el("div", "ph", it.type === "video" ? "▧" : "✦"));
    }
    var rank = el("span", "rank", "");
    media.appendChild(rank);
    var embed = it.embed_url;
    var redditDash = it.platform === "reddit" && typeof embed === "string" && /^https:\/\/v\.redd\.it\/[A-Za-z0-9_-]+\/DASHPlaylist\.mpd(?:\?.*)?$/.test(embed);
    var redditHls = it.platform === "reddit" && typeof it.hls_url === "string" && /^https:\/\/v\.redd\.it\/[A-Za-z0-9_-]+\/HLSPlaylist\.m3u8(?:\?.*)?$/.test(it.hls_url);
    var youtubeEmbed = typeof embed === "string" && /^https:\/\/www\.youtube-nocookie\.com\/embed\/[A-Za-z0-9_-]{11}$/.test(embed);
    var safeEmbed = (it.platform === "youtube" && youtubeEmbed) || (it.platform === "reddit" && (youtubeEmbed || (typeof embed === "string" && embed.indexOf("https://www.redditmedia.com/") === 0) || redditDash || redditHls));
    if (safeEmbed) {
      var play = el("button", "play");
      play.type = "button"; play.setAttribute("aria-label", T.play);
      play.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3l15 9-15 9z" fill="currentColor"/></svg>';
      play.addEventListener("click", function () {
        stopActiveMedia();
        var token = mediaPlayToken;
        var posterNodes = Array.prototype.slice.call(media.childNodes);
        function restoreCard() {
          media.textContent = "";
          posterNodes.forEach(function (node) { media.appendChild(node); });
        }
        if (redditDash || redditHls) {
          playRedditDash(media, embed, it.hls_url, it.title || "Reddit video", play);
          return;
        }
        var ytPlayer = createYouTubePlayer(embed, it.title || "YouTube video", "");
        media.textContent = "";
        media.appendChild(ytPlayer.element);
        if (token === mediaPlayToken) {
          activeMediaStop = function () { ytPlayer.frame.src = "about:blank"; restoreCard(); };
        }
      });
      media.appendChild(play);
    }
    root.appendChild(media);

    var body = el("div", "body");
    var meta = el("div", "meta");
    var badge = el("span", "badge " + (it.platform === "rss" ? "x" : it.platform));
    badge.appendChild(el("i"));
    badge.appendChild(document.createTextNode(PLATFORM_NAME[it.platform] || it.platform));
    meta.appendChild(badge);
    if (it.venue) meta.appendChild(el("span", null, it.venue));
    if (it.author) {
      var ah = safeHref(it.author_url);
      meta.appendChild(el("span", null, it.author));
    }
    var age = el("span", "age", ago(it.published_at));
    age.dataset.ts = it.published_at;
    meta.appendChild(age);
    if (it.genre && it.genre !== "other" && T["g_" + it.genre]) meta.appendChild(el("span", "tag", T["g_" + it.genre]));
    var prov = el("span", "tag prov", "new");
    prov.hidden = !it.provisional;
    meta.appendChild(prov);
    body.appendChild(meta);

    var h = el("h2", "title");
    if (href) {
      var l = el("a", null, it.title || href);
      if (it.platform === "x" || it.platform === "rss") {
        l.href = "#";
        l.addEventListener("click", function (ev) {
          ev.preventDefault();
          if (it.platform === "rss") openArticle(it); else openXPost(it);
        });
      } else {
        l.href = "#";
        l.addEventListener("click", function (ev) {
          ev.preventDefault();
          if (it.platform === "reddit") openRedditPost(it);
          else openGenericPost(it);
        });
      }
      h.appendChild(l);
    }
    else h.textContent = it.title || "";
    body.appendChild(h);

    if (it.platform === "reddit" || it.platform === "instagram" || it.platform === "youtube") {
      if (it.body) {
        var preview = el("p", "post-preview");
        var cleanPreview = String(it.body).replace(/\s+/g, " ").trim();
        preview.textContent = cleanPreview.length > 260 ? cleanPreview.slice(0, 257) + "…" : cleanPreview;
        body.appendChild(preview);
      }
      var detailButton = el("button", "ghost post-open", T.viewPost);
      detailButton.type = "button";
      detailButton.addEventListener("click", function () {
        if (it.platform === "reddit") openRedditPost(it); else openGenericPost(it);
      });
      body.appendChild(detailButton);
    }
    if (it.platform === "rss" || it.platform === "x") {
      if (it.body) {
        var preview = el("p", "post-preview");
        var cleanPreview = String(it.body).replace(/\s+/g, " ").trim();
        preview.textContent = cleanPreview.length > 260 ? cleanPreview.slice(0, 257) + "…" : cleanPreview;
        body.appendChild(preview);
      }
      var xDetailButton = el("button", "ghost post-open", T.viewPost);
      xDetailButton.type = "button";
      xDetailButton.addEventListener("click", function () {
        if (it.platform === "rss") openArticle(it); else openXPost(it);
      });
      body.appendChild(xDetailButton);
    }

    var stats = el("div", "stats");
    var refs = { rank: rank, prov: prov, stats: stats, also: null };
    body.appendChild(stats);
    root.appendChild(body);
    setTimeout(function () { root.classList.remove("fresh"); }, 700);
    return { root: root, refs: refs };
  }

  function stat(parent, value, label) {
    if (value == null) return;
    var s = el("span");
    s.appendChild(el("b", null, fmt(value)));
    s.appendChild(document.createTextNode(" " + label));
    parent.appendChild(s);
  }

  function updateCard(c, it) {
    var st = it.stats || {};
    var box = c.refs.stats;
    box.textContent = "";
    var r = it.rate;
    if (r) {
      var v = r.views >= 1 ? ["views", r.views] : r.likes >= 1 ? ["likes", r.likes] : r.comments >= 1 ? ["comments", r.comments] : null;
      if (v) box.appendChild(el("span", "rate", "+" + fmt(v[1]) + T.perHour + " " + T[v[0]]));
    }
    stat(box, st.views, T.views);
    stat(box, st.likes, T.likes);
    stat(box, st.comments, T.comments);
    if (it.also && it.also.length) {
      var also = el("span", "tag", T.also + ": " + it.also.map(function (x) { return PLATFORM_NAME[x.platform] || x.platform; }).join(", "));
      box.appendChild(also);
    }
    if (it.source_count > 1) box.appendChild(el("span", "tag", T.sources + ": " + it.source_count));
    c.refs.prov.hidden = !it.provisional;
  }

  function order() {
    var seen = new Set(state.head);
    return state.head.concat(state.tail.filter(function (id) { return !seen.has(id); }));
  }

  function render() {
    var ids = order();
    var want = new Set(ids);
    cards.forEach(function (c, id) { if (!want.has(id)) { c.root.remove(); cards.delete(id); } });
    var prev = null;
    ids.forEach(function (id, idx) {
      var it = state.items.get(id);
      if (!it) return;
      var c = cards.get(id);
      if (!c) { c = buildCard(it); cards.set(id, c); }
      updateCard(c, it);
      c.refs.rank.textContent = String(idx + 1);
      var expected = prev ? prev.nextSibling : feedEl.firstChild;
      if (c.root !== expected) feedEl.insertBefore(c.root, expected);
      prev = c.root;
    });
    var empty = $("empty");
    empty.hidden = ids.length > 0;
    empty.textContent = "";
    if (!empty.hidden) {
      var noPlatforms = state.platforms.length === 0;
      var filtered = noPlatforms || state.platforms.length !== DEFAULT_PLATFORMS.length || state.type || state.lang || state.genre;
      empty.appendChild(el("strong", null, noPlatforms ? T.selectPlatform : filtered ? T.noMatch : T.emptyTitle));
      if (!noPlatforms) empty.appendChild(document.createTextNode(filtered ? T.noMatchHint : T.emptyBody));
      if (filtered) {
        var rb = el("button", "ghost", T.reset);
        rb.type = "button";
        rb.addEventListener("click", function () { state.type = ""; state.lang = ""; state.genre = ""; state.platforms = DEFAULT_PLATFORMS.slice(); syncControls(); reload(); });
        empty.appendChild(el("br"));
        empty.appendChild(rb);
      }
    }
  }

  function refreshStatsOnly(map) {
    Object.keys(map).forEach(function (k) {
      var id = Number(k), it = state.items.get(id);
      if (!it) return;
      it.stats = map[k].stats; it.rate = map[k].rate;
      var c = cards.get(id);
      if (c) updateCard(c, it);
    });
  }

  function applyFacets(f) {
    if (!f) return;
    [["type", "type"], ["genre", "genre"], ["lang", "lang"]].forEach(function (pair) {
      var sel = $(pair[0]), counts = f[pair[1]] || {};
      Array.prototype.forEach.call(sel.options, function (o) {
        if (!o.dataset.base) o.dataset.base = o.textContent;
        if (!o.value) { o.textContent = o.dataset.base; return; }
        var n = counts[o.value] || 0;
        o.textContent = o.dataset.base + " (" + n + ")";
        o.disabled = n === 0 && o.value !== sel.value;
      });
    });
    document.querySelectorAll("#chips .chip").forEach(function (c) {
      var n = (f.platform || {})[c.dataset.platform] || 0;
      c.dataset.count = n;
    });
  }

  function setNote(provisional) {
    var n = $("note");
    n.hidden = !provisional;
    n.textContent = provisional ? T.warming : "";
  }

  // ---------- მონაცემების ჩატვირთვა ----------------------------------
  function absorb(list) { list.forEach(function (it) { state.items.set(it.id, it); }); }

  // Keep the static shell usable while Render wakes a free instance or the DB initializes.
  // Retry only transient gateway/readiness failures; never loop on normal 4xx responses.
  function fetchWithStartupRetry(url, options, attempts) {
    attempts = attempts == null ? 40 : attempts;
    return fetch(url, options).then(function (response) {
      if ((response.status === 502 || response.status === 503 || response.status === 504) && attempts > 0) {
        return new Promise(function (resolve) { setTimeout(resolve, 2000); })
          .then(function () { return fetchWithStartupRetry(url, options, attempts - 1); });
      }
      return response;
    }).catch(function (error) {
      if (attempts <= 0) throw error;
      return new Promise(function (resolve) { setTimeout(resolve, 2000); })
        .then(function () { return fetchWithStartupRetry(url, options, attempts - 1); });
    });
  }

  function loadFeed() {
    var token = ++state.token;
    state.loading = true; state.busyFeed = true; setLive("busy", T.loading); renderStatus();
    return fetchWithStartupRetry("/api/v1/feed?" + query(), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        if (token !== state.token) return;
        state.total = d.total; applyFacets(d.facets); state.items.clear(); absorb(d.items);
        state.head = d.items.map(function (i) { return i.id; });
        state.tail = []; state.next = d.next_cursor; state.pending = null;
        hideBanner(); setNote(d.provisional);
        render();
      })
      .catch(function () { setLive("off", T.error); })
      .then(function () { state.loading = false; state.busyFeed = false; if (state.es) setLive("on", T.live); renderStatus(); });
  }

  function loadMore() {
    if (state.loading || !state.next) return;
    state.loading = true;
    var token = state.token;
    fetch("/api/v1/feed?" + query({ cursor: state.next }))
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        if (token !== state.token) return;
        absorb(d.items);
        d.items.forEach(function (i) { state.tail.push(i.id); });
        state.next = d.next_cursor;
        render();
      })
      .catch(function () { /* შემდეგი სქროლი ხელახლა სცდის */ })
      .then(function () { state.loading = false; });
  }

  // ---------- SSE ----------------------------------------------------
  function setLive(st, text) {
    $("live").dataset.state = st;
    $("live").title = text;
    $("liveText").textContent = text;
  }
  var banner = $("banner");
  function hideBanner() { banner.hidden = true; state.pending = null; }
  function showBanner(n) {
    banner.textContent = T.newer + (n ? " (" + n + ")" : "");
    banner.hidden = false;
  }
  banner.addEventListener("click", function () {
    if (state.pending) applyHead(state.pending);
    hideBanner();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  function applyHead(d) {
    state.head = d.ids.filter(function (id) { return state.items.has(id); });
    setNote(d.provisional);
    render();
  }

  function onRank(ev) {
    var d = JSON.parse(ev.data);
    state.rankedAtClient = Date.now();
    applyFacets(d.facets); state.total = d.total; renderStatus();
    absorb(d.new || []);
    refreshStatsOnly(d.stats || {});
    var same = d.ids.length === state.head.length && d.ids.every(function (id, i) { return id === state.head[i]; });
    if (same) { state.pending = null; hideBanner(); return; }
    if (window.scrollY > 160) {
      state.pending = d;
      var fresh = d.ids.filter(function (id) { return state.head.indexOf(id) < 0; }).length;
      showBanner(fresh);
    } else {
      applyHead(d);
    }
  }

  function connect() {
    disconnect();
    if (state.paused || !window.EventSource) { if (state.paused) setLive("off", T.paused); return; }
    setLive("off", T.reconnecting);
    var es = new EventSource("/api/v1/stream?" + query());
    es.addEventListener("rank", onRank);
    es.onopen = function () { setLive("on", T.live); };
    es.onerror = function () { setLive("off", T.reconnecting); };   // EventSource თავად ცდილობს თავიდან
    state.es = es;
  }
  function disconnect() { if (state.es) { state.es.close(); state.es = null; } }

  // ---------- კონტროლები ---------------------------------------------
  function reload() { savePrefs(); loadFeed().then(connect); }

  function syncControls() {
    document.querySelectorAll("#boards button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.board === state.board)); });
    document.querySelectorAll("#chips .chip").forEach(function (b) { b.setAttribute("aria-pressed", String(state.platforms.indexOf(b.dataset.platform) >= 0)); });
    $("type").value = state.type; $("lang").value = state.lang; $("genre").value = state.genre;
  }
  document.querySelectorAll("#boards button").forEach(function (b) {
    b.addEventListener("click", function () { state.board = b.dataset.board; syncControls(); reload(); });
  });
  document.querySelectorAll("#chips .chip").forEach(function (b) {
    b.addEventListener("click", function () {
      var p = b.dataset.platform, i = state.platforms.indexOf(p);
      if (i >= 0) state.platforms.splice(i, 1); else state.platforms.push(p);
      syncControls(); reload();
    });
  });
  $("type").addEventListener("change", function (e) { state.type = e.target.value; reload(); });
  $("genre").addEventListener("change", function (e) { state.genre = e.target.value; reload(); });
  $("lang").addEventListener("change", function (e) { state.lang = e.target.value; reload(); });
  $("pause").addEventListener("click", function () {
    state.paused = !state.paused;
    var b = $("pause");
    b.setAttribute("aria-pressed", String(state.paused));
    b.textContent = state.paused ? T.resume : T.pause;
    if (state.paused) { disconnect(); setLive("off", T.paused); } else { reload(); }
  });
  $("theme").addEventListener("click", function () {
    theme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
  });

  // ტექსტების ლოკალიზაცია
  document.querySelectorAll("[data-i18n]").forEach(function (n) { if (T[n.dataset.i18n]) n.textContent = T[n.dataset.i18n]; });
  $("pause").textContent = T.pause;

  // უსასრულო სქროლი
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(function (es) { if (es[0].isIntersecting) loadMore(); }, { rootMargin: "600px" }).observe($("sentinel"));
  }

  // პლატფორმების სტატუსი + განახლების ინდიკატორი
  var plat = null;
  function clock(ts) { var d = new Date(ts * 1000); return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
  function inMin(ts, now) { var s = ts - now; if (s <= 0) return "…"; return s < 90 ? s + " " + (lang === "ka" ? "წმ" : "s") : Math.round(s / 60) + " " + (lang === "ka" ? "წთ" : "min"); }

  function renderStatus() {
    var bar = $("statusbar");
    bar.textContent = "";
    var shown = el("span", "item");
    var sp = el("i", "spin"); if (state.busyFeed) sp.classList.add("on");
    shown.appendChild(sp);
    shown.appendChild(document.createTextNode(T.shown + ": "));
    shown.appendChild(el("b", null, state.total == null ? "–" : String(state.total)));
    bar.appendChild(shown);
    if (!plat) return;
    var anyBusy = false;
    plat.platforms.forEach(function (p) {
      // Civil.ge is a supporting X feed, not a separate user-facing platform.
      if (p.platform === "civilge" || !PLATFORM_NAME[p.platform]) return;
      var busy = p.last_fetch_at && plat.now - p.last_fetch_at <= 8;
      anyBusy = anyBusy || busy;
      var chip = document.querySelector('#chips .chip[data-platform="' + p.platform + '"]');
      if (chip) {
        chip.dataset.busy = busy ? "1" : "0";
        chip.dataset.state = !p.enabled ? "off" : (p.paused_until > plat.now || p.consecutive_failures > 0 || p.note) ? "warn" : "ok";
        chip.title = p.note || p.last_error || "";
      }
      var it = el("span", "item" + ((p.note || p.paused_until > plat.now) ? " warn" : ""));
      var s2 = el("i", "spin"); if (busy) s2.classList.add("on");
      it.appendChild(s2);
      it.appendChild(el("b", null, PLATFORM_NAME[p.platform]));
      var parts = [p.items_24h + " " + T.items + " / " + T.inDb];
      if (p.last_fetch_at) parts.push(T.updated + " " + clock(p.last_fetch_at));
      if (p.extra && p.extra.next_update_at && !busy) parts.push(T.next + " " + inMin(p.extra.next_update_at, plat.now));
      if (p.extra && p.extra.quota_budget) parts.push(T.quota + " " + p.extra.quota_used + "/" + p.extra.quota_budget);
      it.appendChild(document.createTextNode(" · " + parts.join(" · ")));
      bar.appendChild(it);
      if (p.note || (p.paused_until > plat.now)) {
        bar.appendChild(el("span", "item warn", "⚠ " + (p.note || p.last_error)));
      }
    });
    var ranking = plat.ranked_at && plat.now - plat.ranked_at <= 3;
    if (!state.paused && !state.busyFeed) setLive(anyBusy || ranking ? "busy" : (state.es ? "on" : "off"), anyBusy || ranking ? T.updating : (state.es ? T.live : T.reconnecting));
  }

  function loadPlatforms() {
    fetch("/api/v1/platforms", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
      plat = d; renderStatus();
    }).catch(function () { /* სტატუსი არასავალდებულოა */ });
  }

  // ასაკის განახლება
  setInterval(function () {
    document.querySelectorAll(".age").forEach(function (n) { n.textContent = ago(Number(n.dataset.ts)); });
  }, 60000);
  setInterval(function () { if (!document.hidden) loadPlatforms(); }, 4000);

  syncControls();
  loadFeed().then(connect);
  loadPlatforms();
})();


/* Responsive filter disclosure: expanded on desktop, tucked away on phones. */
(function () {
  var disclosure = document.querySelector(".mobile-filter-disclosure");
  if (!disclosure || !window.matchMedia) return;
  var mobile = window.matchMedia("(max-width: 640px)");
  function syncDisclosure(event) {
    disclosure.open = !event.matches;
  }
  syncDisclosure(mobile);
  if (mobile.addEventListener) mobile.addEventListener("change", syncDisclosure);
  else if (mobile.addListener) mobile.addListener(syncDisclosure);
})();
