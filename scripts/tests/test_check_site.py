"""`scripts/check-site`: each check fails the site it was written for, and passes a clean one.

`fixtures/pages/<variant>/` holds Markdown and the HTML Jekyll built from it, raw: GitHub Actions
run 50680404046, `pages.yml`'s build image (`ruby:3.3.14-trixie`, Jekyll 4.4.1, kramdown 2.4.0,
rouge 4.7.0, the Primer theme's layout, whose content element `_layouts/default.html` keeps), from
the repository root, `bundle exec jekyll build -s <variant> -d <variant>/_site --config
_config.yml`. Only the `.html` pages are kept. `base` is clean. Each other variant is `base`
with one edit made before the build:

- `liquid`: built with `--config _config.yml,<overlay>`, the overlay's `defaults` holding only the
  `docs/README.md` permalink, so `render_with_liquid: false` is gone;
- `wrapped`: a code span in `docs/guide.md` wrapped so a line starts with `<env>`;
- `bare`: a bare `<n>` in `docs/guide.md` prose;
- `bug-link`: a link to `../.github/ISSUE_TEMPLATE/bug.yml` in `docs/guide.md`;
- `renamed`: the `docs/guide.md` heading `README.md` links to renamed;
- `spaced-span`: `` ` and ` `` in `docs/guide.md` prose, a span kramdown does not open.

Cases that only remove or add a file, or edit rendered HTML, edit a copy here. Each copy is
its own git repository, because `check-site` reads the tracked Markdown from git.
"""

import pathlib
import shutil
import subprocess

import pytest
import yaml
from _loader import ENGINE, load_script

cs = load_script("check-site")
onboard = load_script("onboard")

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "pages"
PAGES = {
    "README.md": "index.html",
    "docs/README.md": "docs/index.html",
    "docs/guide.md": "docs/guide.html",
}
FENCE_PAGE = "docs/guide.md"


def _copy(tmp_path, variant="base"):
    root = tmp_path / variant
    shutil.copytree(FIXTURES / variant, root)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return root


def _check(root):
    return cs.check(root, root / "_site", PAGES, FENCE_PAGE)


def test_the_clean_build_passes(tmp_path):
    """Pins `[]` on `base`; any false failure in a check reddens it."""
    assert _check(_copy(tmp_path)) == []


@pytest.mark.parametrize(
    ("variant", "failures"),
    [
        ("liquid", ["index.html: 0 `{{` in the text, source 1"]),
        (
            "wrapped",
            [
                (
                    "docs/guide.html: headings with an id per level [1, 1, 0, 0, 0, 0], "
                    "source [1, 1, 1, 0, 0, 0]"
                ),
                "docs/guide.html: unexpected <env>",
                "docs/guide.html: unexpected <stack>",
                (
                    "docs/guide.html: a backtick outside code in "
                    "'A code span wrapped across lines, `drift:'"
                ),
                (
                    "docs/guide.html: a backtick outside code in '`, stays one span.\\n\\n"
                    "```yaml\\nname: shipmate\\non:\\n  push:\\n    branches: [main]\\n```\\n'"
                ),
                "docs/guide.html: the 'name: shipmate' fence does not render whole",
            ],
        ),
        ("bare", ["docs/guide.html: unexpected <n>"]),
        (
            "spaced-span",
            [
                (
                    "docs/guide.html: a backtick outside code in "
                    "'Joined with ` and ` before the last. Back to'"
                )
            ],
        ),
        (
            "bug-link",
            ["docs/guide.html: ../.github/ISSUE_TEMPLATE/bug.yml names no file of the site"],
        ),
        (
            "renamed",
            ["index.html: /shipmate/docs/guide.html#second-heading names no id on docs/guide.html"],
        ),
    ],
)
def test_a_built_defect_fails_its_check(tmp_path, variant, failures):
    """Each variant's whole failure list. Mutations, each red: drop the `{{` comparison; count
    headings without an `id` (the theme's site title then counts); add `n` to `TAGS`; stop
    resolving a link's file; stop reading a fragment's ids."""
    assert _check(_copy(tmp_path, variant)) == failures


def _edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_a_rendered_fence_missing_a_line_fails(tmp_path):
    """Mutation: compare only the `<pre>`'s first line, or select no `<pre>` -> red."""
    root = _copy(tmp_path)
    _edit(
        root / "_site/docs/guide.html",
        '    <span class="na">branches</span><span class="pi">:</span> <span class="pi">[</span>'
        '<span class="nv">main</span><span class="pi">]</span>\n',
        "",
    )
    assert _check(root) == ["docs/guide.html: the 'name: shipmate' fence does not render whole"]


@pytest.mark.parametrize(
    ("page", "old", "new", "failures"),
    [
        (
            "index.html",
            "<p>Text.</p>",
            "<p>Text ` stray.</p>",
            ["index.html: a backtick outside code in 'Text ` stray.'"],
        ),
        (
            "docs/guide.html",
            '<a href="#guide">the top</a>',
            "<a>the top</a>",
            ["docs/guide.html: 1 <a> with no link target"],
        ),
        (
            "docs/guide.html",
            '<a href="#guide">the top</a>',
            '<a href="">the top</a>',
            ["docs/guide.html: 1 <a> with no link target"],
        ),
        (
            "docs/guide.html",
            '<a href="#guide">the top</a>',
            '<a href="#">the top</a>',
            ["docs/guide.html: 1 <a> with no link target"],
        ),
        (
            "index.html",
            '<code class="language-plaintext highlighter-rouge">${{',
            "<code>${{",
            ["index.html: inline <code> with class None"],
        ),
        (
            "index.html",
            'href="/shipmate/docs/"',
            'href="/shipmate/docs/README.md"',
            ["index.html: /shipmate/docs/README.md names a Markdown file, not its page"],
        ),
        (
            "index.html",
            "<p>Text.</p>",
            '<p><a href="/favicon.ico">Text</a>.</p>',
            ["index.html: /favicon.ico is outside /shipmate/"],
        ),
        (
            "index.html",
            "<p>Text.</p>",
            '<p><img src="assets/img/gone.svg" alt="Gone" /></p>',
            ["index.html: assets/img/gone.svg names no file of the site"],
        ),
        (
            "index.html",
            "<p>Text.</p>",
            '<p><picture><source srcset="assets/img/gone-dark.png" /></picture></p>',
            ["index.html: assets/img/gone-dark.png names no file of the site"],
        ),
        (
            "index.html",
            "<p>Text.</p>",
            '<p><img alt="No source" /></p>',
            ["index.html: 1 <img> with no src or alt"],
        ),
        (
            "index.html",
            "<p>Text.</p>",
            '<p><img src="docs/" alt="" /></p>',
            ["index.html: 1 <img> with no src or alt"],
        ),
    ],
)
def test_a_leaked_markup_fails(tmp_path, page, old, new, failures):
    """Mutation: stop recording backticks outside code; count an `<a>` with no, an empty or a
    `#` `href` as fine; accept any inline `<code>` class; accept a link to a `.md` file; drop the
    refusal of a link outside the base URL; read no `src`, or no `srcset`; accept an `<img>` with no
    `src`, or with no `alt` -> red, one case each."""
    root = _copy(tmp_path)
    _edit(root / "_site" / page, old, new)
    assert _check(root) == failures


def test_a_placeholder_span_rendered_as_text_fails(tmp_path):
    """Mutation: drop the code-span count comparison -> red."""
    root = _copy(tmp_path)
    _edit(
        root / "_site/index.html",
        '<code class="language-plaintext highlighter-rouge">&lt;env&gt;</code>',
        "&lt;env&gt;",
    )
    assert _check(root) == ["index.html: code `<env>` renders 0 times, source 1"]


def test_a_missing_page_fails(tmp_path):
    """The docs index's absence also breaks the link to it. Mutation: skip a missing page."""
    root = _copy(tmp_path)
    (root / "_site/docs/index.html").unlink()
    assert _check(root) == [
        "index.html: /shipmate/docs/ names no file of the site",
        "docs/index.html is missing",
    ]


def test_a_built_page_missing_from_the_list_fails(tmp_path):
    """Mutation: drop the built-minus-listed comparison -> red."""
    root = _copy(tmp_path)
    (root / "_site/extra").mkdir()
    (root / "_site/extra/page.html").write_text("<html></html>\n", encoding="utf-8")
    assert _check(root) == ["extra/page.html is built but not in the page list"]


def test_a_tracked_source_missing_from_the_list_fails(tmp_path):
    """Mutation: drop the tracked-minus-listed comparison -> red."""
    root = _copy(tmp_path)
    (root / "docs/new.md").write_text("# New\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "docs/new.md"], check=True)
    assert _check(root) == ["docs/new.md is published but not in the page list"]


def test_the_page_list_names_every_published_source_of_the_engine():
    """The real list against the real tree: a `docs/*.md` added, or a page renamed, reddens."""
    assert cs._tracked(ENGINE) == set(cs.PAGES)


def test_the_sidebar_lists_every_published_source_once():
    """`_data/nav.yml` feeds the sidebar, the search index and `llms.txt`. Mutation: drop an
    entry, repeat one, or misspell a path -> red."""
    groups = yaml.safe_load((ENGINE / "_data/nav.yml").read_text(encoding="utf-8"))
    assert sorted(page["path"] for group in groups for page in group["pages"]) == sorted(cs.PAGES)


def test_the_fence_is_the_one_onboard_renders():
    """Mutation: select the fence by another name -> red."""
    page = (ENGINE / cs.FENCE_PAGE).read_text(encoding="utf-8")
    assert cs.fence(page) == onboard._fence(page, "shipmate")


@pytest.mark.parametrize(
    ("text", "spans"),
    [
        ("a `<env>` b", ["<env>"]),
        ("``` `` `<env>` `` ```", ["`` `<env>` ``"]),
        ("`` `<env>` ``", ["`<env>`"]),
        ("a `drift:\n<env>` b", ["drift: <env>"]),
        ("a ` <env>` b", [" <env>"]),
        ("a ` <env> ` b", ["<env>"]),
        ("`` a ` b ``", ["a ` b"]),
        ("a `` b ` c", []),
        ("`a`` b`", ["a`` b"]),
    ],
)
def test_code_spans_read_as_commonmark(text, spans):
    """Mutation: drop the one-space strip, or close a span on a longer backtick run -> red."""
    assert cs.code_spans(text) == spans


@pytest.mark.parametrize(
    ("link", "target"),
    [
        ("https://example.com/x", None),
        ("mailto:a@b.c", None),
        ("#x", ("docs/a.html", "x")),
        ("b.html#first%2Dheading", ("docs/b.html", "first%2Dheading")),
        ("b.html#y", ("docs/b.html", "y")),
        ("../index.html", ("index.html", "")),
        ("/shipmate/docs/", ("docs/index.html", "")),
        ("/shipmate/CONTRACT.html#z", ("CONTRACT.html", "z")),
        ("/favicon.ico", "/favicon.ico is outside /shipmate/"),
        ("../../x.html", "../../x.html is outside the site"),
        ("/shipmate//etc/hosts", "/shipmate//etc/hosts is outside the site"),
        ("/shipmate/..", "/shipmate/.. is outside the site"),
        ("a\\..\\..\\x.html", "a\\..\\..\\x.html is outside the site"),
        ("..\\../../index.html", "..\\../../index.html is outside the site"),
        ("..%5CGemfile", "..%5CGemfile is outside the site"),
    ],
)
def test_link_targets(link, target):
    """Mutation: resolve a relative link from the site root, drop the base URL check, accept an
    absolute path left after the base URL, a bare `..` or a backslash -> red."""
    assert cs._target("docs/a.html", link) == target


def test_an_encoded_fragment_names_its_heading(tmp_path):
    """Mutation: compare the fragment as written only, in `_link_failures` -> red."""
    root = _copy(tmp_path)
    _edit(root / "_site/docs/guide.html", 'href="#guide"', 'href="#second%2Dheading"')
    assert _check(root) == []


@pytest.mark.parametrize(
    ("fragment", "ids", "found"),
    [
        ("first-heading", {"first-heading"}, True),
        ("first%2Dheading", {"first-heading"}, True),
        ("a%2Db", {"a%2Db"}, True),
        ("first-heading", {"other"}, False),
    ],
)
def test_a_fragment_matches_as_written_or_decoded(fragment, ids, found):
    """Mutation: match only the decoded fragment, or only the written one -> red."""
    assert cs.fragment_found(fragment, ids) is found


@pytest.mark.parametrize(
    ("text", "blocks"),
    [
        ("a\nb\n\nc", [["a", "b"], ["c"]]),
        ("a\n```\n# x\n```\nb", [["a"], ["b"]]),
        ("a\n````\n```\n# x\n````\nb", [["a"], ["b"]]),
        ("a\n~~~\n```\n# x\n~~~\nb", [["a"], ["b"]]),
        ("  ```yaml\n  # x\n  ```\nb", [["b"]]),
        ("```\n# x\n``` y\n# z", []),
    ],
)
def test_blocks_skip_fences_and_split_on_blank_lines(text, blocks):
    """Mutation: close a fence on any run of three, or keep fenced lines, or stop splitting on a
    blank line -> red."""
    assert [block for block in cs._blocks(text) if block] == blocks


def test_code_spans_do_not_pair_across_blocks():
    """Mutation: read code spans over the whole page, not per block -> red."""
    text = "a `<x>\n\nb and `<env>`\n\n```\n`<env>`\n```\n"
    assert cs.source_facts(text) == ([0] * 6, 0, {"<env>": 1})
