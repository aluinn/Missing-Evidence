// Missing Evidence: the page's behaviour.
//
// 1. When someone searches, use ready-made results if we have them
//    (public/data/), otherwise ask the backend to check live (/api/check).
// 2. Draw one dot per trial, grouped, with totals for each group.
// 3. When a dot is clicked, show that trial's details.
//
// All text from the data is added with textContent, never innerHTML, so
// nothing in a trial's title can break or take over the page.

// How each group is drawn and described.
const GROUP_STYLE = {
  "1. Results on registry": {
    dot: "lit", label: "Results posted on the registry",
  },
  "2. Publication found": {
    dot: "lit", label: "No registry results, but a results publication found",
  },
  "3. No results found": {
    dot: "dark", label: "No results found",
    note: "We couldn't find results. This doesn't mean none exist.",
  },
  "Could not check": {
    dot: "hollow", label: "Could not check",
    note: "A lookup failed, so we make no claim about these trials.",
  },
};

const form = document.getElementById("search-form");
const input = document.getElementById("condition");
const statusLine = document.getElementById("status");
const results = document.getElementById("results");
const groupsBox = document.getElementById("groups");
const details = document.getElementById("details");

let readyMade = []; // conditions with ready-made results, from data/index.json

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

// Make an element: el("p", {className: "x"}, "some text", anotherElement)
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of children) {
    node.append(child instanceof Node ? child : document.createTextNode(String(child ?? "")));
  }
  return node;
}

function link(url, text) {
  return el("a", { href: url, target: "_blank", rel: "noopener" }, text);
}

function number(n) {
  return (n || 0).toLocaleString("en-GB");
}

// Must match slugify() in website.py.
function slugify(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function setStatus(text, isError = false) {
  statusLine.textContent = text;
  statusLine.classList.toggle("error", isError);
}

// ---------------------------------------------------------------------------
// Getting the data
// ---------------------------------------------------------------------------

async function loadReadyMadeList() {
  try {
    const response = await fetch("/data/index.json");
    readyMade = await response.json();
  } catch {
    readyMade = [];
  }
  if (readyMade.length) {
    const box = document.getElementById("ready-made-links");
    for (const item of readyMade) {
      const button = el("button", { type: "button" }, item.condition);
      button.addEventListener("click", () => search(item.condition));
      box.append(button);
    }
    document.getElementById("ready-made").hidden = false;
  }
}

async function getResults(condition) {
  const ready = readyMade.find((item) => item.slug === slugify(condition));
  if (ready) {
    const response = await fetch(`/data/${ready.slug}.json`);
    return response.json();
  }
  const response = await fetch(`/api/check?condition=${encodeURIComponent(condition)}`);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Something went wrong. Please try again.");
  return data;
}

async function search(condition) {
  condition = condition.trim();
  if (condition.length < 2) return;
  input.value = condition;
  history.replaceState(null, "", `?condition=${encodeURIComponent(condition)}`);

  results.hidden = true;
  const isReady = readyMade.some((item) => item.slug === slugify(condition));
  setStatus(isReady
    ? "Loading…"
    : "Checking up to 100 trials on ClinicalTrials.gov and PubMed. This can take a minute or two…");
  form.querySelector("button").disabled = true;

  try {
    const data = await getResults(condition);
    if (!data.trials.length) {
      setStatus(`We found no completed trials for "${condition}" that finished more than 12 months ago.`);
      return;
    }
    setStatus("");
    show(data);
  } catch (problem) {
    setStatus(problem.message || "Something went wrong. Please try again.", true);
  } finally {
    form.querySelector("button").disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Drawing the results
// ---------------------------------------------------------------------------

function show(data) {
  const s = data.summary;
  document.getElementById("results-title").textContent = `${s.condition}: ${number(s.trials_checked)} trials`;

  // Say clearly whether this is every trial or a sample.
  const note = s.is_sample
    ? `These dots are a random sample of ${number(s.trials_checked)} of the ${number(s.matching_trials)} matching trials, ` +
      `not every trial. The totals below are for this sample only.`
    : `These are all ${number(s.trials_checked)} matching trials.`;
  document.getElementById("sample-note").textContent =
    `${note} Trials are interventional, marked Completed, with a primary completion date on or before ` +
    `${s.completed_on_or_before}. Checked on ${s.run_date}.`;

  groupsBox.replaceChildren();
  for (const group of data.groups) {
    const trials = data.trials.filter((t) => t.group === group);
    if (!trials.length && group === "Could not check") continue; // only show if any
    groupsBox.append(drawGroup(group, trials, s.totals[group]));
  }

  details.replaceChildren(el("p", { className: "details-empty" }, "Click a dot to see that trial's details."));
  results.hidden = false;
}

function drawGroup(group, trials, totals) {
  const style = GROUP_STYLE[group];
  const section = el("section", { className: "group" });
  section.append(el("h3", {}, el("span", { className: `key key-${style.dot}` }), " ", style.label));
  section.append(el("p", { className: "group-totals" },
    `${number(totals.trials)} trials · ${number(totals.participants)} participants`));
  if (style.note) section.append(el("p", { className: "group-note" }, style.note));

  const dots = el("div", { className: "dots" });
  for (const trial of trials) {
    const dot = el("button", {
      type: "button",
      className: `dot ${style.dot}`,
      title: trial.title,
    });
    dot.setAttribute("aria-label", `${trial.nct_id}: ${trial.title}. ${style.label}.`);
    dot.addEventListener("click", () => {
      document.querySelectorAll(".dot.selected").forEach((d) => d.classList.remove("selected"));
      dot.classList.add("selected");
      showDetails(trial);
    });
    dots.append(dot);
  }
  section.append(dots);
  return section;
}

function showDetails(trial) {
  const style = GROUP_STYLE[trial.group];
  let participants = trial.enrollment == null ? "Not given" : number(trial.enrollment);
  if (trial.enrollment_type === "ESTIMATED") participants += " (estimated)";

  const list = el("dl", {},
    el("dt", {}, "Trial ID"), el("dd", {}, trial.nct_id),
    el("dt", {}, "Sponsor"), el("dd", {}, trial.sponsor || "Not given"),
    el("dt", {}, "Started"), el("dd", {}, trial.start_date || "Not given"),
    el("dt", {}, "Primary completion"), el("dd", {}, trial.primary_completion_date || "Not given"),
    el("dt", {}, "Participants"), el("dd", {}, participants),
  );

  const sources = el("ul", {}, el("li", {}, link(trial.registry_url, "Registry record on ClinicalTrials.gov")));
  for (const url of trial.result_links || []) {
    sources.append(el("li", {}, link(url, `Results paper on PubMed (${url.match(/\d+/)[0]})`)));
  }
  sources.append(el("li", {}, link(trial.pubmed_search_url, "Search PubMed for this trial ID")));

  details.replaceChildren(
    el("h3", {}, trial.title),
    el("span", { className: "badge" }, style.label),
    list,
    el("p", { className: "reason" }, "Why: ", trial.reason),
    el("strong", {}, "Sources"),
    sources,
  );

  // On narrow screens the details box sits below the dots, so scroll to it.
  if (window.matchMedia("(max-width: 800px)").matches) {
    details.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

// ---------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------

form.addEventListener("submit", (event) => {
  event.preventDefault();
  search(input.value);
});

loadReadyMadeList().then(() => {
  // A link like /?condition=asthma opens straight to those results.
  const fromLink = new URLSearchParams(location.search).get("condition");
  if (fromLink) search(fromLink);
});
