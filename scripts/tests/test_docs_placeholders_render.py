"""The engine's docs show their placeholders on GitHub and on GitHub Pages.

Threat model: accidental regression -- a docs edit writes a bare `<name>`, which GitHub's
renderer drops as an HTML tag, or wraps a line so it starts with `<` and a letter, which
Pages' kramdown reads as HTML even inside a code span.

Selector: `README.md`, `CONTRACT.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`,
`GOVERNANCE.md`, `MAINTAINERS.md` and every `docs/*.md`, parsed by markdown-it-py's CommonMark
preset with tables. `CHANGELOG.md` is history and is skipped. Claim A: no `html_block` token and
no `html_inline` child token. Claim B: no line outside a `fence` or `code_block` token's line
range starts, after blanks and any blockquote or list markers, with `<` and a letter, unless it
opens a kramdown autolink (a whole `http`, `https`, `ftp`, `ftps` or `mailto` URL, or an email
address). The one HTML both claims pass over is a screenshot's whole `<picture>` block, whose dark
file is named after its light one.
"""

import re

import pytest
from _loader import ENGINE
from markdown_it import MarkdownIt

_MD = MarkdownIt("commonmark").enable("table")
_HTML = {"html_block", "html_inline"}
_CODE = {"fence", "code_block"}
_TAG_LINE = re.compile(
    r"(?:[ \t]*(?:>|[-*+][ \t]|\d+[.)][ \t]))*[ \t]*"
    r"<(?!(?:https?|ftps?|mailto):[^<>\s]+>|[-.\w]+@[-\w]+(?:\.[-\w]+)*\.[A-Za-z]+>)[A-Za-z]"
)
_SCREENSHOT = re.compile(
    r"^<picture>\n"
    r'  <source media="\(prefers-color-scheme: dark\)" '
    r'srcset="(\.\./assets/img/screenshots/[\w-]+)-dark\.png">\n'
    r'  <img alt="[^"<>\n]+" src="\1\.png">\n'
    r"</picture>(?=\n\n|\n?\Z)",
    re.M,
)
_FIX_A = "write a placeholder in a code span; GitHub's renderer drops a bare `<name>`"
_FIX_B = "move the line break before another word; kramdown reads a line starting `<name>` as HTML"


def _docs():
    roots = ["README.md", "CONTRACT.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md"]
    roots += ["GOVERNANCE.md", "MAINTAINERS.md"]
    paths = [*(ENGINE / name for name in roots), *(ENGINE / "docs").glob("*.md")]
    return sorted(path.relative_to(ENGINE).as_posix() for path in paths)


DOCS = _docs()


def without_screenshots(text):
    """`text` with each screenshot block blanked, its line count kept."""
    return _SCREENSHOT.sub("\n" * 3, text)


def html_sites(text):
    """Return `(line, html)` for every HTML token; inline HTML reports its block's first line."""
    sites = []
    for token in _MD.parse(text):
        if token.type in _HTML:
            sites.append((token.map[0] + 1, token.content.strip()))
        for child in token.children or []:
            if child.type in _HTML:
                sites.append((token.map[0] + 1, child.content))
    return sites


def tag_lines(text):
    """Return `(line, text)` for every line outside code blocks starting `<` and a letter."""
    code = set()
    for token in _MD.parse(text):
        if token.type in _CODE:
            code.update(range(*token.map))
    lines = text.split("\n")
    return [
        (i + 1, line) for i, line in enumerate(lines) if i not in code and _TAG_LINE.match(line)
    ]


def _report(doc, sites, fix):
    return f"{fix}:\n" + "\n".join(f"{doc}:{line}: {text}" for line, text in sites)


@pytest.mark.parametrize("doc", DOCS)
def test_no_html_token(doc):
    """Mutation: restore a bare `<n>` in `docs/branch-protection.md` prose; this reddens."""
    sites = html_sites(without_screenshots((ENGINE / doc).read_text(encoding="utf-8")))
    assert sites == [], _report(doc, sites, _FIX_A)


@pytest.mark.parametrize("doc", DOCS)
def test_no_line_starts_with_a_tag(doc):
    """Mutation: rewrap a `CONTRACT.md` code span so a line starts with `<env>`; this reddens."""
    sites = tag_lines(without_screenshots((ENGINE / doc).read_text(encoding="utf-8")))
    assert sites == [], _report(doc, sites, _FIX_B)


def test_doc_list_holds_the_placeholder_heavy_files():
    """Mutation: make the `docs/*.md` glob match nothing; this reddens."""
    assert {
        "CONTRACT.md",
        "README.md",
        "docs/branch-protection.md",
        "docs/troubleshooting.md",
    } <= set(DOCS)


def test_only_a_whole_screenshot_block_is_passed_over():
    """Mutation: drop the backreference to the dark file's name, accept any `alt`, or accept a
    line right after the block, which CommonMark reads as its HTML; this reddens."""
    block = (
        "<picture>\n"
        '  <source media="(prefers-color-scheme: dark)" '
        'srcset="../assets/img/screenshots/a-dark.png">\n'
        '  <img alt="A plan" src="../assets/img/screenshots/a.png">\n'
        "</picture>"
    )
    assert without_screenshots(f"x\n\n{block}\n\ny\n") == "x\n\n\n\n\n\n\ny\n"
    for other in (
        block.replace("a.png", "b.png"),
        block.replace("A plan", "A <n>"),
        f"{block}\n    <env>\n",
    ):
        assert without_screenshots(other) == other


def test_bare_placeholder_in_prose_is_html():
    """Mutation: drop `html_inline` from the checked token types; this reddens."""
    assert html_sites("Merge pull request #<n> first.\n") == [(1, "<n>")]


def test_line_starting_with_a_block_tag_opens_an_html_block():
    """Mutation: drop `html_block` from the checked token types; this reddens."""
    sites = html_sites("Pick a ref.\n<base> is the `main` branch.\n")
    assert sites == [(2, "<base> is the `main` branch.")]


def test_code_span_wrapped_before_a_placeholder():
    """Mutation: drop claim B's line-start check; this reddens."""
    text = "Comment `shipmate apply\n<env>` on the pull request.\n"
    assert html_sites(text) == []
    assert tag_lines(text) == [(2, "<env>` on the pull request.")]


def test_code_span_wrapped_before_a_word():
    """Mutation: match `<` + letter anywhere in a line, not only at its start; this reddens."""
    text = "Comment\n`shipmate apply <env>` on the pull request.\n"
    assert html_sites(text) == []
    assert tag_lines(text) == []


def test_line_starting_with_a_placeholder_after_container_markers():
    """Mutation: drop the blockquote and list-marker prefix from claim B's pattern; this reddens."""
    assert tag_lines("> <env> is the target.\n") == [(1, "> <env> is the target.")]
    assert tag_lines("2. <env> is the target.\n") == [(1, "2. <env> is the target.")]


def test_line_starting_with_an_autolink():
    """Mutation: drop claim B's autolink exclusion; this reddens."""
    text = "<https://example.com/docs> is the page.\n"
    assert html_sites(text) == []
    assert tag_lines(text) == []


def test_line_starting_with_an_email_autolink():
    """Mutation: drop the email form from claim B's autolink exclusion; this reddens."""
    assert tag_lines("<dev@example.org> is the contact.\n") == []


def test_line_starting_with_another_scheme_is_flagged():
    """Mutation: exclude every CommonMark autolink scheme, not only kramdown's; this reddens."""
    assert tag_lines("<env:prod> x\n") == [(1, "<env:prod> x")]


def test_line_starting_with_a_partial_scheme_autolink_is_flagged():
    """Mutation: let the scheme form end at its colon, not at a whole URL and `>`; this reddens."""
    assert tag_lines("<https: example> x\n") == [(1, "<https: example> x")]
    assert tag_lines("<https://<host>/x> y\n") == [(1, "<https://<host>/x> y")]


def test_line_starting_with_a_non_email_at_sign_is_flagged():
    """Mutation: write the email form as `[^>\\s@]+@[^>\\s]+>`; this reddens."""
    text = "<ssh://git@github.com/org/repo.git> x\n"
    assert tag_lines(text) == [(1, "<ssh://git@github.com/org/repo.git> x")]
    assert tag_lines("<owner@<sha>> y\n") == [(1, "<owner@<sha>> y")]
    assert tag_lines("<a@b> x\n") == [(1, "<a@b> x")]


def test_dashes_before_a_placeholder_are_no_list_marker():
    """Mutation: let a bullet list marker match without the blank after it; this reddens."""
    assert tag_lines("--<option> is the flag.\n") == []


def test_escaped_placeholder():
    """Mutation: write `<n>` and `<env>` for the escaped forms; this reddens."""
    text = "Merge pull request #&lt;n&gt; first.\n&lt;env&gt; is the target.\n"
    assert html_sites(text) == []
    assert tag_lines(text) == []


def test_placeholder_lines_in_fences():
    """Mutation: drop `fence` from the code token types; this reddens."""
    text = "Run:\n\n```bash\n<sha>\n```\n\n- In a list:\n\n  ```\n  <sha>\n  ```\n"
    assert html_sites(text) == []
    assert tag_lines(text) == []


def test_double_backtick_span_holds_a_placeholder():
    """Mutation: write the span with single backticks; this reddens."""
    assert html_sites("The ``a ` <n>`` text.\n") == []


def test_digits_before_a_placeholder_are_no_list_marker():
    """Mutation: let an ordered list marker match without the blank after it; this reddens."""
    assert tag_lines("2.<env> is the target.\n") == []
