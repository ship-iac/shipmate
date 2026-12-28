"""Every link to a heading of `docs/azure.md`, `docs/gcp.md`, `docs/getting-started.md`,
`docs/setup-reference.md` or `docs/troubleshooting.md` (`LINK_PAGES`), and every `§` cite naming
one of the first four (`PAGES`), names a heading of that page.

Pinned: each `<page>.md#<anchor>` link in `SOURCES` to a `LINK_PAGES` page, and each in-page
`](#anchor)` link of a `LINK_PAGES` page, names an anchor of that page; a Markdown link's path
resolves to that page, and a non-Markdown source's link is matched as text (`STRING_LINK`).
Each `<page>.md §<heading>` cite in `SOURCES` naming a `PAGES` page starts with a whole
heading of that page, or quotes one exactly; no heading of one begins another, so a cite
resolves to one heading. A `§` cite of `troubleshooting.md` is not checked (`CITE` reads
`PAGES` only).

Threat model: accidental regression -- a heading renamed, moved or reworded while a cite to it
stays, or a link's path changed so it no longer reaches its page. A link to a missing anchor
still opens the page, at its top, and a cite is prose, so nothing else fails.

Out of reach: a page cite with no `§` and no anchor; a bare in-page `§X` cite; the second cite
of a `§A → §B` chain; an unquoted cite extending a surviving heading, which resolves to it
(`§Environments for this tier` → `Environments`). `CHANGELOG.md` is not a source: its released
sections cite old headings.
"""

import re

import pytest
from _loader import ENGINE

DOCS = ENGINE / "docs"
PAGES = {
    name: DOCS / name for name in ("azure.md", "gcp.md", "getting-started.md", "setup-reference.md")
}
LINK_PAGES = {**PAGES, "troubleshooting.md": DOCS / "troubleshooting.md"}
SOURCES = [
    *sorted(DOCS.glob("*.md")),
    ENGINE / "README.md",
    ENGINE / "CONTRACT.md",
    *sorted(
        path
        for path in (ENGINE / "scripts").rglob("*")
        if path.is_file()
        and path.relative_to(ENGINE / "scripts").parts[0] != "tests"
        and "__pycache__" not in path.parts
    ),
    *sorted((ENGINE / "actions").glob("*/action.yml")),
]
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")
_PAGE = "|".join(re.escape(name.removesuffix(".md")) for name in PAGES)
_LINK_PAGE = "|".join(re.escape(name.removesuffix(".md")) for name in LINK_PAGES)
STRING_LINK = re.compile(rf"({_LINK_PAGE})\.md#([^)\s\"'`]+)")
CITE = re.compile(rf"({_PAGE})\.md(?:#[^)\s\"'`]*)?[`)]*\s*§")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
EVENT_POLICY = "allow-shipmates-events-on-a-public-repository"


def _headings(text) -> list[str]:
    """Each heading's raw text, in page order. Lines inside fenced code blocks are not
    headings."""
    headings, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        m = re.match(r"#{1,6}\s+(.*?)\s*$", line)
        if m and not fenced:
            headings.append(m.group(1))
    return headings


def _anchors(text):
    """GitHub's heading anchors: lowercased, punctuation other than `-` and `_` dropped,
    each space a hyphen, `-1`, `-2` appended to repeats. A code span padded with one space on
    each side renders without the padding."""
    anchors, seen = set(), {}
    for heading in _headings(text):
        rendered = CODE_SPAN.sub(lambda m: re.sub(r"^ (.+) $", r"\1", m[2]), heading.lower())
        slug = re.sub(r"[^\w\- ]", "", rendered).replace(" ", "-")
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        anchors.add(f"{slug}-{n}" if n else slug)
    return anchors


def _rel(path):
    return path.relative_to(ENGINE).as_posix()


def _links():
    """(source, page, fragment) for every link to a `LINK_PAGES` page; a Markdown destination is
    parsed whole, so a malformed fragment does not resolve through its valid prefix. Its path
    resolves against the source file, and one that names a page's file but reaches another
    path keeps the whole destination as its page, which names no page."""
    links = set()
    for path in SOURCES:
        text = path.read_text(encoding="utf-8")
        if path.suffix != ".md":
            links |= {(_rel(path), f"{page}.md", frag) for page, frag in STRING_LINK.findall(text)}
            continue
        for dest in MD_LINK.findall(text):
            target, _, frag = dest.partition("#")
            resolved = (path.parent / target).resolve() if target else path.resolve()
            if frag and resolved.name in LINK_PAGES:
                page = resolved.name if resolved == LINK_PAGES[resolved.name].resolve() else dest
                links.add((_rel(path), page, frag))
    return links


def _cites() -> set[tuple[str, str, str]]:
    """(source, page, text after `§`) for every `§` cite naming a `PAGES` page, read from each
    source's whitespace-collapsed text."""
    cites = set()
    for path in SOURCES:
        text = " ".join(path.read_text(encoding="utf-8").split())
        for m in CITE.finditer(text):
            cites.add((_rel(path), f"{m.group(1)}.md", text[m.end() : m.end() + 200]))
    return cites


def _heading_of(rest, headings):
    """The heading `rest` cites: the quoted text when it equals a heading, else the heading
    `rest` starts with, followed by its end or a character other than a letter, digit or `_`."""
    if rest.startswith('"'):
        quoted = rest[1:].partition('"')[0]
        return quoted if quoted in headings else None
    for heading in headings:
        after = rest[len(heading) : len(heading) + 1]
        if rest.startswith(heading) and not (after.isalnum() or after == "_"):
            return heading
    return None


def _resolves(rest: str, headings: list[str]) -> bool:
    return _heading_of(rest, headings) is not None


def test_every_anchor_link_names_a_heading():
    """Mutations, each red: rename `## Allow shipmate's events on a public repository` in
    `setup-reference.md`, which `troubleshooting.md` and `scripts/onboard` link; append `.x`,
    and separately `'x`, to the fragment of a `troubleshooting.md` link to it; rename
    `## Untagged stacks and declared environments`, which §Arriving from another TACO links
    in-page; prefix `docs/` to the path of a `troubleshooting.md` link to the event-policy
    heading, which resolves to `docs/docs/setup-reference.md`; point a `troubleshooting.md`
    in-page link to its lock-release heading back at that heading's previous slug; rename its
    check-run listing refusal heading without its in-page link."""
    anchors = {
        page: _anchors(path.read_text(encoding="utf-8")) for page, path in LINK_PAGES.items()
    }
    assert {link for link in _links() if link[2] not in anchors.get(link[1], ())} == set()


def test_the_troubleshooting_index_lists_each_failure_once():
    """Mutations, each red: delete a `- ` line under §Find a failure; repeat one; add a `### `
    heading under §Common failures; rename a failure to `Auto apply`, an index group's heading,
    and link it as `#auto-apply`."""
    text = LINK_PAGES["troubleshooting.md"].read_text(encoding="utf-8")
    index = text.split("\n## Find a failure\n")[1].split("\n## ")[0]
    before, _ = text.split("\n## Common failures\n")
    listed = re.findall(r"^- \[.+\]\(#([^)]+)\)$", index, re.M)
    assert sorted(listed) == sorted(_anchors(text) - _anchors(before) - {"common-failures"})


def test_every_section_cite_names_a_heading():
    """Mutations, each red: `scripts/onboard`'s `docs/setup-reference.md §Environment setup`
    changed to `§Environment settings`; "an " dropped from the quoted heading of
    `troubleshooting.md`'s `setup-reference.md` §"Applying chosen environments without an
    approving review"; `drift.md`'s `getting-started.md` §The workflow file cite pointed at
    `setup-reference.md`."""
    headings = {page: _headings(path.read_text(encoding="utf-8")) for page, path in PAGES.items()}
    assert {c for c in _cites() if not _resolves(c[2], headings[c[1]])} == set()


def test_the_known_cites_are_collected():
    """The guards above pass over no link or cite at all; these are ones they exist for.

    Mutations, each red: drop `actions/` from `SOURCES`; drop `setup-reference.md`, and
    separately `gcp.md` and `azure.md`, from `PAGES`;
    drop `scripts/onboard` from `SOURCES`; drop `troubleshooting.md` from `LINK_PAGES`, which
    `test_every_anchor_link_names_a_heading` would then pass over.
    """
    headings = {page: _headings(path.read_text(encoding="utf-8")) for page, path in PAGES.items()}
    cited = {(src, page, _heading_of(rest, headings[page])) for src, page, rest in _cites()}
    assert {
        ("docs/troubleshooting.md", "setup-reference.md", EVENT_POLICY),
        ("scripts/onboard", "setup-reference.md", EVENT_POLICY),
        (
            "docs/troubleshooting.md",
            "troubleshooting.md",
            "the-post-merge-runs-summary-failed-releasing-cell-locks",
        ),
    } <= _links()
    assert {
        ("scripts/onboard", "setup-reference.md", "Environment setup"),
        (
            "actions/verify-app-key/action.yml",
            "setup-reference.md",
            "Why the jobs name their secrets",
        ),
        ("docs/drift.md", "getting-started.md", "The workflow file"),
        ("docs/hardening.md", "gcp.md", "State access"),
        ("docs/troubleshooting.md", "azure.md", "The first state of a stack"),
        (
            "docs/troubleshooting.md",
            "setup-reference.md",
            "Applying chosen environments without an approving review",
        ),
    } <= cited


def test_a_cite_resolves_only_to_a_whole_heading():
    """Mutations, each red: drop the boundary check from `_heading_of`; drop `_` from its
    boundary class; compare quoted text by prefix."""
    headings = ["Run onboard", "Other"]
    assert _resolves("Run onboard). x", headings)
    assert not _resolves("Run onboarding", headings)
    assert not _resolves("Run onboard_x", headings)
    assert _resolves('"Run onboard" has it', headings)
    assert not _resolves('"Run onb" has it', headings)
    assert not _resolves("Missing heading", headings)


def test_no_heading_prefixes_another_on_the_same_page():
    """A heading that begins another heading of its page makes a cite of the longer one
    resolve to the shorter. Mutation: add `## Environment setup extra` to
    `setup-reference.md`."""
    headings = {page: _headings(path.read_text(encoding="utf-8")) for page, path in PAGES.items()}
    clashes = {
        (page, short, long)
        for page, hs in headings.items()
        for short in hs
        for long in hs
        if long != short and _heading_of(long, [short])
    }
    assert clashes == set()


def test_anchors_follow_githubs_slug_rule_outside_fences():
    """Mutation: collect headings inside fences, so the `# .github/shipmate-config.yml`
    comment of a YAML fence answers for a heading; keep a code span's padding."""
    text = "\n".join(
        [
            "## Required — plan",
            "#### Allow shipmate's events on a `public` repository",
            "### Setup",
            "### Setup",
            "### `` a `b` c ``",
            "```yaml",
            "# .github/shipmate-config.yml",
            "```",
        ]
    )
    assert _anchors(text) == {
        "required--plan",
        EVENT_POLICY,
        "setup",
        "setup-1",
        "a-b-c",
    }


@pytest.mark.parametrize("page", ("CONTRACT.md", "docs/hardening.md"))
def test_the_table_above_the_first_section_links_each_section_once(page):
    """Mutations, each red: delete a row of either table; repeat one; add a `## ` heading to
    either page."""
    top, rest = (ENGINE / page).read_text(encoding="utf-8").split("\n## ", 1)
    sections = [line for line in f"## {rest}".splitlines() if not line.startswith("###")]
    linked = re.findall(r"\]\(#([^)]+)\)", top)
    assert sorted(linked) == sorted(_anchors("\n".join(sections)))
