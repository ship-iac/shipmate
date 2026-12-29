"use strict";
const root = document.documentElement;
const body = document.querySelector(".markdown-body");
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};

const theme = document.getElementById("theme");
theme.closest("label").hidden = false;
theme.value = root.dataset.theme;
if (!theme.value) theme.value = root.dataset.theme = "system";
// A `prefers-color-scheme` query reads the system's scheme, not the chosen theme's.
function pickScreenshots() {
  const media = { light: "not all", dark: "screen" }[getComputedStyle(root).colorScheme];
  for (const source of body.querySelectorAll("picture source")) source.media = media ?? "(prefers-color-scheme: dark)";
}
pickScreenshots();
theme.addEventListener("change", () => {
  root.dataset.theme = theme.value;
  try {
    localStorage.setItem("theme", theme.value);
  } catch {
    // Storage is blocked: the choice lasts for this page.
  }
  pickScreenshots();
  drawDiagrams();
});

const menu = document.querySelector(".nav");
const narrow = matchMedia("(max-width: 52rem)");
const fitMenu = () => { menu.open = !narrow.matches; };
narrow.addEventListener("change", fitMenu);
fitMenu();

const headings = [...body.querySelectorAll("h2[id], h3[id]")];
if (headings.length > 1) {
  const links = new Map();
  const list = el("ul");
  for (const h of headings) {
    const link = el("a", { href: "#" + h.id, textContent: h.textContent });
    links.set(h, link);
    list.append(el("li", { className: h.localName }, link));
  }
  const toc = document.querySelector(".toc");
  toc.append(el("p", { textContent: "On this page" }), list);
  toc.hidden = false;
  let current;
  const follow = () => {
    const at = headings.findLast((h) => h.getBoundingClientRect().top < 120) || headings[0];
    if (at === current) return;
    links.get(current)?.removeAttribute("aria-current");
    current = at;
    const link = links.get(at);
    link.setAttribute("aria-current", "true");
    toc.scrollTop = link.offsetTop - toc.clientHeight / 2;
  };
  addEventListener("scroll", () => requestAnimationFrame(follow), { passive: true });
  follow();
}
for (const h of body.querySelectorAll("h2[id], h3[id], h4[id]")) {
  const label = "Link to " + h.textContent;
  // Without a name of its own the heading would be read with the link's name in it.
  h.setAttribute("aria-label", h.textContent);
  h.append(el("a", { className: "anchor", href: "#" + h.id, textContent: "#", ariaLabel: label }));
}

const diagrams = [...body.querySelectorAll("pre > code.language-mermaid")].map((code) => {
  const figure = el("div", { className: "diagram" });
  return { block: code.parentElement, figure, source: code.textContent };
});
let mermaidLoad;
function loadMermaid() {
  mermaidLoad ??= new Promise((resolve, reject) => {
    document.head.append(
      el("script", {
        src: "https://cdn.jsdelivr.net/npm/mermaid@13.0.0/dist/mermaid.min.js",
        integrity: "sha384-TxQHtmX41zT7+Usuq2Lc2q3Scx8O5jnvSSzQp9Gc4i6ikEsihcZ8gi3eLehP3b5F",
        crossOrigin: "anonymous",
        onload: () => resolve(window.mermaid),
        onerror: () => reject(new Error("mermaid did not load")),
      }),
    );
  });
  return mermaidLoad;
}
async function drawDiagrams() {
  if (!diagrams.length) return;
  const mermaid = await loadMermaid();
  // Mermaid takes resolved colours only, not custom properties.
  const probe = document.body.appendChild(el("i", { hidden: true }));
  const colour = (name) => {
    probe.style.color = `var(--${name})`;
    return getComputedStyle(probe).color;
  };
  const [bg, raised, line, text, muted] = ["bg", "raised", "line", "text", "muted"].map(colour);
  probe.remove();
  mermaid.initialize({
    startOnLoad: false,
    theme: "base",
    fontFamily: getComputedStyle(document.body).fontFamily,
    themeVariables: {
      background: raised, primaryColor: bg, primaryTextColor: text, primaryBorderColor: muted,
      secondaryColor: raised, tertiaryColor: raised, lineColor: muted, textColor: text,
      clusterBkg: raised, clusterBorder: line, edgeLabelBackground: raised, noteBkgColor: raised,
      noteTextColor: text, noteBorderColor: line, actorBkg: bg, actorBorder: muted,
    },
  });
  for (const [i, { block, figure, source }] of diagrams.entries()) {
    figure.innerHTML = (await mermaid.render("diagram-" + i, source)).svg;
    if (block.isConnected) block.replaceWith(figure);
  }
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawDiagrams);
drawDiagrams().then(() => {
  // The diagrams are taller than their source, so a page opened at a heading has moved.
  if (diagrams.length && location.hash) document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView();
});

for (const pre of body.querySelectorAll("pre")) {
  if (pre.querySelector(".language-mermaid")) continue;
  const button = el("button", { type: "button", className: "copy", textContent: "Copy" });
  const text = pre.textContent;
  button.addEventListener("click", async () => {
    await navigator.clipboard.writeText(text);
    button.textContent = "Copied";
    setTimeout(() => { button.textContent = "Copy"; }, 1500);
  });
  const frame = el("div", { className: "code" });
  pre.replaceWith(frame);
  frame.append(pre, button);
}

const dialog = document.getElementById("search");
const opener = document.getElementById("search-open");
const input = dialog.querySelector("input");
const status = dialog.querySelector("p");
const results = dialog.querySelector("ol");
let sections;
let unread = 0;

// The index is the site itself: every page the sidebar links, cut at its headings.
async function readSections() {
  const pages = [...document.querySelectorAll(".nav nav a")];
  const read = pages.map(async (link) => {
    const answer = await fetch(link.href);
    if (!answer.ok) throw new Error(link.href + " answered " + answer.status);
    const page = new DOMParser().parseFromString(await answer.text(), "text/html");
    const found = [];
    let section;
    for (const node of page.querySelector(".markdown-body").children) {
      if (!section || /^H[1-4]$/.test(node.tagName)) {
        section = { page: link.textContent, title: node.textContent.trim() || link.textContent, url: link.href, text: "" };
        if (node.id && node.tagName !== "H1") section.url += "#" + node.id;
        found.push(section);
      } else {
        section.text += node.textContent.replace(/\s+/g, " ") + " ";
      }
    }
    return found;
  });
  const pagesRead = await Promise.allSettled(read);
  unread = pagesRead.filter((page) => page.status === "rejected").length;
  if (unread === pagesRead.length) throw pagesRead[0].reason;
  return pagesRead.flatMap((page) => page.value ?? []);
}

function marked(text, terms) {
  const lower = text.toLowerCase();
  const first = Math.max(0, Math.min(...terms.map((t) => lower.indexOf(t)).filter((i) => i >= 0)) - 60);
  const cut = text.slice(Number.isFinite(first) ? first : 0).slice(0, 180);
  const pattern = new RegExp("(" + terms.map((t) => t.replace(/[^\w\s]/g, "\\$&")).join("|") + ")", "i");
  return cut.split(pattern).map((part, i) => (i % 2 ? el("mark", { textContent: part }) : part));
}

function search() {
  const terms = input.value.toLowerCase().split(/\s+/).filter(Boolean);
  results.replaceChildren();
  if (!sections) return;
  if (!terms.length) {
    status.textContent = "Commands, check names, error texts.";
    return;
  }
  const hits = sections
    .map((s) => {
      const title = s.title.toLowerCase();
      const all = (s.page + " " + s.title + " " + s.text).toLowerCase();
      if (!terms.every((t) => all.includes(t))) return null;
      const inTitle = terms.filter((t) => title.includes(t)).length;
      return { s, score: inTitle * 10 + (all.includes(terms.join(" ")) ? 5 : 0) };
    })
    .filter(Boolean)
    .sort((a, b) => b.score - a.score);
  status.textContent = hits.length > 30 ? `30 of ${hits.length} sections` : `${hits.length} sections`;
  if (unread) status.textContent += `. ${unread} pages could not be read`;
  for (const { s } of hits.slice(0, 30)) {
    const link = el("a", { href: s.url }, el("strong", { textContent: s.title }));
    link.append(el("small", { textContent: s.page }), el("small", {}, ...marked(s.text, terms)));
    link.addEventListener("click", () => dialog.close());
    results.append(el("li", {}, link));
  }
}

async function openSearch() {
  dialog.showModal();
  input.select();
  if (sections) return;
  status.textContent = "Reading the pages…";
  try {
    sections = await readSections();
    search();
  } catch (error) {
    status.textContent = "Search is unavailable: " + error.message;
  }
}

opener.hidden = false;
opener.addEventListener("click", openSearch);
input.addEventListener("input", search);
dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
dialog.addEventListener("keydown", (event) => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (event.key === "Enter" && event.target === input) {
    event.preventDefault();
    results.querySelector("a")?.click();
  }
  if (!step) return;
  event.preventDefault();
  const stops = [input, ...results.querySelectorAll("a")];
  stops[stops.indexOf(document.activeElement) + step]?.focus();
});
addEventListener("keydown", (event) => {
  const typing = event.target.closest?.("input, select, textarea");
  const slash = event.key === "/" && !typing;
  if (slash || (event.key === "k" && (event.metaKey || event.ctrlKey))) {
    event.preventDefault();
    if (!dialog.open) openSearch();
  }
});
