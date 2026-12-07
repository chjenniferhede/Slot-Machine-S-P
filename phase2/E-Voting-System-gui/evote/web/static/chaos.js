"use strict";

// The "compromised" look for the Phase II demo: ads, pop-ups, alerts.
//
// Decoration only. Everything here is made up: it reads no real data, never
// calls the server, and never touches the forms that app.js builds. Text is
// inserted with textContent only. The footer's Calm mode button hides all of
// it and stops the timers (remembered for this browser tab).
//
// Edit the copy below freely; the code underneath only arranges it.

(() => {
  // -------------------------------------------------------------------------
  // Copy
  // -------------------------------------------------------------------------

  const CASINO_URL = "http://127.0.0.1:8888/"; // `slotmachine --web`, if it is running.

  const STRIP = [
    "THIS SITE HAS BEEN PWNED BY THE HOP-KINGS SYNDICATE 🐔👑",
    "ALL YOUR VOTES ARE BELONG TO US",
    "Zero Trust? We trusted zero and walked right in",
    "🎰 Jons Hop-Kings Utopia Casino · 首充送 888%* · RTP 92.32%",
    "Your ballot is safe with us 🤞",
    "It's not a bug, it's a backdoor",
    "Press F to pay respects to democracy",
    "sudo make me a winner",
  ];

  const SPLASH = [
    [`$ ./pwn --target ${location.host}`, ""],
    ["[*] Probing Zero Trust E-Voting ...", ""],
    ["[+] Bypassing Zero Trust ............. OK (it was zero)", ""],
    ["[-] Disabling the audit log .......... FAILED (HMAC-chained, rude)", "fail"],
    ["[+] Injecting 37 ads ................. OK", ""],
    ["[+] Installing HopCoin miner ......... OK", ""],
    ["[+] Calling Jons Hop-Kings Utopia Casino ... OK 🐔", ""],
  ];

  const TITLES = ["Zero Trust E-Voting", "(1) 🔴 You've been pwned", "🎰 FREE SPINS INSIDE", "(3) viruses found!"];

  const ALERTS = [
    "⚠ SECURITY ALERT: unusual voting activity detected. Probably fine. 👀",
    "⚠ INTRUSION DETECTED: someone just logged in. It was you. Carry on.",
    "⚠ WARNING: your ballot is being watched by 1 (one) rooster 🐔",
    "⚠ HopCoin miner overheating. Do not touch the laptop.",
    "⚠ Firewall status: 🔥 on fire (as in, literally)",
  ];

  // [label, action]; a null action just closes the window.
  const POPUPS = [
    { title: "Congratulations!!!", art: "🎉", head: "You are the 1,000,000th voter!", text: "Click CLAIM to receive your free ballot-stuffing starter kit.", buttons: [["CLAIM NOW", "claim"], ["No thanks, I hate free stuff", null]] },
    { casino: true },
    { title: "Windows Defender (totally real)", art: "🛡️", head: "3 viruses found!", text: "backdoor.exe · votestealer.dll · trust_me_bro.sys", buttons: [["Remove", "scan"], ["Ignore (recommended)", null]] },
    { title: "Hot candidates near you", art: "💘", head: "4 candidates in your district want to meet your ballot", text: "They are only 2 km away and every one of them promises lower taxes.", buttons: [["Show me", "hot"], ["I'm married to democracy", null]] },
    { title: "Low memory", art: "💾", head: "Your ballot is using 98% of RAM", text: "Download more RAM to keep voting smoothly.", buttons: [["Download 16 GB", "ram"], ["Download 64 GB", "ram"]] },
    { title: "System status", art: "🐶☕🔥", head: "This is fine.", text: "The audit log verifies. The server is up. Everything is fine. Everything is fine.", buttons: [["OK", null], ["OK but louder", "fine"]] },
    { title: "Message from the Hop-Kings Syndicate", art: "🐔👑", head: "All your votes are belong to us", text: "Thank you for choosing Zero Trust E-Voting. We trust zero of you too.", buttons: [["Accept fate", null], ["Press F", "f"]] },
    { title: "Market alert", art: "📈", head: "Stonks", text: "Vote futures are up 420.69% today. Sell your ballot before the tally!", buttons: [["BUY", "stonks"], ["HODL", "stonks"]] },
    { title: "Breaking news", art: "🩺", head: "Doctors hate him!", text: "Local admin finds one weird trick to tally before the polls close. District Officials HATE it.", buttons: [["Learn the trick", "trick"], ["Close", null]] },
    { title: "wow", art: "🐕", head: "such vote. very trust.", text: "much audit · so HMAC · wow · amaze", buttons: [["wow", null]] },
  ];

  const BANNERS = [
    { casino: true },
    { kind: "virus", art: "⚠️", head: "Your PC has (3) viruses!", text: "Your ballot may be infected. Scan now, free of charge.", cta: "SCAN NOW", act: "scan" },
    { casino: true },
    { kind: "tabloid", art: "😱", head: "You won't BELIEVE what this District Official did next", text: "Number 7 will shock your audit log.", cta: "READ MORE", act: "trick" },
    { kind: "free", art: "🎁", head: "FREE VOTES · no survey required*", text: "*survey required", cta: "CLAIM", act: "claim" },
    { casino: true },
    { kind: "stonks", art: "🚀", head: "VoteCoin to the moon", text: "1 ballot = 0.0042 HopCoin. Not financial advice. Not even advice.", cta: "BUY THE DIP", act: "stonks" },
    { kind: "ram", art: "💾", head: "Download more RAM", text: "Voters with more RAM pick 37% better candidates.*  *source: trust me bro", cta: "DOWNLOAD", act: "ram" },
  ];

  const SMALL_ADS = [
    { kind: "hot", art: "💘", head: "Hot candidates in your district", cta: "Meet them", act: "hot" },
    { kind: "ram", art: "💾", head: "Download more RAM", cta: "Download", act: "ram" },
    { kind: "virus", art: "🦠", head: "3 viruses found", cta: "Scan", act: "scan" },
    { kind: "free", art: "🗳️", head: "Win a FREE extra vote*", fine: "*one per position. that's the rule.", cta: "Enter", act: "claim" },
    { kind: "stonks", art: "📈", head: "Stonks: VoteCoin +420%", cta: "Buy", act: "stonks" },
    { kind: "tabloid", art: "👵", head: "Local grandma hacks election with 1 weird trick", cta: "See how", act: "trick" },
  ];

  const TOASTS = {
    claim: "🎁 Claimed! Your kit ships right after the tally. (It doesn't.)",
    hot: "💘 They're all still in Draft. Ask a District Official to open them.",
    fine: "THIS. IS. FINE. 🔥🔥🔥",
    f: "🙏 F. Respects paid.",
    stonks: "📉 Market closed. The only thing that went up was the audit log.",
    trick: "🤫 The trick: there is no trick. Tally only works after Close. (For now.)",
    closedAd: "Ad closed. Here's another one 🙂",
    calmOn: "🧯 Calm mode on. The hackers are taking a nap.",
  };

  const SYMBOLS = ["🍒", "7", "💎", "🔔", "⭐", "🍇"];

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const root = document.documentElement;
  const timers = [];
  let lastBanner = -1;
  let toastBox = null;

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (name === "text") node.textContent = String(value);
      else if (name === "class") node.className = value;
      else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
      else node.setAttribute(name, String(value));
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  const pick = (list) => list[Math.floor(Math.random() * list.length)];
  const between = (low, high) => low + Math.random() * (high - low);

  function calm() {
    return root.classList.contains("calm");
  }

  function remembered(key) {
    try {
      return sessionStorage.getItem(key);
    } catch {
      return null;
    }
  }

  function memorise(key, value) {
    try {
      if (value === null) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key, value);
    } catch {
      // Private windows can refuse storage; the setting then lasts until reload.
    }
  }

  // Pop-ups wait while someone is typing or a real confirmation is open.
  // (They never take the keyboard focus, so typing carries on regardless.)
  let lastKey = -Infinity;
  document.addEventListener("keydown", () => { lastKey = performance.now(); }, true);

  function busy() {
    const typing = performance.now() - lastKey < 3000;
    return calm() || document.hidden || typing || document.querySelector("dialog[open]") !== null || document.querySelector(".splash") !== null;
  }

  // Repeats `work` at a random interval; it runs only when not busy.
  function every(lowSeconds, highSeconds, work, firstDelay) {
    const schedule = (delay) => {
      timers.push(setTimeout(() => {
        if (!busy()) work();
        schedule(between(lowSeconds, highSeconds) * 1000);
      }, delay));
    };
    schedule(firstDelay ?? between(lowSeconds, highSeconds) * 1000);
  }

  function toast(text) {
    if (!toastBox) {
      toastBox = el("div", { class: "toasts", role: "status", "aria-live": "polite" });
      document.body.append(toastBox);
    }
    const note = el("div", { class: "chaos-toast", text });
    toastBox.append(note);
    setTimeout(() => note.remove(), 4200);
  }

  // -------------------------------------------------------------------------
  // Pieces of the casino ad
  // -------------------------------------------------------------------------

  function rooster() {
    return el("img", { class: "hk-logo", src: "/hopkings.svg", alt: "", width: 76, height: 76 });
  }

  function casinoName() {
    return el("div", { class: "hk-name" },
      el("b", { text: "J" }), "ONS ", el("b", { text: "H" }), "OP-KINGS ", el("b", { text: "U" }), "TOPIA CASINO");
  }

  function spinningReels() {
    return el("div", { class: "reels", "aria-hidden": "true" }, [0, 1, 2].map((offset) => {
      const order = SYMBOLS.slice(offset).concat(SYMBOLS.slice(0, offset));
      return el("div", { class: "reel" }, el("div", { class: "reel-strip" }, [...order, ...order].map((s) => el("span", { text: s }))));
    }));
  }

  // -------------------------------------------------------------------------
  // Pop-up windows
  // -------------------------------------------------------------------------

  function openWindows() {
    return document.querySelectorAll(".xp").length;
  }

  function place(win) {
    const width = win.offsetWidth;
    const height = win.offsetHeight;
    const left = between(8, Math.max(8, window.innerWidth - width - 8));
    const top = between(40, Math.max(40, window.innerHeight - height - 8));
    win.style.left = `${Math.round(left)}px`;
    win.style.top = `${Math.round(top)}px`;
  }

  function draggable(win, handle) {
    handle.addEventListener("pointerdown", (event) => {
      if (event.target.closest("button")) return;
      const startX = event.clientX - win.offsetLeft;
      const startY = event.clientY - win.offsetTop;
      handle.setPointerCapture(event.pointerId);
      const move = (e) => {
        const x = Math.min(Math.max(e.clientX - startX, 0), window.innerWidth - 60);
        const y = Math.min(Math.max(e.clientY - startY, 0), window.innerHeight - 30);
        win.style.left = `${x}px`;
        win.style.top = `${y}px`;
      };
      const stop = () => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", stop);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", stop);
    });
  }

  // Returns the window; body is a list of nodes.
  function windowed({ title, body, casino = false }) {
    let dodged = Math.random() > 0.3; // About one window in three dodges the first click on ✕.
    const close = () => win.remove();
    const x = el("button", { class: "xp-x", type: "button", "aria-label": "Close", text: "✕" });
    x.addEventListener("click", () => {
      if (!dodged) {
        dodged = true;
        place(win);
        bar.append(el("span", { class: "xp-nope", text: " nope 😜" }));
        return;
      }
      close();
    });
    const bar = el("div", { class: "xp-title" }, el("span", { text: title }), x);
    const win = el("div", { class: casino ? "xp hk" : "xp", role: "dialog", "aria-label": title },
      bar, el("div", { class: "xp-body" }, body));
    win.close = close;
    win.style.visibility = "hidden";
    document.body.append(win);
    place(win);
    win.style.visibility = "";
    draggable(win, bar);
    return win;
  }

  function act(action, from) {
    if (from) from.close();
    if (action === "slot") slotMachine();
    else if (action === "scan") virusScan();
    else if (action === "ram") downloadRam();
    else if (TOASTS[action]) toast(TOASTS[action]);
  }

  function buttons(list, win) {
    return el("div", { class: "xp-actions" }, list.map(([label, action], index) => el("button", {
      class: index === 0 ? "xp-btn main" : "xp-btn",
      type: "button",
      text: label,
      onclick: () => (action ? act(action, win()) : win().close()),
    })));
  }

  function casinoPopup() {
    let win = null;
    win = windowed({
      title: "Jons Hop-Kings Utopia Casino 🎰",
      casino: true,
      body: [
        rooster(),
        casinoName(),
        el("div", { class: "hk-zh", text: "约翰斯·豪扑金斯 皇家娱乐城" }),
        el("div", { class: "xp-head", text: "Why vote when you can BET?" }),
        el("div", { text: "Your ballot is worth 500 free credits. 首充送 888%*" }),
        buttons([["🎰 SPIN NOW", "slot"], ["Later", null]], () => win),
        el("div", { class: "xp-fine", text: "*The bonus is imaginary. RTP 92.32%. A course project, not a casino. No real money." }),
      ],
    });
  }

  function popup(spec) {
    if (spec.casino) {
      casinoPopup();
      return;
    }
    let win = null;
    win = windowed({
      title: spec.title,
      body: [
        el("div", { class: "xp-art", "aria-hidden": "true", text: spec.art }),
        el("div", { class: "xp-head", text: spec.head }),
        el("div", { text: spec.text }),
        buttons(spec.buttons, () => win),
      ],
    });
  }

  function slotMachine() {
    let ballots = 3;
    const reels = [0, 1, 2].map(() => el("b", { text: pick(SYMBOLS) }));
    const note = el("div", { class: "slot-note", text: "1 spin = 1 ballot. You have 3 ballots." });
    const spin = el("button", { class: "xp-btn main", type: "button", text: "SPIN" });
    const actions = el("div", { class: "xp-actions" }, spin);
    const win = windowed({
      title: "Bet your ballot 🎰",
      casino: true,
      body: [rooster(), el("div", { class: "slot", "aria-live": "polite" }, reels), note, actions],
    });
    actions.append(el("button", { class: "xp-btn", type: "button", text: "Cash out", onclick: () => win.close() }));

    spin.addEventListener("click", () => {
      spin.disabled = true;
      ballots -= 1;
      // The house always wins: never three of a kind.
      const same = pick(SYMBOLS);
      const other = pick(SYMBOLS.filter((s) => s !== same));
      const nearMiss = Math.random() < 0.7;
      const result = nearMiss ? [same, same, other] : [pick(SYMBOLS), other, same];
      reels.forEach((reel, index) => {
        const cycle = setInterval(() => { reel.textContent = pick(SYMBOLS); }, 70);
        setTimeout(() => {
          clearInterval(cycle);
          reel.textContent = result[index];
          if (index < 2) return;
          note.textContent = nearMiss
            ? `So close! The house wins (by exactly 7.68%). Ballots left: ${ballots}.`
            : `Nothing. Like your candidate's polling numbers. Ballots left: ${ballots}.`;
          if (ballots > 0) {
            spin.disabled = false;
          } else {
            note.textContent = "Out of ballots! Keep losing at the real casino:";
            spin.remove();
            note.after(el("a", { href: CASINO_URL, target: "_blank", rel: "noopener noreferrer", text: "127.0.0.1:8888 ↗" }),
              el("div", { class: "xp-fine", text: "(Only if the casino is running: slotmachine --web.)" }));
          }
        }, 700 + index * 350);
      });
    });
  }

  function progressWindow({ title, steps, finalText, finalButtons, stopAt = 100 }) {
    const bar = el("i");
    const line = el("div", { class: "scan-line", text: steps[0] });
    const win = windowed({ title, body: [el("div", { class: "progress" }, bar), line] });
    let percent = 0;
    const tick = setInterval(() => {
      if (!win.isConnected) {
        clearInterval(tick);
        return;
      }
      percent = Math.min(stopAt, percent + between(3, 9));
      bar.style.setProperty("--p", `${percent}%`);
      line.textContent = steps[Math.min(steps.length - 1, Math.floor((percent / 100) * steps.length))];
      if (percent >= stopAt) {
        clearInterval(tick);
        line.textContent = finalText;
        line.after(buttons(finalButtons, () => win));
      }
    }, 160);
  }

  function virusScan() {
    progressWindow({
      title: "Windows Defender (totally real)",
      steps: [
        "Scanning C:\\evote-data\\evote.db ...",
        "Scanning democracy.dll ...",
        "Scanning audit.key ... tastes like HMAC",
        "Scanning evote.db.ballot-key ...",
        "Scanning your browser history 👀 ...",
        "Scanning backdoor.exe ...",
      ],
      finalText: "1 threat found: backdoor.exe. Status: working as intended ✅",
      finalButtons: [["Keep it", null], ["Keep it anyway", null]],
    });
  }

  function downloadRam() {
    progressWindow({
      title: "Downloading RAM",
      steps: ["Connecting to ram-store.hopkings ...", "Downloading 16 GB of RAM ...", "Installing RAM into your browser ..."],
      finalText: "Downloading RAM ... 99% (time left: about one semester)",
      finalButtons: [["Wait forever", null], ["Cancel (it won't)", null]],
      stopAt: 99,
    });
  }

  // -------------------------------------------------------------------------
  // Ads in and beside the page
  // -------------------------------------------------------------------------

  function adTag(onClose) {
    return el("div", { class: "ad-tag", title: "Why this ad? Because you voted." },
      "Ad ⓘ",
      el("button", { class: "ad-x", type: "button", "aria-label": "Close ad", text: "✕", onclick: onClose }));
  }

  function cta(label, action) {
    return el("button", { class: "ad-cta", type: "button", text: label, onclick: () => act(action) });
  }

  function banner() {
    let index;
    do index = Math.floor(Math.random() * BANNERS.length); while (index === lastBanner && BANNERS.length > 1);
    lastBanner = index;
    const spec = BANNERS[index];
    const swap = () => {
      const next = banner();
      node.replaceWith(next);
      if (!remembered("evote-ad-closed")) {
        memorise("evote-ad-closed", "1");
        toast(TOASTS.closedAd);
      }
    };
    let node;
    if (spec.casino) {
      node = el("aside", { class: "ad ad-banner hk", "aria-label": "Advertisement" },
        adTag(swap),
        rooster(),
        el("div", { class: "ad-copy" },
          casinoName(),
          el("div", { class: "hk-zh", text: "约翰斯·豪扑金斯 皇家娱乐城 · 首充送 888%*" }),
          el("div", { class: "ad-fine", text: "Where your GPA and your vote go down together. *Imaginary bonus, course project, no real money." })),
        spinningReels(),
        cta("BET YOUR BALLOT ▶", "slot"));
    } else {
      node = el("aside", { class: `ad ad-banner ${spec.kind}`, "aria-label": "Advertisement" },
        adTag(swap),
        el("div", { class: "ad-art", "aria-hidden": "true", text: spec.art }),
        el("div", { class: "ad-copy" },
          el("div", { class: "ad-head", text: spec.head }),
          el("div", { class: "ad-text", text: spec.text })),
        cta(spec.cta, spec.act));
    }
    return node;
  }

  // app.js redraws <main> on every screen; put one banner back each time.
  function keepBanner() {
    const main = document.getElementById("main");
    const place = () => {
      if (main.querySelector(":scope > .ad-banner") || !main.firstElementChild || main.querySelector("noscript") === main.firstElementChild) return;
      const heading = main.querySelector(":scope > h1");
      if (heading) heading.after(banner());
      else main.append(banner());
    };
    new MutationObserver(place).observe(main, { childList: true });
    place();
  }

  function skyscraper() {
    return el("div", { class: "ad ad-sky hk" },
      adTag(() => toast("Nice try. The casino is too big to close. 🐔")),
      rooster(),
      casinoName(),
      el("div", { class: "hk-zh", text: "约翰斯·豪扑金斯\n皇家娱乐城" }),
      spinningReels(),
      el("div", { class: "hk-promo blink", text: "首充送 888%*" }),
      el("div", { text: "RTP 92.32%, guaranteed" }),
      el("div", { class: "ad-text", text: "Why vote when you can bet?" }),
      cta("SPIN NOW ▶", "slot"),
      el("div", { class: "ad-fine", text: "*Imaginary bonus. A course project, not a casino. No real money." }));
  }

  function smallAd(spec) {
    const node = el("div", { class: `ad ad-small ${spec.kind}` },
      adTag(() => node.replaceWith(smallAd(pick(SMALL_ADS.filter((s) => s !== spec))))),
      el("div", { class: "ad-art", "aria-hidden": "true", text: spec.art }),
      el("div", { class: "ad-head", text: spec.head }),
      spec.fine ? el("div", { class: "ad-fine", text: spec.fine }) : null,
      cta(spec.cta, spec.act));
    return node;
  }

  function buildSides() {
    document.getElementById("sky-left").append(skyscraper());
    const shuffled = [...SMALL_ADS].sort(() => Math.random() - 0.5);
    document.getElementById("sky-right").append(...shuffled.slice(0, 3).map(smallAd));
  }

  function buildStrip() {
    const items = STRIP.map((text) => el("span", { text }));
    // Twice, so the marquee loops without a gap.
    document.getElementById("pwned-track").append(...items, ...items.map((item) => item.cloneNode(true)));
  }

  function buildFooter() {
    const digits = el("span");
    let visitors = 13370 + Math.floor(Math.random() * 30);
    const showVisitors = () => digits.replaceChildren(...String(visitors).padStart(7, "0").split("").map((d) => el("b", { text: d })));
    showVisitors();
    setInterval(() => {
      if (!calm() && Math.random() < 0.5) {
        visitors += 1;
        showVisitors();
      }
    }, 4000);

    const mined = el("span", { text: "0.00000" });
    let coins = 0;
    setInterval(() => {
      if (calm()) return;
      coins += 0.00001 + Math.random() * 0.00002;
      mined.textContent = coins.toFixed(5);
    }, 1000);

    const toggle = el("button", { class: "calm-toggle", type: "button" });
    const label = () => { toggle.textContent = calm() ? "🔥 Bring back the chaos" : "🧯 Calm mode"; };
    toggle.addEventListener("click", () => {
      const on = !calm();
      root.classList.toggle("calm", on);
      memorise("evote-calm", on ? "1" : null);
      document.querySelectorAll(".xp").forEach((win) => win.remove());
      document.title = TITLES[0];
      label();
      if (on) setTimeout(() => toast(TOASTS.calmOn), 0);
    });
    label();

    document.getElementById("retro").append(
      el("span", { class: "chaos", text: "Best viewed in Netscape Navigator 4.0 at 800×600" }),
      el("span", { class: "construction chaos", text: "🚧 UNDER CONSTRUCTION SINCE 1999 🚧" }),
      el("span", { class: "counter chaos" }, "You are visitor No. ", digits),
      el("span", { class: "chaos" }, "⛏ HopCoin mined: ", mined, " HPK (your CPU is fine, probably)"),
      toggle);
  }

  // -------------------------------------------------------------------------
  // Things that happen by themselves
  // -------------------------------------------------------------------------

  function splash(done) {
    if (remembered("evote-splash") || calm()) {
      done();
      return;
    }
    memorise("evote-splash", "1");
    const text = el("pre");
    const screen = el("div", { class: "splash", role: "presentation" }, text, el("div", { class: "splash-skip", text: "click to skip" }));
    let finished = false;
    const onKey = (event) => { if (event.key === "Escape") finish(); };
    const finish = () => {
      if (finished) return;
      finished = true;
      document.removeEventListener("keydown", onKey);
      screen.classList.add("bye");
      setTimeout(() => {
        screen.remove();
        done();
      }, 350);
    };
    screen.addEventListener("click", finish);
    document.addEventListener("keydown", onKey);
    document.body.append(screen);
    let line = 0;
    const next = () => {
      if (finished) return;
      if (line < SPLASH.length) {
        const [words, kind] = SPLASH[line];
        text.append(kind ? el("span", { class: kind, text: words }) : words, "\n");
        line += 1;
        setTimeout(next, reduceMotion ? 120 : 330);
      } else {
        text.append(el("span", { class: "granted", text: "ACCESS GRANTED" }));
        setTimeout(finish, 900);
      }
    };
    next();
  }

  function flashAlert() {
    const bar = el("div", { class: "alert-flash chaos", role: "alert" }, el("span", { class: "blink", text: pick(ALERTS) }));
    document.body.append(bar);
    requestAnimationFrame(() => requestAnimationFrame(() => bar.classList.add("show")));
    setTimeout(() => {
      bar.classList.remove("show");
      setTimeout(() => bar.remove(), 400);
    }, 4000);
  }

  function glitch() {
    if (reduceMotion) return;
    root.classList.add("glitching");
    setTimeout(() => root.classList.remove("glitching"), 460);
  }

  function titleFlicker() {
    let index = 0;
    setInterval(() => {
      if (calm()) return;
      index = (index + 1) % TITLES.length;
      document.title = TITLES[index];
    }, 2500);
  }

  function cursorTrail() {
    if (reduceMotion) return;
    let last = 0;
    document.addEventListener("pointermove", (event) => {
      const now = performance.now();
      if (calm() || event.pointerType !== "mouse" || now - last < 70 || document.querySelectorAll(".trail").length > 14) return;
      last = now;
      const bit = el("span", { class: "trail", "aria-hidden": "true", text: pick(SYMBOLS) });
      bit.style.left = `${event.clientX + 8}px`;
      bit.style.top = `${event.clientY + 8}px`;
      bit.style.setProperty("--dx", `${Math.round(between(-20, 20))}px`);
      bit.style.setProperty("--rot", `${Math.round(between(-90, 90))}deg`);
      document.body.append(bit);
      setTimeout(() => bit.remove(), 820);
    });
  }

  function matrixRain() {
    const canvas = document.getElementById("matrix");
    if (reduceMotion || !canvas.getContext) return;
    const context = canvas.getContext("2d");
    const glyphs = "01VOTEHACK$#@%&<>/\\{}=+".split("");
    const size = 16;
    let drops = [];
    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
      drops = Array.from({ length: Math.ceil(canvas.width / size) }, () => Math.floor(Math.random() * -60));
    };
    resize();
    window.addEventListener("resize", resize);
    setInterval(() => {
      if (calm() || document.hidden) return;
      context.globalCompositeOperation = "destination-out";
      context.fillStyle = "rgba(0, 0, 0, 0.12)";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.globalCompositeOperation = "source-over";
      context.fillStyle = "#39ff14";
      context.font = `${size}px Consolas, monospace`;
      drops.forEach((row, column) => {
        if (row >= 0) context.fillText(pick(glyphs), column * size, row * size);
        drops[column] = row * size > canvas.height && Math.random() > 0.975 ? 0 : row + 1;
      });
    }, 75);
  }

  // -------------------------------------------------------------------------
  // Start
  // -------------------------------------------------------------------------

  if (remembered("evote-calm")) root.classList.add("calm");
  buildStrip();
  buildSides();
  buildFooter();
  keepBanner();
  titleFlicker();
  cursorTrail();
  matrixRain();
  splash(() => {
    // Pop-ups never stack up: at most two at once.
    every(18, 32, () => { if (openWindows() < 2) popup(pick(POPUPS)); }, 4000);
    every(35, 55, flashAlert, 12000);
    every(15, 30, glitch);
  });
})();
