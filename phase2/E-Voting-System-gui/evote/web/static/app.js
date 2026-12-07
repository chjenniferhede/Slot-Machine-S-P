"use strict";

// The browser side of `python -m evote web`.
//
// This page only shows what the server returns and sends what the user typed.
// Every rule (roles, election states, one vote per position) is enforced by
// the services on the server, which also record every action in the audit
// log. Text from the server is always inserted with textContent, never as
// HTML, so a stored name cannot run script.

const ROLE_NAMES = { admin: "Election Admin", official: "District Official", voter: "Voter" };
const STATE_NAMES = { draft: "Draft", open: "Open", closed: "Closed" };

const EXAMPLE_ELECTION = {
  title: "City Election",
  positions: [
    { title: "Mayor", candidates: [["Ada Lovelace", "Analytical"], ["Alan Turing", "Computing"]] },
    { title: "Treasurer", candidates: [["Grace Hopper", "Navy"], ["Edsger Dijkstra", "Structured"]] },
    { title: "Best Sandwich", candidates: [["Subway", "Chain"], ["Jersey Mike's", "Chain"], ["Firehouse Subs", "Chain"]] },
  ],
};

const state = { role: null, username: null };

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

function $(id) {
  return document.getElementById(id);
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (name === "text") node.textContent = String(value);
    else if (name === "class") node.className = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (value === true) node.setAttribute(name, "");
    else node.setAttribute(name, String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function field(label, input, hint) {
  return el("label", { class: "field" },
    el("span", { class: "field-label", text: label }),
    input,
    hint ? el("span", { class: "field-hint", text: hint }) : null);
}

function input(attrs) {
  return el("input", { type: "text", autocomplete: "off", spellcheck: "false", ...attrs });
}

function statusBox() {
  return el("div", { class: "msg", role: "status", "aria-live": "polite" });
}

// kind: "ok", "bad" or "neutral".
function show(box, text, kind) {
  box.className = `msg ${kind}`;
  box.textContent = text;
}

function stateBadge(value) {
  const known = Object.prototype.hasOwnProperty.call(STATE_NAMES, value);
  return el("span", { class: known ? `badge state-${value}` : "badge", text: known ? STATE_NAMES[value] : value });
}

function localTime(iso) {
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return iso;
  return when.toLocaleString(undefined, {
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function todayText() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function remember(name) {
  try {
    if (name) sessionStorage.setItem("evote-user", name);
    else sessionStorage.removeItem("evote-user");
  } catch {
    // Storage can be unavailable (private mode); the name is only for display.
  }
}

function recalled() {
  try {
    return sessionStorage.getItem("evote-user");
  } catch {
    return null;
  }
}

function confirmBox({ title, text, detail, confirm, danger }) {
  return new Promise((resolve) => {
    const dialog = el("dialog", { class: "confirm", "aria-labelledby": "confirm-title" });
    const finish = (answer) => {
      dialog.close();
      dialog.remove();
      resolve(answer);
    };
    const parts = [
      el("h2", { id: "confirm-title", text: title }),
      el("p", { text }),
      detail ? el("p", { class: "muted", text: detail }) : null,
      el("div", { class: "row-actions end" },
        el("button", { class: "btn ghost", type: "button", text: "Cancel", onclick: () => finish(false) }),
        el("button", { class: danger ? "btn danger" : "btn primary", type: "button", text: confirm, onclick: () => finish(true) })),
    ];
    dialog.append(...parts.filter(Boolean)); // append() would print a null as the text "null".
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      finish(false);
    });
    document.body.append(dialog);
    dialog.showModal();
  });
}

// ---------------------------------------------------------------------------
// Talking to the server
// ---------------------------------------------------------------------------

async function call(path, body = {}) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Evote": "1" },
      body: JSON.stringify(body),
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
    });
  } catch {
    throw new ApiError(0, "The server cannot be reached. Is `python -m evote web` still running?");
  }
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }
  if (!response.ok) {
    const message = typeof data.error === "string" ? data.error : "Something went wrong.";
    if (response.status === 500 || response.status === 503) stopped(message);
    throw new ApiError(response.status, message);
  }
  return data;
}

// Run one server call; show a refusal in `box` and return undefined.
async function attempt(work, box) {
  try {
    return await work();
  } catch (error) {
    if (!(error instanceof ApiError)) {
      show(box, "Something went wrong in this page. Reload it and try again.", "bad");
      return undefined;
    }
    if (error.status === 500 || error.status === 503) return undefined; // The stop screen is showing.
    if ((error.status === 401 || error.status === 403) && state.role) {
      const me = await call("/api/me").catch(() => ({ signed_in: false }));
      if (!me.signed_in) {
        renderLogin("Your session has expired. Please log in again.", "bad");
        return undefined;
      }
    }
    show(box, error.message, "bad");
    return undefined;
  }
}

function stopped(message) {
  state.role = null;
  renderHeader();
  $("main").replaceChildren(el("section", { class: "card stopped" },
    el("h1", { text: "The system has stopped" }),
    el("p", { text: message }),
    el("p", { class: "muted", text: "The server stopped instead of continuing in an unknown state, to protect the election record. Read the message in the terminal where it was started before starting it again." })));
}

// ---------------------------------------------------------------------------
// Frame
// ---------------------------------------------------------------------------

function renderHeader() {
  const who = $("who");
  who.replaceChildren();
  if (!state.role) {
    $("role-line").textContent = "Sign in to continue";
    return;
  }
  const roleName = ROLE_NAMES[state.role] || state.role;
  $("role-line").textContent = roleName;
  who.append(
    el("span", { class: "who-name", text: state.username || "Signed in" }),
    el("span", { class: "badge", text: roleName }),
    el("button", { class: "btn ghost small", type: "button", text: "Log out", onclick: logout }));
}

function renderApp() {
  renderHeader();
  if (state.role === "admin") renderAdmin("create");
  else if (state.role === "official") renderOfficial();
  else if (state.role === "voter") renderVoterList();
  else $("main").replaceChildren(el("section", { class: "card" }, el("p", { text: "This account cannot use the system." })));
}

async function logout() {
  try {
    await call("/api/logout");
  } catch {
    // Signed out on this page either way.
  }
  remember(null);
  renderLogin("Logged out.", "ok");
}

// ---------------------------------------------------------------------------
// Login
// ---------------------------------------------------------------------------

function renderLogin(notice, kind) {
  state.role = null;
  state.username = null;
  renderHeader();
  const box = statusBox();
  if (notice) show(box, notice, kind || "neutral");

  const username = input({ name: "username", autocomplete: "username", maxlength: 200, required: true, autocapitalize: "off" });
  const password = el("input", { type: "password", name: "password", autocomplete: "current-password", maxlength: 1024, required: true });
  const submit = el("button", { class: "btn primary", type: "submit", text: "Log in" });

  const form = el("form", { class: "stack", onsubmit: async (event) => {
    event.preventDefault();
    submit.disabled = true;
    submit.textContent = "Checking…";
    await attempt(async () => {
      const reply = await call("/api/login", { username: username.value, password: password.value });
      state.role = reply.role;
      state.username = reply.username;
      remember(reply.username);
      renderApp();
    }, box);
    password.value = "";
    submit.disabled = false;
    submit.textContent = "Log in";
  } },
  field("Username", username, "Usernames are case-sensitive."),
  field("Password", password),
  submit);

  $("main").replaceChildren(el("section", { class: "card login" },
    el("h1", { text: "Log in" }),
    form,
    box,
    el("p", { class: "muted small login-note", text: "Election Admins and District Officials are created with the seed command in a terminal. Voters are registered by an Election Admin. After 5 failed attempts an account is locked for 15 minutes." })));
  username.focus();
}

// ---------------------------------------------------------------------------
// Election Admin
// ---------------------------------------------------------------------------

function tabs(items, current, pick) {
  return el("nav", { class: "tabs", "aria-label": "Sections" },
    items.map(([key, label]) => el("button", {
      type: "button",
      class: key === current ? "tab active" : "tab",
      "aria-current": key === current ? "page" : null,
      text: label,
      onclick: () => pick(key),
    })));
}

function renderAdmin(tab) {
  const body = el("div");
  $("main").replaceChildren(
    el("h1", { text: "Election Admin" }),
    tabs([["create", "Create an election"], ["voter", "Register a voter"], ["audit", "Audit log"]], tab, renderAdmin),
    body);
  if (tab === "voter") adminRegister(body);
  else if (tab === "audit") adminAudit(body);
  else adminCreate(body);
}

function adminCreate(container) {
  const box = statusBox();
  const title = input({ maxlength: 200, required: true });
  const positions = el("div", { class: "positions" });

  function renumber() {
    positions.querySelectorAll(".position-label").forEach((legend, index) => {
      legend.textContent = `Position ${index + 1}`;
    });
  }

  function candidateRow(name = "", party = "") {
    const nameInput = input({ class: "c-name", maxlength: 200, required: true });
    const partyInput = input({ class: "c-party", maxlength: 200, required: true });
    nameInput.value = name;
    partyInput.value = party;
    const row = el("div", { class: "candidate" },
      field("Candidate name", nameInput),
      field("Party", partyInput),
      el("button", { class: "btn ghost small", type: "button", text: "Remove", "aria-label": "Remove this candidate", onclick: () => row.remove() }));
    return row;
  }

  function positionCard(positionTitle = "", people = [["", ""], ["", ""]]) {
    const titleInput = input({ class: "p-title", maxlength: 200, required: true });
    titleInput.value = positionTitle;
    const list = el("div", { class: "candidates" }, people.map(([name, party]) => candidateRow(name, party)));
    const card = el("fieldset", { class: "position-card" },
      el("legend", { class: "position-label" }),
      field("Position title", titleInput),
      list,
      el("div", { class: "row-actions" },
        el("button", { class: "btn secondary small", type: "button", text: "Add candidate", onclick: () => list.append(candidateRow()) }),
        el("button", { class: "btn ghost small push", type: "button", text: "Remove position", onclick: () => { card.remove(); renumber(); } })));
    return card;
  }

  function fill(election) {
    title.value = election ? election.title : "";
    const cards = election
      ? election.positions.map((p) => positionCard(p.title, p.candidates))
      : [positionCard(), positionCard(), positionCard()];
    positions.replaceChildren(...cards);
    renumber();
  }

  const form = el("form", { onsubmit: async (event) => {
    event.preventDefault();
    const draft = {
      title: title.value,
      positions: [...positions.querySelectorAll(".position-card")].map((card) => ({
        title: card.querySelector(".p-title").value,
        candidates: [...card.querySelectorAll(".candidate")].map((row) => ({
          name: row.querySelector(".c-name").value,
          party: row.querySelector(".c-party").value,
        })),
      })),
    };
    const reply = await attempt(() => call("/api/admin/create-election", draft), box);
    if (reply) {
      show(box, reply.message, "ok");
      fill(null);
    }
  } },
  field("Election title", title),
  positions,
  el("div", { class: "row-actions" },
    el("button", { class: "btn secondary", type: "button", text: "Add position", onclick: () => { positions.append(positionCard()); renumber(); } }),
    el("button", { class: "btn ghost push", type: "button", text: "Fill in an example", onclick: () => fill(EXAMPLE_ELECTION) }),
    el("button", { class: "btn primary", type: "submit", text: "Create election" })),
  box);

  fill(null);
  container.replaceChildren(el("section", { class: "card" },
    el("p", { class: "muted", text: "An election needs at least 3 positions, each with at least 2 candidates. It is saved as a draft; a District Official opens it for voting. Elections cannot be edited after they are created." }),
    form));
}

function adminRegister(container) {
  const box = statusBox();
  const fullName = input({ maxlength: 200, required: true, autocomplete: "off" });
  const born = el("input", { type: "date", required: true, min: "1900-01-01", max: todayText() });
  const username = input({ maxlength: 200, required: true, autocapitalize: "off" });
  const password = el("input", { type: "password", autocomplete: "new-password", maxlength: 1024, required: true });
  const confirm = el("input", { type: "password", autocomplete: "new-password", maxlength: 1024, required: true });

  const form = el("form", { class: "stack", onsubmit: async (event) => {
    event.preventDefault();
    if (password.value !== confirm.value) {
      show(box, "The passwords did not match.", "bad");
      return;
    }
    const reply = await attempt(() => call("/api/admin/register-voter", {
      full_name: fullName.value,
      date_of_birth: born.value,
      username: username.value,
      password: password.value,
    }), box);
    password.value = "";
    confirm.value = "";
    if (reply) {
      show(box, `${reply.message} They can now log in as ${username.value.trim()}.`, "ok");
      form.reset();
    }
  } },
  el("div", { class: "grid-2" },
    field("Voter full name", fullName),
    field("Date of birth", born)),
  field("Username for the voter", username, "Letters, digits, dot, dash or underscore. Case-sensitive, and it must be unused."),
  el("div", { class: "grid-2" },
    field("Initial password", password, "At least 10 characters."),
    field("Confirm password", confirm)),
  el("div", { class: "row-actions" }, el("button", { class: "btn primary", type: "submit", text: "Register voter" })),
  box);

  container.replaceChildren(el("section", { class: "card" },
    el("p", { class: "muted", text: "A voter is identified by full name and date of birth, so the same person cannot be registered twice. Give the voter their username and password privately." }),
    form));
}

function adminAudit(container) {
  const box = statusBox();
  const rows = el("tbody");
  let shownCount = 0;
  const more = el("button", { class: "btn secondary", type: "button", text: "Load more", hidden: true });

  async function load() {
    more.disabled = true;
    const reply = await attempt(() => call("/api/admin/audit", { after: shownCount }), box);
    more.disabled = false;
    if (!reply) return;
    for (const event of reply.events) {
      rows.append(el("tr", {},
        el("td", { class: "mono", text: localTime(event.at) }),
        el("td", { class: "mono", text: event.action }),
        el("td", { class: "num", text: event.actor ?? "-" }),
        el("td", { class: "num", text: event.election ?? "-" }),
        el("td", {}, el("span", { class: event.outcome === "success" ? "badge ok" : "badge bad", text: event.outcome })),
        el("td", { class: "mono", text: event.reason ?? "-" })));
    }
    shownCount += reply.events.length;
    more.hidden = !reply.more;
    if (!reply.more) show(box, `End of audit log: ${shownCount} entries.`, "neutral");
  }
  more.addEventListener("click", load);

  container.replaceChildren(el("section", { class: "card" },
    el("p", { class: "muted", text: "Every service action and every refusal, oldest first. The log is checked for tampering each time it is read. It never contains ballot choices, names, dates of birth or passwords. Reading the log is itself recorded." }),
    el("div", { class: "table-wrap" }, el("table", { class: "table" },
      el("thead", {}, el("tr", {}, ["Time", "Action", "Actor", "Election", "Outcome", "Reason"].map((h) => el("th", { text: h })))),
      rows)),
    el("div", { class: "row-actions" }, more),
    box));
  load();
}

// ---------------------------------------------------------------------------
// District Official
// ---------------------------------------------------------------------------

function renderOfficial() {
  const box = statusBox();
  const rows = el("tbody");
  const results = el("div", { class: "results" });

  async function refresh() {
    const reply = await attempt(() => call("/api/official/elections"), box);
    if (!reply) return;
    rows.replaceChildren(...reply.elections.map(row));
    if (!reply.elections.length) {
      rows.append(el("tr", {}, el("td", { colspan: 4, class: "muted", text: "No elections yet. An Election Admin creates them." })));
    }
  }

  function row(election) {
    let action = null;
    if (election.state === "draft") {
      action = el("button", { class: "btn primary small", type: "button", text: "Open", onclick: () => change(election, "open") });
    } else if (election.state === "open") {
      action = el("button", { class: "btn danger small", type: "button", text: "Close", onclick: () => change(election, "close") });
    } else if (election.state === "closed") {
      action = el("button", { class: "btn secondary small", type: "button", text: "Tally", onclick: () => tallyElection(election) });
    }
    return el("tr", {},
      el("td", { class: "num", text: election.id }),
      el("td", { text: election.title }),
      el("td", {}, stateBadge(election.state)),
      el("td", { class: "right" }, action));
  }

  async function change(election, how) {
    const opening = how === "open";
    const agreed = await confirmBox({
      title: opening ? "Open this election?" : "Close this election?",
      text: opening ? `Open election ${election.id} for voting?` : `Close election ${election.id}? This cannot be undone.`,
      detail: election.title,
      confirm: opening ? "Open election" : "Close election",
      danger: !opening,
    });
    if (!agreed) {
      show(box, "Cancelled. Nothing was changed.", "neutral");
      return;
    }
    const reply = await attempt(() => call(`/api/official/${how}`, { election_id: election.id }), box);
    if (reply) show(box, reply.message, "ok");
    await refresh();
  }

  async function tallyElection(election) {
    const reply = await attempt(() => call("/api/official/tally", { election_id: election.id }), box);
    if (reply) showResults(results, election, reply.results);
  }

  $("main").replaceChildren(
    el("h1", { text: "District Official" }),
    el("section", { class: "card" },
      el("div", { class: "card-head" },
        el("h2", { text: "Elections" }),
        el("button", { class: "btn secondary small", type: "button", text: "Refresh", onclick: refresh })),
      el("p", { class: "muted small", text: "Open a draft to start voting, close it to stop (closing is final), then tally it." }),
      el("div", { class: "table-wrap" }, el("table", { class: "table" },
        el("thead", {}, el("tr", {},
          el("th", { text: "ID" }), el("th", { text: "Title" }), el("th", { text: "State" }), el("th", { class: "right", text: "Action" }))),
        rows)),
      box),
    results);
  refresh();
}

function showResults(container, election, results) {
  const sections = results.map((result) => {
    const top = Math.max(1, ...result.counts.map((c) => c.votes));
    const total = result.counts.reduce((sum, c) => sum + c.votes, 0);
    let outcome;
    if (!result.leaders.length) outcome = "Result: no votes were cast, so there is no winner.";
    else if (result.leaders.length === 1) outcome = `Winner: ${result.leaders[0]}`;
    else outcome = `Result: tie between ${result.leaders.join(", ")}`;
    return el("section", { class: "card" },
      el("h3", { text: result.position }),
      el("ul", { class: "bars" }, result.counts.map((count) => {
        const fill = el("div", { class: count.leader ? "bar-fill lead" : "bar-fill" });
        fill.style.setProperty("--w", `${(count.votes / top) * 100}%`);
        return el("li", { class: "bar-row" },
          el("div", { class: "bar-label" }, el("span", { class: "cand", text: count.name }), el("span", { class: "party", text: count.party })),
          el("div", { class: "bar", "aria-hidden": "true" }, fill),
          el("span", { class: "num votes", text: count.votes }));
      })),
      el("p", { class: result.leaders.length === 1 ? "outcome win" : "outcome", text: outcome }),
      el("p", { class: "muted small", text: `${total} vote${total === 1 ? "" : "s"} cast for this position.` }));
  });
  container.replaceChildren(
    el("div", { class: "card-head" }, el("h2", { text: `Results: ${election.title}` }), el("span", { class: "muted", text: `Election ${election.id}` })),
    ...(sections.length ? sections : [el("p", { class: "muted", text: "This election has no positions." })]));
  container.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------------------------------------------------------------------------
// Voter
// ---------------------------------------------------------------------------

async function renderVoterList() {
  const box = statusBox();
  const list = el("div", { class: "election-list" });
  $("main").replaceChildren(
    el("h1", { text: "Vote" }),
    el("section", { class: "card" },
      el("div", { class: "card-head" },
        el("h2", { text: "Open elections" }),
        el("button", { class: "btn secondary small", type: "button", text: "Refresh", onclick: renderVoterList })),
      el("p", { class: "muted", text: "You can vote once for each position. Each vote is final." }),
      list,
      box));
  const reply = await attempt(() => call("/api/voter/elections"), box);
  if (!reply) return;
  if (!reply.elections.length) {
    list.replaceChildren(el("p", { class: "empty", text: "No election is open right now. A District Official opens elections." }));
    return;
  }
  list.replaceChildren(...reply.elections.map((election) => el("div", { class: "election-item" },
    el("div", {},
      el("div", { class: "election-title", text: election.title }),
      el("div", { class: "muted small", text: `Election ${election.id}` })),
    el("button", { class: "btn primary", type: "button", text: "Open ballot", onclick: () => renderBallot(election) }))));
}

async function renderBallot(election) {
  const box = statusBox();
  const main = $("main");
  main.replaceChildren(
    el("button", { class: "btn ghost small back", type: "button", text: "← Back to open elections", onclick: renderVoterList }),
    el("h1", { text: election.title }),
    el("p", { class: "muted", text: `Election ${election.id}. Choose a candidate and cast your vote one position at a time. You may skip a position and come back while the election is open.` }),
    box);
  const reply = await attempt(() => call("/api/voter/ballot", { election_id: election.id }), box);
  if (reply) main.append(...reply.positions.map((position) => ballotPosition(election, position)));
}

function ballotPosition(election, position) {
  const status = statusBox();
  const group = `position-${position.id}`;
  const cast = el("button", { class: "btn primary", type: "button", text: "Cast vote", disabled: true });
  let chosen = null;

  const options = position.candidates.map((candidate) => {
    const radio = el("input", { type: "radio", name: group, value: String(candidate.id) });
    radio.addEventListener("change", () => {
      chosen = candidate;
      cast.disabled = false;
    });
    return el("label", { class: "option" }, radio,
      el("span", { class: "option-text" },
        el("span", { class: "cand", text: candidate.name }),
        el("span", { class: "party", text: candidate.party })));
  });

  const card = el("fieldset", { class: "card ballot-position" },
    el("legend", { class: "ballot-legend", text: position.title }),
    el("div", { class: "options" }, options),
    el("div", { class: "row-actions" }, cast),
    status);

  function lock() {
    card.disabled = true;
    card.classList.add("done");
  }

  cast.addEventListener("click", async () => {
    if (!chosen) return;
    const agreed = await confirmBox({
      title: "Cast this vote?",
      text: `Vote for ${chosen.name} as ${position.title}? This is final.`,
      confirm: "Cast vote",
    });
    if (!agreed) {
      show(status, "Not recorded. You can vote for this position later.", "neutral");
      return;
    }
    cast.disabled = true;
    const reply = await attempt(() => call("/api/voter/vote", {
      election_id: election.id, position_id: position.id, candidate_id: chosen.id,
    }), status);
    if (reply) {
      show(status, reply.message, "ok");
      lock();
    } else if (status.textContent.includes("already voted")) {
      lock();
    } else {
      cast.disabled = false;
    }
  });
  return card;
}

// ---------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------

async function boot() {
  let me = { signed_in: false };
  try {
    me = await call("/api/me");
  } catch (error) {
    if (error instanceof ApiError && error.status === 0) {
      renderLogin(error.message, "bad");
      return;
    }
  }
  if (me.signed_in) {
    state.role = me.role;
    state.username = recalled();
    renderApp();
  } else {
    renderLogin();
  }
}

boot();
