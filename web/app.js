(() => {
  "use strict";

  const SAVED_KEY = "nammacrave.saved.v1";
  const LAST_KEY = "nammacrave.last.v1";

  const els = {
    neighbourhood: document.getElementById("neighbourhood-select"),
    subtitle: document.getElementById("neighbourhood-subtitle"),
    moodForm: document.getElementById("mood-form"),
    moodInput: document.getElementById("mood-input"),
    budgetChoices: document.getElementById("budget-choices"),
    rating: document.getElementById("rating-range"),
    ratingValue: document.getElementById("rating-value"),
    cuisineSearch: document.getElementById("cuisine-search"),
    cuisineChoices: document.getElementById("cuisine-choices"),
    cuisineMore: document.getElementById("cuisine-more"),
    mindViewport: document.getElementById("mind-viewport"),
    mindPrev: document.getElementById("mind-prev"),
    mindNext: document.getElementById("mind-next"),
    resultsSection: document.getElementById("results-section"),
    shortlistSummary: document.getElementById("shortlist-summary"),
    topCount: document.getElementById("top-count"),
    statusChips: document.getElementById("status-chips"),
    aiSummary: document.getElementById("ai-summary"),
    rankedList: document.getElementById("ranked-list"),
    bootError: document.getElementById("boot-error"),
    idleHint: document.getElementById("idle-hint"),
    shortlistList: document.getElementById("shortlist-list"),
    shortlistEmpty: document.getElementById("shortlist-empty"),
    savedList: document.getElementById("saved-list"),
    savedEmpty: document.getElementById("saved-empty"),
  };

  const state = {
    options: null,
    budget: "",
    cuisine: "",
    catalogCount: 0,
    activeMood: "lively evening, buzzing spot, good for going out",
    lastCards: [],
    saved: loadSaved(),
    requestedLocation: "",
  };

  function motionOk() {
    return window.gsap && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function puffSteam() {
    document.querySelectorAll(".tawa-steam .wisp").forEach((wisp, index) => {
      gsap.fromTo(wisp, { y: 8, opacity: 0 }, {
        keyframes: [
          { y: 0, opacity: 0.95, duration: 0.2 },
          { y: -28, opacity: 0, duration: 0.75 },
        ],
        delay: index * 0.07,
        ease: "sine.out",
      });
    });
  }

  function playStall() {
    if (!motionOk() || !document.querySelector(".dosa-rig")) return;

    const cook = gsap.timeline({ repeat: -1, repeatDelay: 0.25 });
    cook
      .set(".dosa-rig", { x: 0, scale: 0.16, opacity: 0, transformOrigin: "50% 55%" })
      .set(".chili", { x: -28, y: 10, rotation: -32, opacity: 0, transformOrigin: "50% 70%" })
      .to(".chili", { x: 0, y: 0, rotation: 10, opacity: 1, duration: 0.5, ease: "back.out(1.8)" })
      .to(".dosa-rig", { scale: 1, opacity: 1, duration: 0.6, ease: "power2.out" }, "-=0.28")
      .to(".heat", { opacity: 0.62, duration: 0.35 }, "<")
      .to(".dosa-rig", { duration: 0.45 })
      .to(".dosa-rig", { scaleY: 0.12, duration: 0.14, ease: "power2.in" })
      .to(".dosa-rig", { scaleY: 1, duration: 0.22, ease: "back.out(2.4)" })
      .add(puffSteam)
      .to(".chili", { rotation: -8, duration: 0.22, yoyo: true, repeat: 1, ease: "sine.inOut" }, "<")
      .to(".dosa-rig", { duration: 0.7 })
      .to(".dosa-rig", { scale: 0.2, opacity: 0, duration: 0.28, ease: "power2.in" })
      .to(".heat", { opacity: 0.22, duration: 0.35 }, "<")
      .to(".chili", { y: -14, rotation: 24, opacity: 0, duration: 0.28 }, "<");

    gsap.to(".coffee", {
      rotation: 7,
      transformOrigin: "50% 100%",
      yoyo: true,
      repeat: -1,
      duration: 1.05,
      ease: "sine.inOut",
    });

    document.querySelectorAll(".coffee-wisp").forEach((wisp, index) => {
      gsap.timeline({ repeat: -1, delay: index * 0.45 })
        .set(wisp, { y: 6, opacity: 0 })
        .to(wisp, { y: -1, opacity: 0.9, duration: 0.35, ease: "sine.out" })
        .to(wisp, { y: -18, opacity: 0, duration: 0.85, ease: "sine.in" });
    });
  }

  function flareStall() {
    if (!motionOk()) return;
    gsap.fromTo(".stage", { filter: "brightness(1.45)" }, {
      filter: "brightness(1)",
      duration: 0.45,
      ease: "power2.out",
    });
  }

  function loadSaved() {
    try {
      const raw = localStorage.getItem(SAVED_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function persistSaved() {
    localStorage.setItem(SAVED_KEY, JSON.stringify(state.saved));
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function costLine(card) {
    if (typeof card.cost_for_two === "number") {
      return `₹${card.cost_for_two.toLocaleString("en-IN")} for two`;
    }
    return card.cost_label || "Cost n/a";
  }

  function placeLine(card, { listingNote = false } = {}) {
    const bits = [];
    if (card.location) bits.push(card.location);
    if (listingNote && listedElsewhere(card)) {
      bits.push(`Also listed in ${state.requestedLocation}`);
    }
    bits.push(costLine(card));
    return bits.join(" · ");
  }

  function listedElsewhere(card) {
    const selected = (state.requestedLocation || "").trim().toLowerCase();
    const loc = String(card.location || "").trim().toLowerCase();
    if (!selected || !loc) return false;
    return loc !== selected && !loc.startsWith(`${selected} `);
  }

  function ratingLine(card) {
    if (typeof card.rating !== "number") return "Rating unavailable";
    const score = `${card.rating.toFixed(1)} / 5`;
    const votes = Number(card.votes) || 0;
    if (!votes) return score;
    return `${score} from ${votes.toLocaleString("en-IN")} votes`;
  }

  function isSaved(id) {
    return state.saved.some((item) => item.id === id);
  }

  function composeNotes() {
    const typed = (els.moodInput.value || "").trim();
    const preset = state.activeMood || "";
    const parts = [];
    if (typed) parts.push(typed);
    if (preset && !typed.toLowerCase().includes(preset.slice(0, 12).toLowerCase())) {
      parts.push(preset);
    }
    return parts.join(" · ").slice(0, 280);
  }

  function setChipSelected(chip) {
    document.querySelectorAll(".mood-chip").forEach((node) => {
      const on = node === chip;
      node.setAttribute("aria-pressed", on ? "true" : "false");
      node.classList.toggle("is-on", on);
    });
    state.activeMood = chip.getAttribute("data-mood") || "";
  }

  function showPanel(name) {
    document.querySelectorAll(".panel").forEach((panel) => {
      panel.classList.toggle("is-active", panel.dataset.panel === name);
    });
    document.querySelectorAll(".nav-link").forEach((link) => {
      const active = link.dataset.nav === name;
      link.classList.toggle("is-active", active);
      link.setAttribute("aria-selected", active ? "true" : "false");
    });
    if (name === "shortlist") renderShortlistPanel();
    if (name === "saved") renderSavedPanel();
  }

  function cardHtml(card, { showSave = true, listingNote = false } = {}) {
    const rank = Number(card.rank) || 1;
    const name = escapeHtml(card.name);
    const title = card.url
      ? `<a href="${escapeHtml(card.url)}" target="_blank" rel="noopener noreferrer">${name}</a>`
      : name;
    const saved = isSaved(card.id);
    const saveLabel = saved ? "Remove from saved" : "Save restaurant";
    const saveText = saved ? "Saved" : "Save";
    const saveBtn = showSave
      ? `<button type="button" class="save-btn" data-id="${escapeHtml(card.id)}" aria-label="${saveLabel}" aria-pressed="${saved}">${saveText}</button>`
      : "";
    const cuisine = card.cuisines
      ? `<p class="spot-cuisine">${escapeHtml(card.cuisines)}</p>`
      : "";
    const explanation = String(card.explanation || "");
    const catalogFill = explanation.startsWith("Included from the catalog ranking");
    const why = explanation
      ? `<p class="spot-why">${catalogFill ? "" : `<span class="spot-label">Why it fits. </span>`}${escapeHtml(explanation)}</p>`
      : "";

    return `
<article class="spot" data-card-id="${escapeHtml(card.id)}">
  <div class="spot-key">
    <span class="spot-rank">${rank}</span>
    <div>
      <h3>${title}</h3>
      ${cuisine}
    </div>
    <p class="spot-rating">${escapeHtml(ratingLine(card))}</p>
  </div>
  <p class="spot-place">${escapeHtml(placeLine(card, { listingNote }))}</p>
  ${why}
  ${saveBtn}
</article>`;
  }

  function bindSaveButtons(root) {
    root.querySelectorAll(".save-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-id");
        const card =
          state.lastCards.find((item) => item.id === id) ||
          state.saved.find((item) => item.id === id);
        if (!card) return;
        if (isSaved(id)) {
          state.saved = state.saved.filter((item) => item.id !== id);
        } else {
          state.saved = [card, ...state.saved.filter((item) => item.id !== id)];
        }
        persistSaved();
        renderResults(state.lastCards, { keepSummary: true });
        renderShortlistPanel();
        renderSavedPanel();
      });
    });
  }

  function renderResults(cards, { summary, relaxations, usedFallback, moodLabel, keepSummary, area } = {}) {
    state.lastCards = cards || [];
    try {
      localStorage.setItem(
        LAST_KEY,
        JSON.stringify({
          cards: state.lastCards,
          summary: summary ?? els.aiSummary.textContent,
          location: state.requestedLocation || els.neighbourhood.value,
        }),
      );
    } catch {
      /* ignore quota */
    }

    els.idleHint.hidden = true;
    els.resultsSection.hidden = false;

    const count = state.lastCards.length;
    const place = area || state.requestedLocation || els.neighbourhood.value || "Bangalore";
    const mood = moodLabel || els.moodInput.value.trim() || "your mood";
    if (!keepSummary) {
      els.shortlistSummary.textContent = `Ranked ${count} fit${count === 1 ? "" : "s"} in ${place} for "${mood}"`;
      els.topCount.textContent = count ? `${count} shown` : "None shown";
    }

    if (!keepSummary) {
      const chips = [];
      (relaxations || []).forEach((note) => {
        chips.push(`<p class="note">${escapeHtml(note)}</p>`);
      });
      if (usedFallback) {
        chips.push(
          `<p class="note is-fallback">Catalog ranking. The language model was unavailable.</p>`,
        );
      }
      els.statusChips.innerHTML = chips.join("");

      if (summary) {
        els.aiSummary.hidden = false;
        els.aiSummary.textContent = summary;
      } else {
        els.aiSummary.hidden = true;
        els.aiSummary.textContent = "";
      }
    }

    if (!count) {
      els.rankedList.innerHTML =
        `<p class="quiet">No restaurants matched these filters.</p>`;
      return;
    }

    els.rankedList.innerHTML = state.lastCards.map((card) => cardHtml(card, { listingNote: true })).join("");
    bindSaveButtons(els.rankedList);
    if (!keepSummary && motionOk()) {
      gsap.from(els.rankedList.querySelectorAll(".spot"), {
        y: 18,
        opacity: 0,
        duration: 0.42,
        stagger: 0.07,
        ease: "power2.out",
      });
    }
  }

  function renderShortlistPanel() {
    if (!state.lastCards.length) {
      els.shortlistEmpty.hidden = false;
      els.shortlistList.innerHTML = "";
      return;
    }
    els.shortlistEmpty.hidden = true;
    els.shortlistList.innerHTML = state.lastCards.map((card) => cardHtml(card, { listingNote: true })).join("");
    bindSaveButtons(els.shortlistList);
  }

  function renderSavedPanel() {
    if (!state.saved.length) {
      els.savedEmpty.hidden = false;
      els.savedList.innerHTML = "";
      return;
    }
    els.savedEmpty.hidden = true;
    els.savedList.innerHTML = state.saved.map((card) => cardHtml(card)).join("");
    bindSaveButtons(els.savedList);
  }

  function fillOptions(options) {
    state.options = options;
    const locations = options.locations || [];
    els.neighbourhood.innerHTML = locations
      .map((loc) => `<option value="${escapeHtml(loc)}">${escapeHtml(loc)}</option>`)
      .join("");

    const preferred = ["Indiranagar", "Koramangala", "Jayanagar", "Banashankari"];
    const pick = preferred.find((name) => locations.includes(name)) || locations[0] || "";
    if (pick) els.neighbourhood.value = pick;
    updateSubtitle();

    renderBudgetChoices();
    renderCuisineChoices();
  }

  function budgetItems() {
    const bands = (state.options && state.options.budget_bands) || {};
    const labels = bands.labels || {};
    return [
      ["", "Any"],
      ["low", labels.low || "Low"],
      ["medium", labels.medium || "Medium"],
      ["high", labels.high || "High"],
    ];
  }

  function cuisineNames() {
    return ((state.options && state.options.cuisines) || [])
      .map((item) => (typeof item === "string" ? item : item && item.name))
      .filter(Boolean);
  }

  function renderBudgetChoices() {
    els.budgetChoices.innerHTML = budgetItems()
      .map(([value, label]) => {
        const on = state.budget === value;
        return `<button type="button" class="choice${on ? " is-on" : ""}" data-budget="${escapeHtml(value)}" aria-pressed="${on}">${escapeHtml(label)}</button>`;
      })
      .join("");
  }

  const CUISINE_GLYPHS = {
    "North Indian": "🍛",
    Chinese: "🥡",
    "South Indian": "🥘",
    "Fast Food": "🍟",
    Biryani: "🍚",
    Desserts: "🍮",
    Beverages: "🥤",
    Continental: "🍝",
    Cafe: "☕",
    "Street Food": "🌮",
    Bakery: "🥐",
    Italian: "🍕",
    Andhra: "🌶️",
    "Ice Cream": "🍨",
    Pizza: "🍕",
    Burger: "🍔",
    Rolls: "🌯",
    Mughlai: "🍖",
    Seafood: "🦐",
    Kerala: "🥥",
    Juices: "🧃",
    Momos: "🥟",
    Mithai: "🍬",
    Kebab: "🍢",
    Arabian: "🧆",
    American: "🌭",
    Sandwich: "🥪",
    Asian: "🍜",
    Salad: "🥗",
    Thai: "🍲",
    "Healthy Food": "🥦",
    "Finger Food": "🍿",
    BBQ: "🍖",
    Bengali: "🐟",
    Mangalorean: "🦀",
    European: "🥖",
    Mexican: "🌮",
    Hyderabadi: "🍛",
    Tea: "🍵",
    Mediterranean: "🫒",
    Steak: "🥩",
    Tibetan: "🥟",
    Japanese: "🍣",
    Chettinad: "🌶️",
    Rajasthani: "🥘",
    "Charcoal Chicken": "🍗",
    Maharashtrian: "🫓",
    Oriya: "🍲",
    Lebanese: "🥙",
    Vietnamese: "🍜",
    Coffee: "☕",
    "Middle Eastern": "🧆",
    "Modern Indian": "🍛",
    Gujarati: "🫓",
    Korean: "🍱",
    Turkish: "🥙",
    French: "🥐",
    Bihari: "🍛",
    Malaysian: "🍜",
    Kashmiri: "🍵",
    Goan: "🍤",
    Indonesian: "🍛",
    Afghan: "🫓",
    Lucknowi: "🍖",
    Nepalese: "🥟",
    Konkan: "🐟",
    "North Eastern": "🍲",
    "Roast Chicken": "🍗",
    Wraps: "🌯",
    "Tex-Mex": "🌮",
    Spanish: "🥘",
    Sushi: "🍣",
    "Bar Food": "🍻",
    Burmese: "🍜",
    Singaporean: "🍜",
    Awadhi: "🍖",
    "Drinks Only": "🍹",
    Assamese: "🍵",
    Greek: "🥙",
    Grill: "🔥",
  };

  const PLATE_COLORS = ["#f6d7b0", "#f4c7a2", "#f8e3c4", "#e8c9a4", "#f7d4c6", "#edd4b0", "#f3c9a4", "#f6e0c2", "#f2d2ae", "#e7d0b4"];

  const mind = {
    offset: 0,
    paused: false,
    holdUntil: 0,
    raf: 0,
    tween: null,
    suppressClick: false,
  };

  function plateColor(name) {
    let hash = 0;
    for (let i = 0; i < name.length; i += 1) hash = (hash + name.charCodeAt(i) * (i + 3)) % PLATE_COLORS.length;
    return PLATE_COLORS[hash];
  }

  function mindTile(value, label, on) {
    const glyph = value ? (CUISINE_GLYPHS[label] || "🍽️") : "✨";
    const plate = value ? plateColor(label) : "#f8e7a8";
    return `<button type="button" class="mind-item${on ? " is-on" : ""}" role="option" data-cuisine="${escapeHtml(value)}" aria-selected="${on}" aria-pressed="${on}"><span class="mind-plate" style="--plate:${plate}" aria-hidden="true">${glyph}</span><span class="mind-name">${escapeHtml(label)}</span></button>`;
  }

  function markCuisine(name) {
    state.cuisine = name;
    els.cuisineChoices.querySelectorAll("[data-cuisine]").forEach((button) => {
      const on = (button.getAttribute("data-cuisine") || "") === name;
      button.classList.toggle("is-on", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
      button.setAttribute("aria-selected", on ? "true" : "false");
    });
  }

  function cuisineMatches(name, query) {
    if (!query) return true;
    return name
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .some((word) => word.startsWith(query));
  }

  function renderCuisineChoices() {
    const query = (els.cuisineSearch.value || "").trim().toLowerCase();
    let names = cuisineNames().filter((name) => cuisineMatches(name, query));
    if (state.cuisine && !names.includes(state.cuisine)) {
      names = [state.cuisine, ...names];
    }
    const visible = names.slice(0, query ? 40 : 24);
    const buttons = [
      mindTile("", "Anything", !state.cuisine),
      ...visible.map((name) => mindTile(name, name, state.cuisine === name)),
    ];
    if (!names.length) {
      els.cuisineChoices.innerHTML = `<p class="quiet">No cuisine matches that search.</p>`;
    } else {
      els.cuisineChoices.innerHTML = `<div class="mind-set">${buttons.join("")}</div>`;
      const set = els.cuisineChoices.firstElementChild;
      if (set && els.mindViewport && set.scrollWidth > els.mindViewport.clientWidth + 8) {
        const clone = set.cloneNode(true);
        clone.classList.add("mind-clone");
        clone.setAttribute("aria-hidden", "true");
        clone.querySelectorAll("button").forEach((button) => {
          button.tabIndex = -1;
        });
        els.cuisineChoices.append(clone);
      }
    }
    if (els.cuisineMore) {
      const extra = Math.max(0, names.length - visible.length);
      els.cuisineMore.hidden = extra === 0;
      els.cuisineMore.textContent = extra ? `${extra} more. Search to narrow.` : "";
    }
    mind.offset = 0;
    if (mind.tween) {
      mind.tween.kill();
      mind.tween = null;
    }
    if (els.mindViewport) els.mindViewport.scrollLeft = 0;
  }

  function mindHalf() {
    const set = els.cuisineChoices.querySelector(".mind-set");
    const clone = els.cuisineChoices.querySelector(".mind-clone");
    if (!set || !clone) return 0;
    return set.offsetWidth;
  }

  function wrapMind() {
    const half = mindHalf();
    if (half <= 0) return;
    if (mind.offset >= half) mind.offset -= half;
    if (mind.offset < 0) mind.offset += half;
  }

  function paintMind() {
    if (!els.mindViewport) return;
    wrapMind();
    els.mindViewport.scrollLeft = mind.offset;
  }

  function holdMind(ms) {
    mind.holdUntil = performance.now() + ms;
  }

  function nudgeMind(direction) {
    if (!els.mindViewport) return;
    const distance = Math.max(240, els.mindViewport.clientWidth * 0.72) * direction;
    holdMind(1400);
    const proxy = { v: mind.offset };
    if (mind.tween) mind.tween.kill();
    const apply = (value) => {
      mind.offset = value;
      paintMind();
    };
    if (!window.gsap) {
      apply(mind.offset + distance);
      return;
    }
    mind.tween = gsap.to(proxy, {
      v: mind.offset + distance,
      duration: 0.55,
      ease: "power2.out",
      onUpdate() { apply(proxy.v); },
      onComplete() { mind.tween = null; },
    });
  }

  function playMind() {
    if (!els.mindViewport || mind.raf) return;

    const tick = () => {
      mind.raf = requestAnimationFrame(tick);
      if (document.hidden || !motionOk() || mind.paused || mind.tween || performance.now() < mind.holdUntil) return;
      if (!mindHalf()) return;
      mind.offset += 0.7;
      paintMind();
    };
    mind.raf = requestAnimationFrame(tick);

    const viewport = els.mindViewport;
    viewport.addEventListener("pointerenter", () => { mind.paused = true; });
    viewport.addEventListener("pointerleave", () => {
      if (!viewport.contains(document.activeElement)) mind.paused = false;
    });
    viewport.addEventListener("focusin", () => { mind.paused = true; });
    viewport.addEventListener("focusout", () => {
      setTimeout(() => {
        if (!viewport.contains(document.activeElement)) mind.paused = false;
      }, 0);
    });

    let drag = null;
    viewport.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      drag = { x: event.clientX, moved: false };
      mind.paused = true;
      if (mind.tween) {
        mind.tween.kill();
        mind.tween = null;
      }
    });
    window.addEventListener("pointermove", (event) => {
      if (!drag) return;
      const dx = event.clientX - drag.x;
      if (Math.abs(dx) > 4) drag.moved = true;
      if (!drag.moved) return;
      drag.x = event.clientX;
      mind.offset -= dx;
      paintMind();
    });
    window.addEventListener("pointerup", () => {
      if (!drag) return;
      const moved = drag.moved;
      drag = null;
      if (moved) {
        mind.suppressClick = true;
        setTimeout(() => { mind.suppressClick = false; }, 50);
      }
      holdMind(900);
      if (!viewport.matches(":hover") && !viewport.contains(document.activeElement)) {
        mind.paused = false;
      }
    });

    viewport.addEventListener("wheel", (event) => {
      if (Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
      event.preventDefault();
      mind.offset += event.deltaX;
      paintMind();
      holdMind(1200);
    }, { passive: false });

    els.mindPrev.addEventListener("click", () => nudgeMind(-1));
    els.mindNext.addEventListener("click", () => nudgeMind(1));
  }

  function updateSubtitle() {
    const count = state.catalogCount;
    els.subtitle.textContent = count
      ? `${count.toLocaleString("en-IN")} listings`
      : "Bangalore";
  }

  async function boot() {
    try {
      const health = await fetch("/health").then((r) => r.json());
      if (!health.catalog_loaded) {
        throw new Error(
          "Catalog not loaded. Build it with: python -m app.ingestion.build_catalog",
        );
      }
      state.catalogCount = Number(health.restaurant_count) || 0;
      updateSubtitle();
      const options = await fetch("/api/options").then((r) => {
        if (!r.ok) throw new Error("Could not load neighbourhood options.");
        return r.json();
      });
      fillOptions(options);

      try {
        const last = JSON.parse(localStorage.getItem(LAST_KEY) || "null");
        if (last && Array.isArray(last.cards) && last.cards.length) {
          state.lastCards = last.cards;
        }
      } catch {
        /* ignore */
      }
    } catch (err) {
      els.bootError.hidden = false;
      els.bootError.textContent = err.message || String(err);
      els.idleHint.hidden = true;
    }
  }

  let recommendSeq = 0;

  async function recommend(event) {
    event.preventDefault();
    const seq = ++recommendSeq;
    flareStall();
    const location = els.neighbourhood.value;
    const moodBits = [];
    if (state.cuisine) moodBits.push(state.cuisine);
    moodBits.push(els.moodInput.value.trim() || (state.activeMood || "").split(",")[0]);
    const moodLabel = moodBits.filter(Boolean).join(" · ");
    if (!location) {
      els.bootError.hidden = false;
      els.bootError.textContent = "Choose a neighbourhood first.";
      return;
    }
    state.requestedLocation = location;
    els.bootError.hidden = true;
    els.idleHint.hidden = true;
    els.resultsSection.hidden = false;
    els.shortlistSummary.textContent = `Shortlisting spots in ${location}…`;
    els.topCount.textContent = "…";
    els.statusChips.innerHTML = "";
    els.aiSummary.hidden = true;
    els.aiSummary.textContent = "";
    els.rankedList.innerHTML =
      `<p class="quiet">Finding restaurants in ${escapeHtml(location)}.</p>`;

    const body = {
      location,
      budget: state.budget || null,
      cuisines: state.cuisine ? [state.cuisine] : [],
      min_rating: Number(els.rating.value),
      notes: composeNotes(),
    };
    els.resultsSection.scrollIntoView({ behavior: motionOk() ? "smooth" : "auto", block: "nearest" });

    try {
      const response = await fetch("/api/recommendations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        const message =
          (detail.detail && detail.detail.message) ||
          detail.detail ||
          `Request failed (${response.status})`;
        throw new Error(typeof message === "string" ? message : JSON.stringify(message));
      }
      const result = await response.json();
      if (seq !== recommendSeq) return;
      renderResults(result.recommendations || [], {
        summary: result.summary || "",
        relaxations: result.relaxations || [],
        usedFallback: Boolean(result.used_fallback),
        moodLabel,
        area: location,
      });
      showPanel("discover");
    } catch (err) {
      if (seq !== recommendSeq) return;
      els.rankedList.innerHTML = "";
      els.bootError.hidden = false;
      els.bootError.textContent = err.message || String(err);
    }
  }

  document.querySelectorAll(".mood-chip").forEach((chip) => {
    chip.addEventListener("click", () => setChipSelected(chip));
  });
  document.querySelectorAll(".nav-link").forEach((link) => {
    link.addEventListener("click", () => showPanel(link.dataset.nav));
  });
  els.budgetChoices.addEventListener("click", (event) => {
    const button = event.target.closest("[data-budget]");
    if (!button) return;
    state.budget = button.getAttribute("data-budget") || "";
    renderBudgetChoices();
  });
  els.cuisineChoices.addEventListener("click", (event) => {
    if (mind.suppressClick) {
      mind.suppressClick = false;
      event.preventDefault();
      return;
    }
    const button = event.target.closest("[data-cuisine]");
    if (!button) return;
    markCuisine(button.getAttribute("data-cuisine") || "");
    recommend({ preventDefault() {} });
  });
  els.cuisineSearch.addEventListener("input", renderCuisineChoices);
  els.neighbourhood.addEventListener("change", updateSubtitle);
  els.rating.addEventListener("input", () => {
    els.ratingValue.textContent = Number(els.rating.value).toFixed(1);
  });
  els.moodForm.addEventListener("submit", recommend);
  playStall();
  playMind();

  boot();
})();
