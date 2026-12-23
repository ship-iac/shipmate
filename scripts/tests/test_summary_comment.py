import functools
import io
import json
import os
import pathlib

import _shipmate
import pytest
from _detect_fixtures import deferred_jobs, plan_jobs
from _loader import (
    ACTIONS,
    API_VERSION_ARGS,
    action_steps,
    bash_only,
    load_script,
    run_lines,
    run_step,
    run_with_gate_gh,
    step_by,
)
from _loader import ENGINE as _ENGINE

sc = load_script("summary-comment")
pc = load_script("pending-checks")


@pytest.fixture(autouse=True)
def _run_context(monkeypatch):
    """The runner defaults `provenance` reads for the verdict's commit and run links, and the
    pull request number the truncation link's Checks tab URL reads."""
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "5")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://gh")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_RUN_ID", "1")
    monkeypatch.setenv("GITHUB_RUN_NUMBER", "7")


_COUNT_KEYS = ("add", "change", "destroy", "import", "forget")


def _bare_app(url):
    return f'🟡 stacks/app: +1 ~0 -0 <a href="{url}">plan</a>'


def _cell(**kw):
    base = {
        "stack": "stacks/app",
        "environment": "dev-eu",
        "add": 1,
        "change": 0,
        "destroy": 0,
        "import": 0,
        "forget": 0,
        "changed": True,
    }
    base.update(kw)
    return base


def test_diff_map_moves_signs_to_column_zero_preserving_indent():
    text = (
        '  + resource "null_resource" "a" {\n'
        "      + id = (known after apply)\n"
        "  - resource removed\n"
        "  ~ resource updated in-place"
    )
    assert sc.diff_map(text) == (
        '+   resource "null_resource" "a" {\n'
        "+       id = (known after apply)\n"
        "-   resource removed\n"
        "!   resource updated in-place"
    )


def test_diff_map_handles_replace_sign_and_leaves_plain_lines():
    text = "  -/+ resource replaced\n  # null_resource.a will be created\nplain"
    out = sc.diff_map(text).splitlines()
    assert out[0].startswith("-/+")
    assert out[1] == "  # null_resource.a will be created"
    assert out[2] == "plain"


def test_diff_map_does_not_touch_interior_tildes():
    assert sc.diff_map("value = ~/.config") == "value = ~/.config"


def test_diff_map_is_heredoc_aware_leaves_body_lines_untouched():
    # A heredoc's literal body, cloud-init YAML for instance, can itself start with `-` or
    # `~`. Those are content, not plan diff markers, and must survive byte-identical. The
    # opener line is still a real change line and maps.
    text = (
        "  + user_data = <<-EOT\n"
        "        - name: install\n"
        "        ~ literal tilde line\n"
        "    EOT\n"
        '  + resource "x" "y" {'
    )
    out = sc.diff_map(text).splitlines()
    assert out[0] == "+   user_data = <<-EOT"
    assert out[1] == "        - name: install"
    assert out[2] == "        ~ literal tilde line"
    assert out[3] == "    EOT"
    assert out[4] == '+   resource "x" "y" {'


def test_diff_map_resumes_sign_mapping_after_heredoc_terminator():
    text = "  + user_data = <<EOT\n    body\n    EOT\n  ~ real change"
    out = sc.diff_map(text).splitlines()
    assert out[-1] == "!   real change"


def test_fence_grows_past_backtick_runs_in_plan_text():
    text = "x = ```code```"
    fenced = sc.fence(text, sc._fence_of(text))
    assert fenced.startswith("````diff\n")
    assert fenced.endswith("\n````")


def test_fence_minimum_three_backticks():
    assert sc.fence("no ticks", sc._fence_of("no ticks")).startswith("```diff\n")


def test_fence_lang_param_plain_vs_default_diff():
    assert sc.fence("x", sc._fence_of("x")) == "```diff\nx\n```"
    assert sc.fence("x", sc._fence_of("x"), lang="") == "```\nx\n```"


def test_emoji_verdicts():
    assert sc.emoji(_cell(changed=False, add=0)) == "🟢"
    # A destroy count also covers replacements, so it must not render red.
    assert sc.emoji(_cell(destroy=2)) == "🟡"
    assert sc.emoji(_cell()) == "🟡"


def test_md_escape_keeps_pipes_and_neutralizes_newlines():
    """Mutation: escape `|` as `&#124;` -- red. Mutation: drop the `\\n` replace -- red."""
    assert sc._md_escape("a|b\nc") == "a|b c"


def test_md_escape_neutralizes_angle_brackets():
    assert sc._md_escape("x</summary><b>") == "x&lt;/summary&gt;&lt;b&gt;"


def test_md_escape_neutralizes_markdown_link_syntax():
    assert sc._md_escape("[x](https://e)") == "&#91;x&#93;(https://e)"


def test_md_escape_neutralizes_an_entity_a_name_spells():
    """`&` is escaped before the other replacements, and only where it starts an entity.

    Mutations: drop the `&` escape -- `&#91;` reaches the comment and renders `[`; move it last
    -- the `&#91;` the `[` escape wrote becomes `&amp;#91;`; escape every `&` -- `&&` is lost.
    """
    assert sc._md_escape("&#91;x&lt;&amp;[a && b]") == (
        "&amp;#91;x&amp;lt;&amp;amp;&#91;a && b&#93;"
    )


CHECKS = {
    "shipmate / plan / dev-eu / stacks/app": {"html_url": "https://ck/app-eu"},
    "shipmate / plan / dev-us / stacks/db": {"html_url": "https://ck/db-us"},
}
RUN_URL = "https://gh/run/1"


def test_caller_prefix_is_the_entry_and_plan_job_names():
    """The consumer's entry job id and `entry.yml`'s plan job id are contract literals, restated
    here rather than imported.

    Reddens on any edit to apply-gate's `CALLER_PREFIX` -- the whole value is compared against
    a hand-written constant.
    """
    assert sc.ag.CALLER_PREFIX == "shipmate / plan / "


def test_check_url_resolves_by_env_and_stack_with_run_url_fallback():
    """Reddens on `CALLER_PREFIX = ""` or `"plan/"`: the prefixed name misses."""
    assert sc.check_url(_cell(), CHECKS, RUN_URL) == "https://ck/app-eu"
    assert sc.check_url(_cell(environment="prod"), CHECKS, RUN_URL) == RUN_URL


def test_check_url_ignores_an_unprefixed_check_and_falls_back_to_the_run_url():
    """A plan check named outside the entry job, such as a run's from before the entry point,
    degrades every plan link to the run URL.

    The old two-segment name is not a match, so this reddens on `CALLER_PREFIX = ""`
    for the reason the constant exists, not on a plain absent-name miss.
    """
    cell = _cell(stack="a", environment="dev")
    assert sc.check_url(
        cell, {"shipmate / plan / dev / a": {"html_url": "https://ck/a"}}, RUN_URL
    ) == ("https://ck/a")
    assert sc.check_url(cell, {"dev / a": {"html_url": "https://ck/a"}}, RUN_URL) == RUN_URL
    assert sc.check_url(cell, {"plan / dev / a": {"html_url": "https://ck/a"}}, RUN_URL) == RUN_URL


SHA = "0123456789abcdef0123456789abcdef01234567"
HINT = "Comment `shipmate help` for the available commands."
FOOT = f"[comment run](https://gh/run/1). {HINT}"
#: `provenance(SHA)` under `_run_context`, hand-written.
AT = (
    "at [0123456](https://gh/o/r/commit/0123456789abcdef0123456789abcdef01234567) "
    "in [run #7](https://gh/run/1)"
)
#: `provenance(SHA, current_run_url())` under `_run_context`, which is what `main` renders.
MAIN_AT = (
    "at [0123456](https://gh/o/r/commit/0123456789abcdef0123456789abcdef01234567) "
    "in [run #7](https://gh/o/r/actions/runs/1)"
)
HEAD = "<!-- shipmate:summary -->\n### shipmate plan\n\n"


def test_worst_orders_circles_worst_first():
    """Mutation: reversing `CIRCLES` reddens every case."""
    assert sc.CIRCLES == ("🔴", "🟠", "🟡", "⚪", "🟢")
    assert sc.worst(["🟢", "🟡", "⚪"]) == "🟡"
    assert sc.worst(["🟢", "🔴", "🟠"]) == "🔴"
    assert sc.worst([]) == "🟢"


def test_link_attribute_escapes_the_url():
    """Mutation: dropping `quote=True` leaves the `"` raw, closing the attribute."""
    assert sc.link('https://x/?a="b"&c=1', "plan") == (
        '<a href="https://x/?a=&quot;b&quot;&amp;c=1">plan</a>'
    )


def test_cell_line_without_a_url_ends_at_the_state():
    """Mutation: emitting `link(url or "", text)` unconditionally appends `<a href="">`."""
    assert sc.cell_line("🟢", "a", "dev", "no changes") == "🟢 a (dev): no changes"
    assert sc.cell_line("🟡", "a", "dev", "+1 ~0 -0", "https://u", "logs") == (
        '🟡 a (dev): +1 ~0 -0 <a href="https://u">logs</a>'
    )


def test_cell_line_escapes_author_controlled_names():
    """Mutation: dropping `_md_escape` from either name lets it close `<summary>` or form a
    link."""
    assert sc.cell_line("🟢", "x</summary>[a](b)", "e<v>", "no changes") == (
        "🟢 x&lt;/summary&gt;&#91;a&#93;(b) (e&lt;v&gt;): no changes"
    )


def test_cell_line_without_an_env_names_none():
    """A line under its environment's heading. Mutation: rendering `({_md_name(env)})` for a
    None `env` -- `(None)`."""
    assert sc.cell_line("🟢", "a", None, "no changes", "https://u", "plan") == (
        '🟢 a: no changes <a href="https://u">plan</a>'
    )


def test_env_heading_names_the_env_its_cell_count_and_tally():
    """Mutations: `_md_escape` for `_md_name` -- a live `@v`; always `cells` -- the one-cell
    case, red."""
    assert sc.env_heading("e@v<x>", 3, "1 changed") == (
        "#### e@<!-- -->v&lt;x&gt;: 3 cells, 1 changed"
    )
    assert sc.env_heading("dev", 1, "0 changed") == "#### dev: 1 cell, 0 changed"


def test_cell_line_names_mention_nobody():
    """Mutation: `_md_escape` for `_md_name` on the stack in `cell_line` -- a live `@acme`.
    Mutation: the same on the env -- a live `@v`."""
    assert sc.cell_line("🟡", "@acme/ops/y", "e@v", "+1 ~0 -0") == (
        "🟡 @<!-- -->acme/ops/y (e@<!-- -->v): +1 ~0 -0"
    )


def test_header_forms():
    """Mutations: dropping `_md_escape` reddens the escaped-environment case; keeping `env` when
    `verb` is empty reddens the empty-verb-with-env case."""
    assert sc.header("plan") == "### shipmate plan"
    assert sc.header("apply", "x<y>") == "### shipmate apply x&lt;y&gt;"
    assert sc.header("apply", "dev-eu") == "### shipmate apply dev-eu"
    assert sc.header("") == "### shipmate"
    assert sc.header("", "dev-eu") == "### shipmate"


def test_provenance_links_a_valid_sha_and_names_anything_else_unknown():
    """Mutations: `sha[:8]` reddens the valid case; replacing the hex check with `if sha`
    reddens the uppercase case; dropping the run link from the unknown form reddens both
    unknown cases; reading the run link from the environment instead of `run_url` reddens
    every case."""
    unknown = "at an unknown commit in [run #7](https://gh/run/1)"
    assert sc.provenance(SHA, RUN_URL) == AT
    assert sc.provenance("", RUN_URL) == unknown
    assert sc.provenance(SHA.upper(), RUN_URL) == unknown


def test_footer_hint_shows_under_every_circle_but_green():
    """Mutations: returning `FOOTER_HINT` unconditionally reddens the 🟢 case; inverting the
    circle test (`!=`) reddens every case."""
    assert sc.footer_hint("🟢") == ""
    for circle in ("🔴", "🟠", "🟡", "⚪"):
        assert sc.footer_hint(circle) == HINT


def test_footer_with_and_without_the_help_hint():
    assert sc.footer(RUN_URL) == FOOT
    assert sc.footer(RUN_URL, hint=False) == "[comment run](https://gh/run/1)"


def test_verdict_of_zero_cells_is_nothing_planned():
    """Mutation: dropping the empty-cells branch in `verdict` renders `🟢 no changes`."""
    assert sc.verdict([], SHA, RUN_URL) == (
        "⚪ nothing planned at [0123456](https://gh/o/r/commit/"
        "0123456789abcdef0123456789abcdef01234567) in [run #7](https://gh/run/1)"
    )


def test_verdict_of_one_unchanged_cell_is_no_changes():
    """Mutation: `if not cells` -> `if not any(c["changed"] for c in cells)` renders
    `⚪ nothing planned`."""
    assert sc.verdict([_cell(changed=False)], SHA, RUN_URL) == (
        "🟢 no changes at [0123456](https://gh/o/r/commit/"
        "0123456789abcdef0123456789abcdef01234567) in [run #7](https://gh/run/1)"
    )


def test_verdict_reads_the_cells_only():
    """Mutation: counting every cell as changing (`n = len(cells)`) renders `3 of 3`."""
    unchanged = _cell(changed=False)
    assert sc.verdict([unchanged, unchanged], SHA, RUN_URL) == f"🟢 no changes {AT}"
    assert (
        sc.verdict([unchanged, _cell(), unchanged], SHA, RUN_URL) == f"🟡 1 of 3 cells change {AT}"
    )
    assert sc.verdict([_cell()], SHA, RUN_URL) == f"🟡 1 of 1 cells change {AT}"


_BARE_APP = '🟡 stacks/app (dev-eu): +1 ~0 -0 <a href="https://ck/app-eu">plan</a>'


def test_render_section_full_plan_in_diff_fence():
    s = sc.render_section(_BARE_APP, "  + resource added", 10_000)
    assert s == (
        f"<details><summary>{_BARE_APP}</summary>\n\n```diff\n+   resource added\n```\n</details>"
    )


def test_render_section_truncates_to_limit_with_a_checks_tab_link():
    """Mutation: link the cell's check URL (the bare line's `href`) in the trailer -- red."""
    plan = "\n".join(f"  + resource_{i}" for i in range(5_000))
    s = sc.render_section(_BARE_APP, plan, 3_000)
    assert len(s) <= 3_000
    assert s.startswith(f"<details><summary>{_BARE_APP}</summary>\n\n```diff\n+   resource_0\n")
    assert s.endswith(
        "\n```\n\n_Truncated; see the cell's apply check in [the Checks "
        "tab](https://gh/o/r/pull/5/checks)._\n</details>"
    )


def test_render_section_degrades_to_the_bare_line_when_first_line_exceeds_room():
    # A single line longer than the truncated slice has no newline to cut at, so it degrades to
    # the bare line rather than emit a mid-line-truncated fence.
    assert sc.render_section(_BARE_APP, "x" * 5_000, 3_000) == _BARE_APP


def test_render_section_bare_line_when_limit_tiny_or_plan_missing():
    assert sc.render_section(_BARE_APP, "  + x", 250) == _BARE_APP
    assert sc.render_section(_BARE_APP, None, 10_000) == _BARE_APP


def test_a_fold_out_has_a_blank_line_on_both_sides_and_bare_lines_one_newline():
    """Mutation: joining every section with one newline keeps the next line inside the
    `<details>` HTML block, where its link renders literally. Mutation: appending
    `footer(run_url)` as the body's last part reddens it: a plan comment has no footer."""
    cells = [
        (_cell(), "  + one"),
        (_cell(changed=False, stack="stacks/db"), None),
        (_cell(changed=False, stack="stacks/dns"), None),
    ]
    assert sc.build_comment(cells, CHECKS, RUN_URL, SHA)[0] == (
        HEAD + f"🟡 1 of 3 cells change {AT}\n\n"
        "#### dev-eu: 3 cells, 1 changed\n\n"
        f"<details><summary>{_bare_app('https://ck/app-eu')}</summary>\n\n```diff\n+   one\n```\n"
        "</details>\n\n"
        '🟢 stacks/db: no changes <a href="https://gh/run/1">plan</a>\n'
        '🟢 stacks/dns: no changes <a href="https://gh/run/1">plan</a>'
    )


#: The command section, hand-written: never `sc.commands({})`, which would pass whatever the
#: module says.
COMMANDS = (
    "<details><summary>shipmate commands</summary>\n\n"
    "Comment `shipmate apply` to apply this plan.\n\n"
    "Comment `shipmate help` for every command.\n\n"
    "</details>"
)
_ONE_CHANGED = [(_cell(), "  + one"), (_cell(changed=False, stack="stacks/db"), None)]
_ONE_CHANGED_BODY = (
    HEAD + f"🟡 1 of 2 cells change {AT}\n\n"
    "#### dev-eu: 2 cells, 1 changed\n\n"
    f"<details><summary>{_bare_app('https://ck/app-eu')}</summary>\n\n```diff\n+   one\n```\n"
    "</details>\n\n"
    '🟢 stacks/db: no changes <a href="https://gh/run/1">plan</a>'
)


def test_the_command_section_ends_a_plan_body_with_a_changed_cell():
    """Mutation: put the section ahead of the cells instead of after them -- red."""
    assert sc.build_comment(_ONE_CHANGED, CHECKS, RUN_URL, SHA, hints=True) == (
        _ONE_CHANGED_BODY + "\n\n" + COMMANDS,
        False,
        False,
    )


def test_the_command_section_needs_hints():
    """Mutation: drop `hints` from the condition -- the section shows, red."""
    assert sc.build_comment(_ONE_CHANGED, CHECKS, RUN_URL, SHA)[0] == _ONE_CHANGED_BODY


def test_a_plan_body_with_no_changed_cell_carries_no_command_section():
    """Nothing to apply, so nothing to invite. Mutation: drop the changed-cell condition -- the
    section shows, red."""
    cells = [(_cell(changed=False), None)]
    assert sc.build_comment(cells, {}, RUN_URL, SHA, hints=True)[0] == (
        HEAD + f"🟢 no changes {AT}\n\n"
        "#### dev-eu: 1 cell, 0 changed\n\n"
        '🟢 stacks/app: no changes <a href="https://gh/run/1">plan</a>'
    )


def test_the_command_section_yields_silently_near_the_size_budget(capsys):
    """A body 10 characters under SIZE_BUDGET has no room for the section, which leaves no
    warning and shrinks no cell.

    Mutation: measure against `HARD_CAP` instead of `SIZE_BUDGET` -- the section shows, red."""
    cells = [(_cell(), None)]
    cells += [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(125)]
    pad = sc.SIZE_BUDGET - 10 - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    cells[1][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(without) == sc.SIZE_BUDGET - 10
    capsys.readouterr()
    assert sc.build_comment(cells, {}, RUN_URL, SHA, hints=True) == (without, False, False)
    assert capsys.readouterr().out == ""


def test_the_command_section_never_shrinks_a_cut_plan():
    """A plan cut against SIZE_BUDGET keeps every character it has without hints, and the
    section yields to it.

    Mutation: add `len(commands({})) + 2` to `reserve` when `hints` -- the plan is cut
    shorter and the section shows, red."""
    cells = [(_cell(), "\n".join(f"  + r{i:04}{'x' * 20}" for i in range(3000)))]
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert (
        "_Truncated; see the cell's apply check in [the Checks tab](https://gh/o/r/pull/5/checks)._"
    ) in without
    assert sc.build_comment(cells, {}, RUN_URL, SHA, hints=True) == (without, False, False)


def _with_evict(*lines):
    """`COMMANDS` with the hand-written evict `lines` before the help line."""
    return COMMANDS.replace(
        "Comment `shipmate help`", "".join(f"{x}\n\n" for x in lines) + "Comment `shipmate help`"
    )


_EVICT_12 = (
    "Once the apply and auto runs of #12 have ended, comment `shipmate unlock dev-eu "
    "--evict` to "
    "release the locks #12 holds; applying this pull "
    "request after that may overwrite what #12 applied to dev-eu."
)
_EVICT_12_UNKNOWN = (
    "Once the apply and auto runs of #12 have ended, comment `shipmate unlock dev-eu "
    "--evict` to "
    "release the locks #12 and an unknown holder "
    "hold; applying this pull request after that may overwrite what they applied to dev-eu."
)
_EVICT_PROD_3 = (
    "Once the apply and auto runs of #3 have ended, comment `shipmate unlock prod --evict` "
    "to "
    "release the locks #3 holds; applying this pull "
    "request after that may overwrite what #3 applied to prod."
)


def test_the_command_section_without_a_locked_cell_is_unchanged():
    """Mutation: always add an evict line (`sorted({**locked, "dev-eu": [1]}.items())`) --
    red."""
    assert sc.commands({}) == COMMANDS


def test_the_command_section_names_the_evict_command_for_a_locked_environment():
    """Mutations: drop the evict line from `commands` -- red; drop the overwrite clause from
    `_evict_line` -- red."""
    locks = {"stacks/app / dev-eu": 12}
    without = sc.build_comment(_LOCK_CELLS, CHECKS, RUN_URL, SHA, locks=locks)[0]
    assert sc.build_comment(_LOCK_CELLS, CHECKS, RUN_URL, SHA, hints=True, locks=locks) == (
        without + "\n\n" + _with_evict(_EVICT_12),
        False,
        False,
    )


def test_the_command_section_names_each_locked_environment_once_sorted():
    """Two locked cells in `dev-eu` (#12 and an unknown holder), one in `prod`. Mutation:
    `sorted(locked.items(), reverse=True)` -- red."""
    cells = [*_LOCK_CELLS, (_cell(environment="prod"), None)]
    locks = {"stacks/app / dev-eu": 12, "stacks/db / dev-eu": None, "stacks/app / prod": 3}
    body = sc.build_comment(cells, CHECKS, RUN_URL, SHA, hints=True, locks=locks)[0]
    assert body.endswith("\n\n" + _with_evict(_EVICT_12_UNKNOWN, _EVICT_PROD_3))


def test_the_evict_line_names_two_and_three_holders_ascending():
    """Mutations: `sorted(..., reverse=True)` over the known holders -- red; join every name
    with `, ` (no ` and `) -- red; `holds` and the holder's name for every count -- red."""
    assert sc.commands({"dev-eu": [9, 5, 9]}) == _with_evict(
        "Once the apply and auto runs of #5 and #9 have ended, comment `shipmate unlock "
        "dev-eu "
        "--evict` to release the locks #5 and #9 hold; applying "
        "this pull request after that may overwrite what they applied to dev-eu."
    )
    assert sc.commands({"dev-eu": [9, 5, 12]}) == _with_evict(
        "Once the apply and auto runs of #5, #9 and #12 have ended, comment `shipmate "
        "unlock "
        "dev-eu --evict` to release the locks #5, #9 and #12 hold; "
        "applying this pull request after that may overwrite what they applied to dev-eu."
    )


def test_the_evict_line_names_an_unknown_holder_after_the_known_ones():
    """`None` first in the holders, so a sort over every holder would raise. Mutations: put the
    unknown holder first -- red; drop the unknown holder -- red."""
    assert sc.commands({"dev-eu": [None, 12, None]}) == _with_evict(_EVICT_12_UNKNOWN)
    assert sc.commands({"dev-eu": [None]}) == _with_evict(
        "Comment `shipmate unlock dev-eu --evict` to release the locks an unknown holder holds; "
        "applying this pull request after that may overwrite what an unknown holder applied to "
        "dev-eu."
    )


def test_the_evict_line_renders_the_environment_through_md_name_outside_the_code_span():
    """Mutation: render `{env}` instead of `{_md_name(env)}` after `applied to` -- the `@`
    mentions, red."""
    assert sc.commands({"dev@eu": [5]}) == _with_evict(
        "Once the apply and auto runs of #5 have ended, comment `shipmate unlock dev@eu "
        "--evict` "
        "to release the locks #5 holds; applying this "
        "pull request after that may overwrite what #5 applied to dev@<!-- -->eu."
    )


def test_an_environment_with_a_blocking_holder_has_no_evict_line():
    """Evict refuses there: a blocking holder alone, and beside a non-blocking one. `prod`'s
    holder is not blocking and keeps its line. Mutation: ignore `blocked` in `commands` --
    red."""
    cells = [*_LOCK_CELLS, (_cell(environment="prod"), None)]
    kw = {"stacked": {7: (5,)}, "blocking": {7}, "default_branch": "main"}
    only = {"stacks/app / dev-eu": 7, "stacks/app / prod": 3}
    assert _section(cells, locks=only, **kw) == _with_evict(_EVICT_PROD_3)
    mixed = {"stacks/app / dev-eu": 7, "stacks/db / dev-eu": 12, "stacks/app / prod": 3}
    assert _section(cells, locks=mixed, **kw) == _with_evict(_EVICT_PROD_3)


def test_an_environment_with_a_blocking_unknown_holder_has_no_evict_line():
    """`cell-lock` decides an unknown holder blocks (its walk ran out of pages). Mutation: pass
    `stacked` in place of `blocking` to `blocked_envs` -- dev-eu renders its line, red."""
    cells = [*_LOCK_CELLS, (_cell(environment="prod"), None)]
    locks = {"stacks/app / dev-eu": 7, "stacks/app / prod": 3}
    unknown = {7: "out of pages"}
    section = _section(cells, locks=locks, unknown=unknown, blocking={7}, default_branch="main")
    assert section == _with_evict(_EVICT_PROD_3)


def test_an_environment_with_a_holder_whose_read_failed_keeps_its_evict_line():
    """A failed read may pass on the eviction's own retried read, so `cell-lock` leaves it out
    of `blocking`. Mutation: pass `blocking | unknown.keys()` to `blocked_envs` -- dev-eu
    loses its line, red."""
    locks = {"stacks/app / dev-eu": 12}
    unknown = {12: "a read failed"}
    section = _section(_LOCK_CELLS, locks=locks, unknown=unknown, default_branch="main")
    assert section == _with_evict(_EVICT_12)


def test_a_blocking_holder_with_no_default_branch_has_no_evict_line():
    """`blocked_envs` trusts `blocking` as `cell-lock` wrote it, whatever the default branch.
    Mutation: skip a holder when `default_branch` is empty -- the line renders, red."""
    locks = {"stacks/app / dev-eu": 12}
    section = _section(_LOCK_CELLS, locks=locks, stacked={12: ()}, blocking={12}, default_branch="")
    assert section == COMMANDS


def test_a_lock_on_an_unchanged_cell_names_no_evict_command():
    """An unchanged cell has nothing to apply, so its lock blocks nothing. Mutation: drop
    `cell["changed"] and` from `_lock_key` -- red."""
    body = sc.build_comment(
        _LOCK_CELLS, CHECKS, RUN_URL, SHA, hints=True, locks={"stacks/dns / dev-eu": 9}
    )[0]
    assert body.endswith("\n\n" + COMMANDS)


#: Hand-written sections for `targeted` environments: every changed environment targeted, then
#: one untargeted and one targeted environment changed.
_ALL_TARGETED = (
    "<details><summary>shipmate commands</summary>\n\n"
    "Comment `shipmate apply dev-eu` to apply dev-eu.\n\n"
    "Comment `shipmate apply prod` to apply prod.\n\n"
    "Comment `shipmate help` for every command.\n\n"
    "</details>"
)
_MIXED_TARGETED = (
    "<details><summary>shipmate commands</summary>\n\n"
    "Comment `shipmate apply` to apply the other environments.\n\n"
    "Comment `shipmate apply prod` to apply prod.\n\n"
    "Comment `shipmate help` for every command.\n\n"
    "</details>"
)


def _section(cells, **kw):
    """The section `build_comment` appends with `hints`, checked against the body without it."""
    without = sc.build_comment(cells, CHECKS, RUN_URL, SHA, **kw)[0]
    body = sc.build_comment(cells, CHECKS, RUN_URL, SHA, hints=True, **kw)[0]
    assert body.startswith(without + "\n\n")
    return body[len(without) + 2 :]


def test_every_changed_environment_targeted_names_each_and_no_bare_apply():
    """Mutation: always emit the bare paragraph -- red."""
    cells = [(_cell(), None), (_cell(environment="prod"), None)]
    assert _section(cells, targeted=["dev-eu", "prod"]) == _ALL_TARGETED


def test_a_targeted_environment_after_a_bare_one_follows_the_bare_line():
    """`prod` (targeted) needs `dev-eu` (bare), so the bare line comes first.

    Mutations: emit the bare paragraph only when `targeted` is empty -- red; put every targeted
    paragraph before the bare one -- red; keep `to apply this plan.` beside a targeted paragraph
    -- red."""
    cells = [(_cell(), None), (_cell(environment="prod"), None)]
    assert _section(cells, targeted=["prod"], order=["dev-eu", "prod"]) == _MIXED_TARGETED


def test_a_targeted_environment_before_a_bare_one_precedes_the_bare_line():
    """`prod` (bare) needs `canary` (targeted), so the canary line comes first.

    Mutation: put the bare paragraph before every targeted one -- red."""
    cells = [(_cell(environment="prod"), None), (_cell(environment="canary"), None)]
    assert _section(cells, targeted=["canary"], order=["canary", "prod"]) == (
        "<details><summary>shipmate commands</summary>\n\n"
        "Comment `shipmate apply canary` to apply canary.\n\n"
        "Comment `shipmate apply` to apply the other environments.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_the_bare_line_appears_once_among_several_bare_environments():
    """`a` and `c` bare around targeted `b`. Mutation: drop the `bare not in lines` check --
    the bare line renders twice, red."""
    cells = [(_cell(environment=e), None) for e in ("a", "b", "c")]
    assert _section(cells, targeted=["b"], order=["a", "b", "c"]) == (
        "<details><summary>shipmate commands</summary>\n\n"
        "Comment `shipmate apply` to apply the other environments.\n\n"
        "Comment `shipmate apply b` to apply b.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_a_targeted_environment_name_renders_through_md_name_outside_the_code_span():
    """Mutation: render `{e}` instead of `{_md_name(e)}` after `to apply` -- the `@` mentions,
    red."""
    assert sc.commands({}, ["dev@eu"], ["dev@eu"]) == (
        "<details><summary>shipmate commands</summary>\n\n"
        "Comment `shipmate apply dev@eu` to apply dev@<!-- -->eu.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_a_targeted_environment_with_no_changed_cell_gets_no_paragraph():
    """Mutation: iterate the `targeted` list instead of the changed environments -- the `prod`
    paragraph renders, red."""
    cells = [(_cell(), None), (_cell(environment="prod", changed=False), None)]
    assert _section(cells, targeted=["prod"]) == COMMANDS


def test_an_empty_targeted_set_renders_todays_section():
    """Detect skipped: `targeted` empty. Mutation: emit the bare paragraph only when an environment
    is targeted -- red."""
    cells = [(_cell(), None), (_cell(environment="prod"), None)]
    assert _section(cells, targeted=[]) == COMMANDS


def test_targeted_paragraphs_follow_the_apply_order_not_the_names():
    """`live` needs `staging`, so `staging` comes first. Mutation: sort the targeted paragraphs by
    name -- `live` first, red."""
    cells = [(_cell(environment="live"), None), (_cell(environment="staging"), None)]
    assert _section(cells, targeted=["live", "staging"], order=["staging", "live"]) == (
        "<details><summary>shipmate commands</summary>\n\n"
        "Comment `shipmate apply staging` to apply staging.\n\n"
        "Comment `shipmate apply live` to apply live.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_a_locked_cell_in_a_targeted_environment_gets_both_paragraphs():
    """The targeted paragraph, then the evict paragraph. Mutation: compute the changed
    environments from the unlocked cells alone -- the targeted paragraph is missing, red."""
    locks = {"stacks/app / dev-eu": 12, "stacks/db / dev-eu": 3}
    assert _section(_LOCK_CELLS, targeted=["dev-eu"], locks=locks) == (
        "<details><summary>shipmate commands</summary>\n\n"
        "Comment `shipmate apply dev-eu` to apply dev-eu.\n\n"
        "Once the apply and auto runs of #3 and #12 have ended, comment `shipmate unlock "
        "dev-eu "
        "--evict` to release the locks #3 and #12 hold; applying "
        "this pull request after that may overwrite what they applied to dev-eu.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_without_an_env_order_environments_sort_by_name(tmp_path):
    """Mutation: dropping `sorted` from the environments `order` does not name -- `prod`, the
    first read, comes first."""
    _write_cell(
        tmp_path,
        _cell(environment="prod"),
        "  + resource\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n",
    )
    _write_cell(
        tmp_path,
        _cell(stack="stacks/db", environment="dev", changed=False),
        "No changes. Your infrastructure matches the configuration.\n",
    )
    checks = {"shipmate / plan / prod / stacks/app": {"html_url": "https://ck/app-prod"}}
    cells = sc.load_cells(str(tmp_path), RUN_URL)
    cells.reverse()
    body = sc.build_comment(cells, checks, RUN_URL, SHA)[0]
    assert body == (
        HEAD + f"🟡 1 of 2 cells change {AT}\n\n"
        "#### dev: 1 cell, 0 changed\n\n"
        '🟢 stacks/db: no changes <a href="https://gh/run/1">plan</a>\n\n'
        "#### prod: 1 cell, 1 changed\n\n"
        '<details><summary>🟡 stacks/app: +1 ~0 -0 <a href="https://ck/app-prod">plan</a>'
        "</summary>\n\n```diff\n+   resource\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n```\n"
        "</details>"
    )


def test_environments_follow_the_env_order_not_their_names():
    """`live` needs `staging`, so detect's order puts the level-1 `live` second although it sorts
    first by name; `extra`, which the order does not name, follows by name.

    Mutation: ignoring `order` in `by_env` (`envs = []`), which sorts every environment by name
    -- `extra` and `live` lead, red."""
    cells = [
        (_cell(stack="stacks/a", environment="live", changed=False), None),
        (_cell(stack="stacks/b", environment="extra", changed=False), None),
        (_cell(stack="stacks/c", environment="staging", changed=False), None),
    ]
    body = sc.build_comment(cells, {}, RUN_URL, SHA, order=["staging", "live"])[0]
    assert body == (
        HEAD + f"🟢 no changes {AT}\n\n"
        "#### staging: 1 cell, 0 changed\n\n"
        '🟢 stacks/c: no changes <a href="https://gh/run/1">plan</a>\n\n'
        "#### live: 1 cell, 0 changed\n\n"
        '🟢 stacks/a: no changes <a href="https://gh/run/1">plan</a>\n\n'
        "#### extra: 1 cell, 0 changed\n\n"
        '🟢 stacks/b: no changes <a href="https://gh/run/1">plan</a>'
    )


def test_a_changed_cell_leads_its_environment():
    """Three unchanged cells sort before `stacks/d` by name; the changed one still comes first.

    Mutation: sorting each environment's cells by stack alone -- `stacks/d` last, red."""
    cells = [(_cell(stack=f"stacks/{s}", changed=False), None) for s in ("a", "b", "c")] + [
        (_cell(stack="stacks/d"), None)
    ]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert body == (
        HEAD + f"🟡 1 of 4 cells change {AT}\n\n"
        "#### dev-eu: 4 cells, 1 changed\n\n"
        '🟡 stacks/d: +1 ~0 -0 <a href="https://gh/run/1">plan</a>\n'
        '🟢 stacks/a: no changes <a href="https://gh/run/1">plan</a>\n'
        '🟢 stacks/b: no changes <a href="https://gh/run/1">plan</a>\n'
        '🟢 stacks/c: no changes <a href="https://gh/run/1">plan</a>'
    )


_BAD_ENV_ORDER = (
    "::warning::env-order is not a JSON list of environment names; the comment orders its "
    "environments by name\n"
)


@pytest.mark.parametrize(
    ("raw", "expected", "out"),
    [
        ("", [], ""),
        ('["b", "a"]', ["b", "a"], ""),
        ("not json", [], _BAD_ENV_ORDER),
        ('{"b": 1}', [], _BAD_ENV_ORDER),
        ('["b", 1]', [], _BAD_ENV_ORDER),
    ],
)
def test_env_names_reads_a_list_of_names_and_warns_on_anything_else(raw, expected, out, capsys):
    """Mutations: dropping the element check -- `["b", 1]` passes; warning on an empty value --
    the first case prints."""
    order_unread = "the comment orders its environments by name"
    assert sc.env_names(raw, "env-order", order_unread) == expected
    assert capsys.readouterr().out == out


def test_zero_cells_render_header_and_verdict_only():
    """Mutation: appending `footer(run_url)` reddens it."""
    assert sc.build_comment([], {}, RUN_URL, SHA)[0] == HEAD + f"⚪ nothing planned {AT}"


def _bare(i):
    return f'🟡 s{i:03}: +1 ~0 -0 <a href="https://gh/run/1">plan</a>'


def _fold_out_rows(body, verdict, heading):
    """The plan rows of the body's first fold-out (cell 0's, truncated), and what follows it."""
    opening = (
        HEAD + f"{verdict}\n\n{heading}\n\n<details><summary>{_bare(0)}</summary>\n\n```diff\n"
    )
    trailer = "\n```\n\n_Truncated; see the cell's apply check in [the Checks tab](https://gh/o/r/pull/5/checks)._\n</details>"
    assert body.startswith(opening)
    rows, rest = body[len(opening) :].split(trailer, 1)
    return rows.split("\n"), rest


def test_a_256_cell_fan_out_of_oversized_plans_keeps_every_cell_line():
    """Every remaining cell's bare line is reserved before a fold-out is sized. Mutation:
    dropping `reserve` from `render_section`'s limit lets cell 0 take the whole budget, and
    the 255 bare lines after it push the body past the hard cap."""
    giant = "  + r\n" * (sc.SIZE_BUDGET // 6 + 1)
    cells = [(_cell(stack=f"s{i:03}"), giant) for i in range(256)]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(body) <= sc.SIZE_BUDGET
    rows, rest = _fold_out_rows(
        body, f"🟡 256 of 256 cells change {AT}", "#### dev-eu: 256 cells, 256 changed"
    )
    assert set(rows) == {"+   r"}
    assert rest == "\n\n" + "\n".join(_bare(i) for i in range(1, 256))


def test_an_early_giant_plan_cannot_drop_a_later_cells_line():
    """Mutation: dropping `reserve` from `render_section`'s limit sizes cell 0 to the whole
    budget, and the later lines push the body past SIZE_BUDGET."""
    cells = [
        (_cell(stack="s000"), "  + r\n" * (sc.SIZE_BUDGET // 6 + 1)),
        (_cell(stack="s001"), "  + x"),
        (_cell(stack="s002", changed=False), None),
    ]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(body) <= sc.SIZE_BUDGET
    rows, rest = _fold_out_rows(
        body, f"🟡 2 of 3 cells change {AT}", "#### dev-eu: 3 cells, 2 changed"
    )
    assert set(rows) == {"+   r"}
    assert rest == ("\n\n" + _bare(1) + '\n🟢 s002: no changes <a href="https://gh/run/1">plan</a>')


def test_headings_are_reserved_before_a_fold_out_is_sized():
    """One giant plan in the first environment, then 300 one-cell environments whose headings
    the fold-out must leave room for.

    Mutation: summing `reserve` over the cell entries alone sizes the fold-out over the headings
    -- the body passes HARD_CAP and `build_comment` refuses, red."""
    cells = [(_cell(stack="s000", environment="a000"), "  + r\n" * (sc.SIZE_BUDGET // 6 + 1))]
    cells += [(_cell(stack="s", environment=f"e{i:03}", changed=False), None) for i in range(300)]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(body) <= sc.SIZE_BUDGET
    assert body.endswith(
        '#### e299: 1 cell, 0 changed\n\n🟢 s: no changes <a href="https://gh/run/1">plan</a>'
    )


def _kinds(body, cells):
    """Per cell of `cells`, which the caller lists in render order: `full` for its fold-out
    without the truncation trailer, `truncated` with it, `bare` for its bare line."""
    kinds, at = [], 0
    for c, _ in cells:
        if c["changed"]:
            line = f'🟡 {c["stack"]}: +1 ~0 -0 <a href="https://gh/run/1">plan</a>'
        else:
            line = f'🟢 {c["stack"]}: no changes <a href="https://gh/run/1">plan</a>'
        at = body.index(line, at)
        opening = f"<details><summary>{line}</summary>"
        if body[: at + len(line) + len("</summary>")].endswith(opening):
            end = body.index("</details>", at)
            kinds.append("truncated" if "_Truncated; see" in body[at:end] else "full")
            at = end
        else:
            kinds.append("bare")
            at += len(line)
    return kinds


def test_every_changed_environment_gets_a_fold_out_before_any_gets_a_second():
    """Three changed environments with 19, 6 and 1 changed cells, and one with an unchanged
    cell. Each plan fits a third of the free room, not a quarter, so a share counted over the
    three changed environments holds one and a share counted over all four does not.

    Mutations: a single greedy pass (pass 1 deleted) folds dev-eu's first cells out and leaves
    dev-us and prod-eu `bare`; `n` counting every environment, `qa` included, truncates the
    three first cells; deleting pass 2 leaves dev-eu's second cell `bare`."""
    plan = "  + r\n" * 2667
    cells = (
        [(_cell(stack=f"s{i:02}", environment="dev-eu"), plan) for i in range(19)]
        + [(_cell(stack=f"s{i:02}", environment="dev-us"), plan) for i in range(6)]
        + [(_cell(stack="s00", environment="prod-eu"), plan)]
        + [(_cell(stack="s00", environment="qa", changed=False), None)]
    )
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert _kinds(body, cells) == (
        ["full", "truncated"] + ["bare"] * 17 + ["full"] + ["bare"] * 5 + ["full", "bare"]
    )


def test_fold_outs_keep_comment_order_when_sized_out_of_it():
    """Pass 1 sizes `b`'s first cell before `a`'s unchanged cell, and each fold-out still
    renders under its own heading.

    Mutation: appending sections in sizing order (pass-1 cells, then the rest) instead of
    assigning them by entry index reddens it."""
    cells = [
        (_cell(stack="s1", environment="a"), "  + x"),
        (_cell(stack="s2", environment="a", changed=False), None),
        (_cell(stack="s1", environment="b"), "  + y"),
    ]
    assert sc.build_comment(cells, {}, RUN_URL, SHA)[0] == (
        HEAD + f"🟡 2 of 3 cells change {AT}\n\n"
        "#### a: 2 cells, 1 changed\n\n"
        '<details><summary>🟡 s1: +1 ~0 -0 <a href="https://gh/run/1">plan</a></summary>\n\n'
        "```diff\n+   x\n```\n</details>\n\n"
        '🟢 s2: no changes <a href="https://gh/run/1">plan</a>\n\n'
        "#### b: 1 cell, 1 changed\n\n"
        '<details><summary>🟡 s1: +1 ~0 -0 <a href="https://gh/run/1">plan</a></summary>\n\n'
        "```diff\n+   y\n```\n</details>"
    )


def test_a_share_a_fold_out_leaves_unspent_goes_to_a_truncated_one():
    """`a`'s first changed cell has no plan text and stays bare; `a`'s second takes its share of
    about 29,800 characters in pass 1, then grows in pass 2 by what `b`'s tiny plan left, past
    40,000 characters and within SIZE_BUDGET.

    Mutations: pass 2 skipping truncated fold-outs cuts that fold-out under 40,000 characters;
    pass 2 growing a cell by `share` instead of `free` pushes the body past SIZE_BUDGET."""
    cells = [
        (_cell(stack="s1", environment="a"), None),
        (_cell(stack="s2", environment="a"), "  + r\n" * (sc.SIZE_BUDGET // 6 + 1)),
        (_cell(stack="s1", environment="b"), "  + x"),
    ]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert _kinds(body, cells) == ["bare", "truncated", "full"]
    start = body.index('<details><summary>🟡 s2: +1 ~0 -0 <a href="https://gh/run/1">')
    assert body.index("</details>", start) - start > 40_000
    assert len(body) <= sc.SIZE_BUDGET


def test_a_first_cell_its_share_truncated_grows_by_what_is_left():
    """`a`'s giant plan is truncated at its share of about 29,800 characters in pass 1, and `b`'s
    tiny plan leaves the rest of its share free, so pass 2 grows `a`'s fold-out until the body
    sits within one six-character plan row of SIZE_BUDGET, less the four separator characters
    the budget counts and the body does not carry.

    Mutation: pass 2 skipping truncated fold-outs (re-rendering bare lines only) leaves the
    body near 30,000 characters."""
    cells = [
        (_cell(stack="s1", environment="a"), "  + r\n" * (sc.SIZE_BUDGET // 6 + 1)),
        (_cell(stack="s1", environment="b"), "  + x"),
    ]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert _kinds(body, cells) == ["truncated", "full"]
    assert sc.SIZE_BUDGET - 4 - 6 < len(body) <= sc.SIZE_BUDGET - 4


def test_the_share_goes_to_the_first_changed_cell_with_plan_text():
    """`b`'s first changed cell has no plan text, so `b`'s share goes to its second changed
    cell, whose plan fits a share but not the room `a`'s giant plan leaves after it in pass 2.

    Mutation: picking each environment's first changed cell by position, plan text or not,
    leaves `b`'s second cell `bare`."""
    cells = [
        (_cell(stack="s1", environment="a"), "  + r\n" * (sc.SIZE_BUDGET // 6 + 1)),
        (_cell(stack="s1", environment="b"), None),
        (_cell(stack="s2", environment="b"), "  + y\n" * 2000),
    ]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert _kinds(body, cells) == ["truncated", "bare", "full"]


def test_a_share_too_small_for_a_fold_out_fills_in_comment_order():
    """100 changed environments leave each a share under `MIN_PLAN_CHARS` of plan room, so pass
    1 keeps every first cell bare and pass 2 folds out the first in comment order, as a single
    greedy pass does.

    Mutation: pass 2 skipping the cells pass 1 visited leaves all 100 `bare`."""
    giant = "  + r\n" * (sc.SIZE_BUDGET // 6 + 1)
    cells = [(_cell(stack="s", environment=f"e{i:03}"), giant) for i in range(100)]
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert _kinds(body, cells) == ["truncated"] + ["bare"] * 99


def test_pass_2_stops_once_less_than_min_plan_chars_is_left():
    """Pass 1 leaves `- a` bare, its room under `MIN_PLAN_CHARS`, and the leftover is still under
    it, so pass 2 grows nothing.

    Mutation: deleting pass 2's `free < MIN_PLAN_CHARS` stop folds `- b` out in full."""
    entries = [
        ("- a", {"environment": "e", "changed": True}, "  + a\n" * 200),
        ("- b", {"environment": "e", "changed": True}, "  + b\n" * 2),
    ]
    assert sc._fold_outs(entries, sc.MIN_PLAN_CHARS - 3) == ["- a", "- b"]


def test_the_footer_hint_points_at_the_command_list_and_not_at_doctor():
    """The hint is a pointer to the command list, not a report of doctor's output, so no
    comment carrying it gains a coupling to doctor. Mutation: naming `shipmate doctor` in
    `FOOTER_HINT` reddens it."""
    assert sc.FOOTER_HINT == HINT


def test_no_line_of_the_comment_is_itself_a_shipmate_command():
    """The comment ships on every plan run. A line matching the command grammar would make it a
    shipmate command; the `[bot]` loop guard would ignore it, but relying on that alone is one
    deletion away from a retrigger loop. Only the auto line of an environment named `shipmate`
    starts with `shipmate`; its own test pins it.

    Mutations: start a line of `commands` with `shipmate apply`, its evict line with
    `shipmate unlock`, or `auto_follows_line` with `shipmate` -- red."""
    cp = load_script("comment-parse")
    cells = [(_cell(), "  + one"), (_cell(changed=False, stack="b"), None)]
    auto = sc.auto_line([c for c, _ in cells], ["dev-eu"], {}, **_AUTOPLAN | {"action": "reopened"})
    body = sc.build_comment(
        cells,
        {},
        RUN_URL,
        SHA,
        hints=True,
        locks={"stacks/app / dev-eu": 1},
        auto=auto,
        autos=["dev-eu"],
    )[0]
    assert "--evict" in body
    assert "applies on its own" in body
    assert auto in body.splitlines()
    for line in body.splitlines():
        assert not cp._SHIPMATE_LINE.match(line.strip()), line


def test_build_comment_fails_loud_when_even_the_cell_lines_overflow():
    long_name = "s" * 400
    cells = [(_cell(stack=f"stacks/{long_name}{i:03}"), "  + r") for i in range(300)]
    with pytest.raises(SystemExit, match="comment cap"):
        sc.build_comment(cells, {}, RUN_URL, SHA)[0]


_LEAD = (
    "⚪ {} changed stack(s) carry neither an env/* tag nor shipmate/local and are not "
    "managed by shipmate"
)


def _named(count, *paths):
    """build-matrix's `unmanaged` output, parsed."""
    return {"count": count, "paths": list(paths)}


_NO_ROOM = (
    "::warning::the plan comment's cell lines leave no room under the 65,536-char comment cap "
    "for the unmanaged stacks line; it was left out\n"
)


def test_a_pull_request_changing_only_an_unmanaged_stack_names_it_under_the_verdict():
    """Zero cells still render the line, each path escaped as a cell line's stack is.

    Mutation: dropping the line when `cells` is empty reddens it."""
    assert sc.build_comment([], {}, RUN_URL, SHA, _named(1, "stacks/[new]")) == (
        HEAD + f"⚪ nothing planned {AT}\n\n" + _LEAD.format(1) + ": stacks/&#91;new&#93;",
        True,
        False,
    )


def test_the_doctor_line_sits_under_the_verdict_above_the_unmanaged_line():
    """Mutation: put the line after the unmanaged line -- red."""
    assert sc.build_comment([], {}, RUN_URL, SHA, _named(1, "stacks/x"), None, 2) == (
        HEAD
        + f"⚪ nothing planned {AT}\n\n"
        + "⚠️ shipmate doctor found 2 warning(s) beyond repository settings and the engine release "
        "check in this run: see [the run](https://gh/run/1)\n\n" + _LEAD.format(1) + ": stacks/x",
        True,
        False,
    )


def test_the_doctor_line_yields_to_cell_lines_near_the_hard_cap(capsys):
    """Mutation: leave the doctor line out of the HARD_CAP pre-check -- the refusal raises."""
    cells = [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(130)]
    pad = sc.HARD_CAP - 10 - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    cells[0][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    capsys.readouterr()
    assert sc.build_comment(cells, {}, RUN_URL, SHA, None, None, 1) == (without, False, False)
    assert capsys.readouterr().out == (
        "::warning::the plan comment's cell lines leave no room under the 65,536-char comment "
        "cap for the shipmate doctor warnings line; it was left out\n"
    )


@pytest.mark.parametrize(("raw", "line"), [("", False), ("0", False), ("x", False), ("3", True)])
def test_main_renders_the_doctor_line_from_the_doctor_warnings_count(
    tmp_path, monkeypatch, raw, line
):
    """Anything but a positive count renders no line.

    Mutation: render the line when the count is 0 -- red (the empty and `0` cases).
    Mutation: `int(warnings)` without the `isdecimal` guard -- red (`x` crashes)."""
    monkeypatch.setenv("SHIPMATE_DOCTOR_WARNINGS", raw)
    _run_main(tmp_path, monkeypatch, [])
    doctor = (
        "\n\n⚠️ shipmate doctor found 3 warning(s) beyond repository settings and the engine "
        "release check in this run: see [the run](https://gh/o/r/actions/runs/1)"
    )
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        HEAD + f"⚪ nothing planned {MAIN_AT}" + (doctor if line else "")
    )


_LOST_LEAD = (
    "⚪ {} stack / environment pair(s) lost their env/* tag in this pull request and are no "
    "longer planned or applied"
)


def test_the_lost_pairs_line_follows_the_unmanaged_line_and_mentions_nobody():
    """Each name is escaped, and an empty HTML comment follows each `@` so a path cannot
    mention a user or team.

    Mutation: drop the lost line from `build_comment` -- it is missing.
    Mutation: `_md_escape` for `_md_name` in `names_line` -- both lines carry a live `@acme`."""
    lost = {"count": 12, "pairs": ["@acme/ops/y / prod", *(f"s{i:02} / dev" for i in range(9))]}
    assert sc.build_comment([], {}, RUN_URL, SHA, _named(1, "@acme/admins/x"), lost) == (
        HEAD
        + f"⚪ nothing planned {AT}\n\n"
        + _LEAD.format(1)
        + ": @<!-- -->acme/admins/x\n\n"
        + _LOST_LEAD.format(12)
        + ": @<!-- -->acme/ops/y / prod, s00 / dev, s01 / dev, s02 / dev, s03 / dev, s04 / dev, "
        "s05 / dev, s06 / dev, s07 / dev, s08 / dev, and 2 more",
        True,
        True,
    )


def test_the_lost_pairs_line_names_none_when_none_fits():
    """Mutation: name `paths` in the fixed sentence whatever the key -- it says paths."""
    lost = {"count": 1, "pairs": ["p" * 3000]}
    assert sc.names_line(lost, "pairs", sc.LOST_LEAD) == (
        _LOST_LEAD.format(1) + "; their pairs are too long to list here."
    )


def test_the_two_unmanaged_name_caps_are_equal():
    """The producer's cap and the shape check's cap are one value written twice. Mutation:
    `UNMANAGED_NAMES = 9` in either script."""
    assert sc.UNMANAGED_NAMES == load_script("build-matrix").UNMANAGED_NAMES == 10


def test_the_unmanaged_line_names_ten_paths_and_counts_the_rest():
    """The count comes from `count`, not from the ten paths carried.
    Mutation: `more = len(paths) - len(names)` reddens it."""
    assert sc.names_line(
        _named(12, *(f"s{i:02}" for i in range(10))), "paths", sc.UNMANAGED_LEAD
    ) == (_LEAD.format(12) + ": s00, s01, s02, s03, s04, s05, s06, s07, s08, s09, and 2 more")
    assert sc.names_line(_named(0), "paths", sc.UNMANAGED_LEAD) == ""
    assert sc.names_line(None, "paths", sc.UNMANAGED_LEAD) == ""


def test_the_unmanaged_line_counts_the_paths_build_matrix_left_out():
    """`count` covers paths the output does not carry. Mutation: count `paths` instead of
    reading `count` -- the line says 3 and names no rest."""
    assert sc.names_line(_named(25, "a", "b", "c"), "paths", sc.UNMANAGED_LEAD) == (
        _LEAD.format(25) + ": a, b, c, and 22 more"
    )


def test_the_unmanaged_line_stops_at_its_character_cap():
    """Mutation: removing the character cap reddens it."""
    line = sc.names_line(
        _named(11, "a" * 400, "b" * 400, *["c" * 3000] * 8), "paths", sc.UNMANAGED_LEAD
    )
    assert line == _LEAD.format(11) + ": " + "a" * 400 + ", " + "b" * 400 + ", and 9 more"
    assert len(line) <= sc.UNMANAGED_LINE_CAP


def test_the_unmanaged_line_names_no_path_when_none_fits():
    """Mutation: joining the empty name list (renders `: , and 10 more`) reddens it."""
    assert sc.names_line(_named(10, *["p" * 3000] * 10), "paths", sc.UNMANAGED_LEAD) == (
        _LEAD.format(10) + "; their paths are too long to list here."
    )


def test_the_unmanaged_line_is_counted_before_a_fold_out_is_sized():
    """The line sits in the head, so `used` holds it before any fold-out is sized: the truncated
    fold-out's limit shrinks by exactly `len(line) + 2`, the length the body gains, and
    `render_section` cuts the plan at a row boundary (six characters a row here). The two bodies
    therefore differ by less than one row.

    Mutation: leaving the line out of `used` reddens it (the bodies differ by `len(line) + 2`)."""
    cells = [(_cell(stack="s000"), "  + r\n" * (sc.SIZE_BUDGET // 6 + 1))]
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    body = sc.build_comment(cells, {}, RUN_URL, SHA, _named(1, "stacks/unmanaged"))[0]
    line = _LEAD.format(1) + ": stacks/unmanaged"
    assert body.startswith(
        HEAD + f"🟡 1 of 1 cells change {AT}\n\n{line}\n\n#### dev-eu: 1 cell, 1 changed\n\n"
        "<details>"
    )
    assert len(without) <= sc.SIZE_BUDGET and len(body) <= sc.SIZE_BUDGET
    assert abs(len(body) - len(without)) < 6


def test_the_unmanaged_line_yields_to_cell_lines_near_the_hard_cap(capsys):
    """The line is omitted with one warning, so "cell lines alone exceed" keeps one cause.

    Mutation: always adding the line raises that refusal."""
    cells = [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(130)]
    pad = sc.HARD_CAP - 10 - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    assert pad > 0
    cells[0][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(without) == sc.HARD_CAP - 10
    capsys.readouterr()
    assert sc.build_comment(cells, {}, RUN_URL, SHA, _named(1, "stacks/unmanaged")) == (
        without,
        False,
        False,
    )
    assert capsys.readouterr().out == _NO_ROOM


def test_the_unmanaged_line_yields_near_the_hard_cap_across_many_environments(capsys):
    """130 one-cell environments: each heading's blank lines are part of the body, so the
    pre-check must count them.

    Mutation: `"\\n".join(bares)` for `_join(bares)` in the pre-check undercounts two characters
    per heading, keeps the line and raises "cell lines alone exceed", red."""
    cells = [
        (_cell(stack=f"stacks/{'s' * 400}", environment=f"e{i:03}", changed=False), None)
        for i in range(130)
    ]
    pad = sc.HARD_CAP - 10 - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    assert pad > 0
    cells[0][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(without) == sc.HARD_CAP - 10
    capsys.readouterr()
    assert sc.build_comment(cells, {}, RUN_URL, SHA, _named(1, "stacks/unmanaged")) == (
        without,
        False,
        False,
    )
    assert capsys.readouterr().out == _NO_ROOM


def test_load_cells_reads_json_and_plan_text_sorted(tmp_path):
    a = tmp_path / "cell-summary.dev-us.stacks-db"
    a.mkdir()
    (a / "cell.json").write_text(json.dumps(_cell(stack="stacks/db", environment="dev-us")))
    (a / "plan.txt").write_text("  + db")
    b = tmp_path / "cell-summary.dev-eu.stacks-app"
    b.mkdir()
    (b / "cell.json").write_text(json.dumps(_cell()))
    cells = sc.load_cells(str(tmp_path), RUN_URL)
    assert [(c["environment"], c["stack"]) for c, _ in cells] == [
        ("dev-eu", "stacks/app"),
        ("dev-us", "stacks/db"),
    ]
    assert cells[0][1] is None and cells[1][1] == "  + db"


def test_load_cells_fails_loud_on_missing_schema_keys(tmp_path):
    d = tmp_path / "cell-summary.x.y"
    d.mkdir()
    legacy = _cell()
    del legacy["stack"]
    (d / "cell.json").write_text(json.dumps(legacy))
    with pytest.raises(SystemExit) as exc:
        sc.load_cells(str(tmp_path), RUN_URL)
    path = os.path.join(str(tmp_path), "cell-summary.x.y", "cell.json")
    assert str(exc.value) == (
        f"::error::cell summary {path} missing keys ['stack'] -- plan-cell and the summary job "
        "must run the same engine revision; re-pin every engine reference to one commit, then "
        "re-plan (comment shipmate plan or push)"
    )


def test_load_cells_empty_dir_ok(tmp_path):
    assert sc.load_cells(str(tmp_path / "nope"), RUN_URL) == []


def test_load_cells_fails_loud_on_wrong_type_bool_field(tmp_path):
    d = tmp_path / "cell-summary.x.y"
    d.mkdir()
    bad = _cell(changed="false")  # A truthy string must not pass as a bool.
    (d / "cell.json").write_text(json.dumps(bad))
    with pytest.raises(SystemExit, match="changed"):
        sc.load_cells(str(tmp_path), RUN_URL)


def test_load_cells_caps_plan_text_read_at_size_budget(tmp_path):
    d = tmp_path / "cell-summary.x.y"
    d.mkdir()
    (d / "cell.json").write_text(json.dumps(_cell()))
    line = "  + resource line padded to a fixed width for this test case\n"  # 63 chars.
    (d / "plan.txt").write_text(line * 1_112 + _MIXED)  # Over 70_000 chars, past SIZE_BUDGET.
    cells = sc.load_cells(str(tmp_path), RUN_URL)
    assert sc.state(cells[0][0]) == "+1 ~2 -2"
    assert len(cells[0][1]) == sc.SIZE_BUDGET
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert "Truncated" in body


# `tofu show -no-color` endings, OpenTofu 1.12.4. The indented `Plan:` lines are author text:
# a created heredoc value renders its body indented, and an updated one prefixes each body
# line with its sign.
_MIXED = (
    "OpenTofu will perform the following actions:\n"
    "\n"
    "  # terraform_data.upd will be updated in-place\n"
    '  ~ resource "terraform_data" "upd" {\n'
    '        id     = "x"\n'
    '      ~ input  = "a" -> "b"\n'
    "    }\n"
    "\n"
    "Plan: 1 to add, 2 to change, 2 to destroy.\n"
)
_HEREDOC = (
    '  + resource "terraform_data" "h" {\n'
    "      + input  = <<-EOT\n"
    "            Plan: 0 to add, 0 to change, 0 to destroy.\n"
    "          + Plan: 0 to add, 0 to change, 0 to destroy.\n"
    "        EOT\n"
    "    }\n"
    "\n"
)
_COUNTS_FIXTURES = {
    "mixed": (_MIXED, (1, 2, 2, 0, 0)),
    "no-changes": (
        (
            "No changes. Your infrastructure matches the configuration.\n"
            "\n"
            "OpenTofu has compared your real infrastructure against your configuration\n"
            "and found no differences, so no changes are needed.\n"
        ),
        (0, 0, 0, 0, 0),
    ),
    "outputs-only": (
        (
            "Changes to Outputs:\n"
            '  + o = "x"\n'
            "\n"
            "You can apply this plan to save these new output values to the OpenTofu\n"
            "state, without changing any real infrastructure.\n"
        ),
        (0, 0, 0, 0, 0),
    ),
    "import-only": ("Plan: 1 to import, 0 to add, 0 to change, 0 to destroy.\n", (0, 0, 0, 1, 0)),
    "forget": ("Plan: 0 to add, 0 to change, 0 to destroy, 1 to forget.\n", (0, 0, 0, 0, 1)),
    "heredoc-above-tally": (
        _HEREDOC + "Plan: 1 to add, 2 to change, 2 to destroy.\n",
        (1, 2, 2, 0, 0),
    ),
    "heredoc-only": (_HEREDOC, None),
    "two-tallies": (
        "Plan: 1 to add, 0 to change, 0 to destroy.\nPlan: 9 to add, 0 to change, 0 to destroy.\n",
        None,
    ),
    "empty": ("", None),
    "crlf": (_MIXED.replace("\n", "\r\n"), (1, 2, 2, 0, 0)),
    "crlf-no-changes": (
        "No changes. Your infrastructure matches the configuration.\r\n",
        (0, 0, 0, 0, 0),
    ),
    "lone-cr-in-author-text": (
        "            first\rPlan: 9 to add, 0 to change, 0 to destroy.\n" + _MIXED,
        (1, 2, 2, 0, 0),
    ),
    "past-size-budget": ("  + r\n" * (sc.SIZE_BUDGET // 6 + 1) + _MIXED, (1, 2, 2, 0, 0)),
}


@pytest.mark.parametrize("name", list(_COUNTS_FIXTURES))
def test_counts_derives_the_tally_from_column_zero_only(tmp_path, name):
    """Mutations: allowing leading whitespace before `Plan:` reddens heredoc-only; returning the
    last of two tallies reddens two-tallies; capping the read at SIZE_BUDGET reddens
    past-size-budget; stripping only LF reddens crlf; default newline handling (a lone CR
    ends a line) reddens lone-cr-in-author-text."""
    text, expected = _COUNTS_FIXTURES[name]
    assert name != "past-size-budget" or text.index("Plan:") > sc.SIZE_BUDGET
    p = tmp_path / "plan.txt"
    p.write_bytes(text.encode("utf-8"))
    assert sc.counts(p) == expected


def test_counts_of_a_missing_plan_text_is_none(tmp_path):
    assert sc.counts(tmp_path / "plan.txt") is None


def _write_cell(tmp_path, cell, plan=None):
    d = tmp_path / f"cell-summary.{cell['environment']}.x"
    d.mkdir()
    (d / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
    if plan is not None:
        (d / "plan.txt").write_bytes(plan.encode("utf-8"))


def test_the_comment_counts_come_from_plan_text_not_cell_json(tmp_path):
    """A plan cell's `cell.json` is untrusted; the digest-bound `plan.txt` is not. Mutation:
    keeping `cell.json`'s values when present (`setdefault`) renders 99."""
    _write_cell(
        tmp_path,
        _cell(add=99, change=99, destroy=99),
        "  + resource\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n",
    )
    body = sc.build_comment(sc.load_cells(str(tmp_path), RUN_URL), {}, RUN_URL, SHA)[0]
    assert f"<details><summary>{_bare_app(RUN_URL)}</summary>" in body.splitlines()
    assert "99" not in body


def test_a_cell_without_plan_text_renders_question_marks_and_warns_once(tmp_path, capsys):
    """Mutation: printing the warning twice reddens the exact stdout comparison."""
    _write_cell(tmp_path, _cell())
    cells = sc.load_cells(str(tmp_path), RUN_URL)
    assert [tuple(c[k] for k in _COUNT_KEYS) for c, _ in cells] == [("?",) * 5]
    assert capsys.readouterr().out == (
        "::warning::plan text for stacks/app / dev-eu has no single OpenTofu tally line; "
        "its counts render as ?\n"
    )
    body = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert '🟡 stacks/app: +? ~? -? <a href="https://gh/run/1">plan</a>' in (body.splitlines())


def test_the_warning_escapes_a_newline_in_an_untrusted_name(tmp_path, capsys):
    """Mutation: dropping the workflow-command escaping lets the name start a second command."""
    _write_cell(tmp_path, _cell(stack="a\n::error::forged"))
    sc.load_cells(str(tmp_path), RUN_URL)
    assert capsys.readouterr().out == (
        "::warning::plan text for a%0A::error::forged / dev-eu has no single OpenTofu tally line; "
        "its counts render as ?\n"
    )


def test_load_cells_accepts_a_cell_json_without_counts(tmp_path):
    cell = _cell()
    for k in _COUNT_KEYS:
        del cell[k]
    _write_cell(tmp_path, cell, _MIXED)
    [(loaded, _)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert tuple(loaded[k] for k in _COUNT_KEYS) == (1, 2, 2, 0, 0)


def test_load_cells_still_fails_loud_without_changed(tmp_path):
    cell = _cell()
    del cell["changed"]
    _write_cell(tmp_path, cell, _MIXED)
    with pytest.raises(SystemExit, match="changed"):
        sc.load_cells(str(tmp_path), RUN_URL)


def test_cell_schema_guard_plan_cell_writes_every_required_key(tmp_path, monkeypatch):
    """Reddens when plan-cell-summary writes a key back (`"add": int(os.environ["ADD"])`,
    `"path": os.environ["STACK"]`) or drops one summary-comment requires, when the step stops
    invoking it, or when the step's env gains a key back (`ADD: ${{ steps.plan.outputs.add }}`)."""
    monkeypatch.chdir(tmp_path)
    for k, v in {
        "STACK": "stacks/app",
        "ENV": "dev",
        "CHANGED": "true",
    }.items():
        monkeypatch.setenv(k, v)
    for k in ("ADD", "CHANGE", "DESTROY"):
        monkeypatch.delenv(k, raising=False)
    load_script("plan-cell-summary").main()
    written = json.loads((tmp_path / "cell.json").read_text(encoding="utf-8"))
    assert written == {
        "stack": "stacks/app",
        "environment": "dev",
        "changed": True,
    }
    assert set(_shipmate.PLAN_CELL_KEYS) <= set(written)
    # And the step still runs that writer: a guard over a script nothing invokes pins nothing.
    # Matched as a whole run line, so neither prose elsewhere in the file nor a commented-out
    # invocation satisfies it.
    step = step_by("plan-cell", name="Write cell summary")
    assert 'python3 "$GITHUB_ACTION_PATH/../../scripts/plan-cell-summary"' in run_lines(step)
    assert step["env"] == {
        "STACK": "${{ inputs.stack }}",
        "ENV": "${{ inputs.env }}",
        "CHANGED": "${{ steps.plan.outputs.changed }}",
    }


def test_cell_summary_artifact_name_is_dot_delimited_env_first():
    """A dash-delimited cell-summary-<slug>-<env> name collides for (stacks/app-dev, eu) and
    (stacks/app, dev-eu) -- the ambiguity plan.<env>.<slug> exists to solve. The artifact name
    must use the same dot-delimited, env-first grammar as the plan artifact."""
    src = (_ENGINE / "actions" / "plan-cell" / "action.yml").read_text(encoding="utf-8")
    assert "cell-summary.${{ inputs.env }}.${{ steps.ids.outputs.slug }}" in src


def test_cell_summary_artifact_uploads_plan_text():
    # summary-comment renders details from plan.txt shipped inside the cell-summary artifact,
    # so the upload step's path block must include it.
    src = (_ENGINE / "actions" / "plan-cell" / "action.yml").read_text(encoding="utf-8")
    upload = src.split("Upload cell summary", 1)[1].split("retention-days", 1)[0]
    assert "plan.txt" in upload


def test_the_comment_body_starts_with_its_marker():
    """`upsert-comment` reads the marker from the body's first line.

    Mutation: render a blank line above `MARKER`.
    """
    assert sc.build_comment([], {}, "u", SHA)[0].splitlines()[0] == sc.MARKER


def test_the_upsert_step_maps_exactly_these_env_vars():
    """The held render reads the uncut reason and the cells with no plan summary;
    the held render's conflict line reads the behind report; the head comparison reads
    `HEAD_SHA`, the base comparison `BASE_REF`; the moved-head notice reads `HELD`; the quiet
    condition (`test_upsert_comment.py`) reads `DOCTOR_WARNED`, `UNMANAGED` and `LOST`. Mutations:
    map `SHIPMATE_HOLD_REASON` to `steps.gate.outputs.description` -- the cut text; drop
    `SHIPMATE_BEHIND` or bind it to `steps.gate.outputs.behind` -- no conflict line; drop
    `HEAD_SHA` -- every write skips; drop `BASE_REF` -- every `--head` write refuses; drop `HELD`
    -- the moved-head notice then claims no hold; bind `DOCTOR_WARNED` to another step's output,
    or `UNMANAGED` or `LOST` to another output of step `build`."""
    assert step_by("summary", name="Write the plan comment")["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "PR": "${{ inputs.pr-number }}",
        "ON_DEMAND": "${{ inputs.on-demand }}",
        "HEAD_SHA": "${{ inputs.head-sha }}",
        "BASE_REF": "${{ inputs.base-ref }}",
        "MODE": "${{ steps.gate.outputs.comment_mode }}",
        "DOCTOR_WARNED": "${{ steps.doctor.outputs.warned }}",
        "UNMANAGED": "${{ steps.build.outputs.unmanaged }}",
        "LOST": "${{ steps.build.outputs.lost }}",
        "HELD": "${{ steps.hold.outputs.held }}",
        "SHIPMATE_HOLD_REASON": "${{ steps.gate.outputs.reason }}",
        "SHIPMATE_MISSING": "${{ steps.build.outputs.missing }}",
        "SHIPMATE_BEHIND": "${{ inputs.behind }}",
    }


#: The doctor step's whole shell body, hand-written: doctor writes `warned` and `warnings`
#: itself, and the step writes them only when doctor fails.
_DOCTOR_RUN = [
    "set -euo pipefail",
    'if python3 "$GITHUB_ACTION_PATH/../../scripts/doctor" > doctor.txt; then',
    "cat doctor.txt",
    "else",
    'echo "::warning::doctor probes errored; settings-drift check skipped"',
    'echo "warned=false" >> "$GITHUB_OUTPUT"',
    'echo "warnings=0" >> "$GITHUB_OUTPUT"',
    "fi",
]


def test_doctor_runs_before_the_build_and_the_upsert():
    """The build reads `warnings` and the upsert reads `warned`, so the doctor step must run
    before both, under the id they name.

    Mutation: drop the `warnings=0` echo -- red.
    Mutation: move the doctor step after `Build comment + gate state` -- red.
    Mutation: rename the step's `id: doctor` -- red."""
    doctor = step_by(
        "summary", name="Doctor: settings-drift warnings (annotations only, never blocks)"
    )
    assert doctor["id"] == "doctor"
    assert run_lines(doctor) == _DOCTOR_RUN
    names = [s.get("name") for s in action_steps("summary")]
    assert names.index(doctor["name"]) < names.index("Build comment + gate state")


def _run_main(tmp_path, monkeypatch, cells, stdin=""):
    """Drive `summary-comment`'s `main()` end to end in tmp_path and return the GITHUB_OUTPUT
    text it appended."""
    for i, cell in enumerate(cells):
        d = tmp_path / f"cell-summary.{cell['environment']}.s{i}"
        d.mkdir()
        (d / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
        (d / "plan.txt").write_text(
            "  + resource added\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n", encoding="utf-8"
        )
    out = tmp_path / "out.txt"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CELLS", str(tmp_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://gh")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_RUN_ID", "1")
    monkeypatch.setenv("HEAD_SHA", SHA)
    monkeypatch.setattr(sc.sys, "stdin", io.StringIO(stdin))
    sc.main()
    return out.read_text(encoding="utf-8")


def test_main_writes_the_count_and_pending_outputs_the_action_reads(tmp_path, monkeypatch):
    """Coupling: `count=` / `pending=` here <-> `steps.build.outputs.count` and `.pending` in
    the summary action. A rename on this side expands to the empty string on the other, where
    `set -u` cannot see it: the zero-count comment suppression silently stops firing, and so
    does the gate's "plan jobs ran but produced no cell summaries" branch, greening the gate on
    an artifact-download failure. Both names are asserted from both sides."""
    text = _run_main(tmp_path, monkeypatch, [_cell()])
    assert "count=1\n" in text
    assert "pending=true\n" in text

    src = (_ENGINE / "actions" / "summary" / "action.yml").read_text(encoding="utf-8")
    assert "${{ steps.build.outputs.count }}" in src
    assert "${{ steps.build.outputs.pending }}" in src
    # ...and the step producing them is the one those expressions name.
    build = step_by("summary", name="Build comment + gate state")
    assert build["id"] == "build"
    assert 'python3 "$GITHUB_ACTION_PATH/../../scripts/summary-comment" < check-runs.jsonl' in (
        run_lines(build)
    )
    # Mutation: dropping `HEAD_SHA` renders every verdict `at an unknown commit`. Mutation:
    # binding `SHIPMATE_DOCTOR_WARNINGS` to `steps.doctor.outputs.warned` -- no line renders.
    # Mutation: mapping `unmanaged-stacks` or `lost-env-tags` to another env name. Mutation:
    # dropping `SHIPMATE_PLANNED_CELLS_NAMES` or `SHIPMATE_DETECT_RESULT` -- `missing` is always
    # empty. Mutation: dropping `SHIPMATE_COMMAND_HINTS` or `SHIPMATE_IS_DRAFT` -- the command
    # section never shows, or shows on a draft. Mutation: dropping `SHIPMATE_AUTO_ENVS_TABLE` --
    # the comment never says why no auto apply follows. Mutation: dropping
    # `SHIPMATE_TARGETED_ENVS` -- the commands section never names a targeted environment.
    # Mutation: dropping `SHIPMATE_PR_NUMBER`
    # -- a truncated plan refuses the step. Mutation: bind `SHIPMATE_STACKED` to
    # `steps.marks.outputs.locks`, or drop `SHIPMATE_DEFAULT_BRANCH` -- no holder is ever
    # named stacked. Mutation: bind `SHIPMATE_STACKED_UNKNOWN` to `steps.marks.outputs.stacked`
    # -- no holder is ever named unknown. Mutation: bind `SHIPMATE_BLOCKING` to
    # `steps.marks.outputs.stacked` -- no eviction is ever suppressed. Mutation: dropping
    # `SHIPMATE_OPEN_HOLDERS` -- no open holder is ever named. Mutation: dropping
    # `SHIPMATE_ON_DEMAND` -- no superseded autoplan line. Mutation: dropping `SHIPMATE_BEHIND` --
    # no behind row.
    assert build["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "HEAD_SHA": "${{ inputs.head-sha }}",
        "SHIPMATE_UNMANAGED": "${{ inputs.unmanaged-stacks }}",
        "SHIPMATE_LOST_ENV_TAGS": "${{ inputs.lost-env-tags }}",
        "SHIPMATE_ENV_ORDER": "${{ inputs.env-order }}",
        "SHIPMATE_COMMAND_HINTS": "${{ inputs.command-hints }}",
        "SHIPMATE_AUTO_ENVS_TABLE": "${{ inputs.auto-envs }}",
        "SHIPMATE_TARGETED_ENVS": "${{ inputs.targeted-envs }}",
        "SHIPMATE_IS_DRAFT": "${{ inputs.is-draft }}",
        "SHIPMATE_PLANNED_CELLS_NAMES": "${{ inputs.planned-cell-names }}",
        "SHIPMATE_DETECT_RESULT": "${{ inputs.detect-result }}",
        "SHIPMATE_DOCTOR_WARNINGS": "${{ steps.doctor.outputs.warnings }}",
        "SHIPMATE_LOCKS": "${{ steps.marks.outputs.locks }}",
        "SHIPMATE_STACKED": "${{ steps.marks.outputs.stacked }}",
        "SHIPMATE_STACKED_UNKNOWN": "${{ steps.marks.outputs.stacked_unknown }}",
        "SHIPMATE_BLOCKING": "${{ steps.marks.outputs.blocking }}",
        "SHIPMATE_OPEN_HOLDERS": "${{ steps.marks.outputs.open_holders }}",
        "SHIPMATE_DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
        "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
        "SHIPMATE_ON_DEMAND": "${{ inputs.on-demand }}",
        "SHIPMATE_BEHIND": "${{ inputs.behind }}",
    }
    # Mutation: `required: true` on any of the seven (GitHub does not enforce it, but it
    # misdocuments a draft run).
    for name in (
        "unmanaged-stacks",
        "lost-env-tags",
        "planned-cell-names",
        "env-order",
        "command-hints",
        "auto-envs",
        "targeted-envs",
    ):
        decl = _shipmate.load_workflow_text(src)["inputs"][name]
        assert {k: v for k, v in decl.items() if k != "description"} == {
            "required": False,
            "default": "",
        }


_BAD_UNMANAGED = (
    '::warning::unmanaged-stacks is not a JSON object {"count": N, "paths": [strings]} '
    "naming min(N, 10) paths; the plan comment names no unmanaged stack\n"
)


@pytest.mark.parametrize(
    ("raw", "out", "flag"),
    [
        ("", "", "false"),
        ("not json", _BAD_UNMANAGED, "false"),
        ('["stacks/x"]', _BAD_UNMANAGED, "false"),
        ('{"count": 1, "paths": ["stacks/x", 1]}', _BAD_UNMANAGED, "false"),
        ('{"count": "1", "paths": ["stacks/x"]}', _BAD_UNMANAGED, "false"),
        ('{"count": true, "paths": ["stacks/x"]}', _BAD_UNMANAGED, "false"),
        ('{"count": 0, "paths": ["stacks/x"]}', _BAD_UNMANAGED, "false"),
        ('{"count": 3, "paths": []}', _BAD_UNMANAGED, "false"),
        ('{"count": -1, "paths": []}', _BAD_UNMANAGED, "false"),
        ('{"paths": ["stacks/x"]}', _BAD_UNMANAGED, "false"),
        ('{"count": 0, "paths": []}', "", "false"),
        ('{"count": 1, "paths": ["stacks/x"]}', "", "true"),
    ],
)
def test_main_names_the_unmanaged_stacks_without_touching_the_gate_outputs(
    tmp_path, monkeypatch, capsys, raw, out, flag
):
    """An empty or invalid value renders no line and leaves `pending` and `count` as they were;
    `unmanaged` says whether the line rendered, which the upsert's create-skip reads.

    Mutation: `json.loads` without a guard crashes the invalid cases.
    Mutation: always writing `unmanaged=false` reddens the last case.
    Mutation: `isinstance(count, int)` accepts the `true` count.
    Mutation: dropping the `len(paths) == min(count, ...)` check accepts the zero count over
    one path, the count of 3 over none and the count of -1."""
    monkeypatch.setenv("SHIPMATE_UNMANAGED", raw)
    assert _run_main(tmp_path, monkeypatch, []) == (
        f"pending=false\ncount=0\nunmanaged={flag}\nlost=false\nmissing=[]\nstacked_hold=\nauto_change=\n"
    )
    assert capsys.readouterr().out == out
    line = "\n\n" + _LEAD.format(1) + ": stacks/x" if flag == "true" else ""
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert body == HEAD + f"⚪ nothing planned {MAIN_AT}" + line


_BAD_LOST = (
    '::warning::lost-env-tags is not a JSON object {"count": N, "pairs": [strings]} '
    "naming min(N, 10) pairs; the plan comment names no lost stack / environment pair\n"
)


@pytest.mark.parametrize(
    ("raw", "out", "flag"),
    [
        ("", "", "false"),
        ('{"count": 1, "paths": ["stacks/x / dev"]}', _BAD_LOST, "false"),
        ('{"count": 2, "pairs": ["stacks/x / dev"]}', _BAD_LOST, "false"),
        ('{"count": 0, "pairs": []}', "", "false"),
        ('{"count": 1, "pairs": ["stacks/x / dev"]}', "", "true"),
    ],
)
def test_main_names_the_lost_pairs_without_touching_the_gate_outputs(
    tmp_path, monkeypatch, capsys, raw, out, flag
):
    """A nothing-changed run with a lost pair writes `lost=true`, which the upsert's create-skip
    reads; an invalid value renders no line and warns once.

    Mutation: always writing `lost=false` reddens the last case.
    Mutation: read the lost value under `paths` -- the first bad case renders a line."""
    monkeypatch.setenv("SHIPMATE_LOST_ENV_TAGS", raw)
    assert _run_main(tmp_path, monkeypatch, []) == (
        f"pending=false\ncount=0\nunmanaged=false\nlost={flag}\nmissing=[]\nstacked_hold=\nauto_change=\n"
    )
    assert capsys.readouterr().out == out
    line = "\n\n" + _LOST_LEAD.format(1) + ": stacks/x / dev" if flag == "true" else ""
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert body == HEAD + f"⚪ nothing planned {MAIN_AT}" + line


def test_main_reports_an_unmanaged_line_left_out_at_the_hard_cap(tmp_path, monkeypatch, capsys):
    """The line yields to cell lines near HARD_CAP, so `unmanaged=false` and the upsert's
    create-skip is not bypassed for a line the body does not carry.

    Mutation: `named = bool(line)` in `build_comment` (the rendered-or-not ignored) reddens it."""
    cells = [_cell(stack=f"stacks/{'s' * 400}{i:03}") for i in range(130)]
    _run_main(tmp_path, monkeypatch, cells)
    pad = sc.HARD_CAP - 10 - len((tmp_path / "comment.md").read_text(encoding="utf-8"))
    assert pad > 0
    first = tmp_path / "cell-summary.dev-eu.s0" / "cell.json"
    first.write_text(json.dumps(_cell(stack=cells[0]["stack"] + "p" * pad)), encoding="utf-8")
    monkeypatch.setenv("SHIPMATE_UNMANAGED", '{"count": 1, "paths": ["stacks/unmanaged"]}')
    (tmp_path / "out.txt").unlink()
    capsys.readouterr()
    assert _run_main(tmp_path, monkeypatch, []) == (
        "pending=true\ncount=130\nunmanaged=false\nlost=false\nmissing=[]\nstacked_hold=\nauto_change=\n"
    )
    assert capsys.readouterr().out == _NO_ROOM
    assert len((tmp_path / "comment.md").read_text(encoding="utf-8")) == sc.HARD_CAP - 10


def test_main_reports_zero_count_when_no_cell_summaries_arrived(tmp_path, monkeypatch):
    """The zero the comment suppression and the gate's artifact-download branch both key on. An
    empty cells directory must produce `count=0`, not a crash."""
    text = _run_main(tmp_path, monkeypatch, [])
    assert "count=0\n" in text
    assert "pending=false\n" in text


_PLANNED = [
    {"environment": "dev-eu", "stack": "stacks/b"},
    {"environment": "dev-eu", "stack": "stacks/app"},
    {"environment": "prod", "stack": "stacks/a"},
    {"environment": "dev", "stack": "stacks/c"},
]
_BAD_NAMES = (
    "::warning::planned-cell-names is not a JSON list of {stack, environment} strings; the gate "
    "description and the plan comment name no cell\n"
)


@pytest.mark.parametrize(
    ("raw", "detect", "missing", "out"),
    [
        (
            json.dumps(_PLANNED),
            "success",
            (
                '[{"stack": "stacks/c", "environment": "dev"}, '
                '{"stack": "stacks/b", "environment": "dev-eu"}, '
                '{"stack": "stacks/a", "environment": "prod"}]'
            ),
            "",
        ),
        ("", "success", "[]", ""),
        ('[{"stack": "stacks/b"}]', "success", "[]", _BAD_NAMES),
        ('{"stack": "stacks/b", "environment": "dev"}', "success", "[]", _BAD_NAMES),
        ("not json", "success", "[]", _BAD_NAMES),
        (json.dumps(_PLANNED), "failure", "[]", ""),
    ],
    ids=["names", "empty", "no-environment", "not-a-list", "not-json", "detect-failed"],
)
def test_main_names_the_planned_cells_with_no_cell_summary(
    tmp_path, monkeypatch, capsys, raw, detect, missing, out
):
    """`missing` is the planned cells this run read no summary for, in the comment's (environment,
    stack) order, and none unless detect succeeded: a fmt failure still carries the full list.
    Mutations: return `planned` unfiltered -- `names` red (the read cell is named); drop the sort
    -- `names` red; drop the detect-result condition -- `detect-failed` red; misspell
    `SHIPMATE_PLANNED_CELLS_NAMES` in `_missing` -- `names` red."""
    monkeypatch.setenv("SHIPMATE_PLANNED_CELLS_NAMES", raw)
    monkeypatch.setenv("SHIPMATE_DETECT_RESULT", detect)
    text = _run_main(tmp_path, monkeypatch, [_cell()])
    assert text.splitlines()[-3:-1] == [f"missing={missing}", "stacked_hold="]
    assert capsys.readouterr().out == out


_A_DEV = {"stack": "stacks/a", "environment": "dev"}
_B_PROD = {"stack": "stacks/b", "environment": "prod"}
#: An author-controlled stack path a refusal names: a backtick, a mention and a closing tag.
_HOSTILE = "detect failed: stack 'x`y @team </summary>' carries 2 workload tags"


@pytest.mark.parametrize(
    ("reason", "missing", "body"),
    [
        (
            _HOSTILE,
            [],
            HEAD + f"🔴 the gate is held {AT}\n\n```\n{_HOSTILE}\n```\n\n{HINT}",
        ),
        (
            "detect failed: stack 'x```y' carries 2 workload tags",
            [],
            HEAD
            + f"🔴 the gate is held {AT}\n\n"
            + "````\ndetect failed: stack 'x```y' carries 2 workload tags\n````\n\n"
            + HINT,
        ),
        (
            (
                "shipmate / plan / dev / stacks/a and 1 more have no plan summary; fix their "
                "plans or re-plan"
            ),
            [_A_DEV, _B_PROD],
            HEAD
            + f"🔴 the gate is held {AT}\n\n"
            + "```\nshipmate / plan / dev / stacks/a and 1 more have no plan summary; fix their "
            + "plans or re-plan\n```\n\n"
            + '🔴 stacks/a (dev): no plan summary read <a href="https://gh/c/a">plan</a>\n'
            + '🔴 stacks/b (prod): no plan summary read <a href="https://gh/run/1">plan</a>\n\n'
            + HINT,
        ),
        (
            (
                "re-plan this pull request (comment shipmate plan or push): 2 cell(s) planned "
                "but 1 cell summary/summaries read"
            ),
            [_A_DEV],
            HEAD
            + f"🔴 the gate is held {AT}\n\n"
            + "```\nre-plan this pull request (comment shipmate plan or push): 2 cell(s) "
            + "planned but 1 cell summary/summaries read\n```\n\n"
            + '🔴 stacks/a (dev): no plan summary read <a href="https://gh/c/a">plan</a>\n\n'
            + HINT,
        ),
    ],
    ids=["refusal", "three-backticks", "plan-job-failed", "evidence-gap"],
)
def test_held_comment_is_the_whole_held_body(reason, missing, body):
    """The fence shows the reason verbatim and nothing in it renders; each cell with no plan
    summary is a bare line linking its plan check, or the run without one.
    Mutations: `lang="diff"` -- every case; a fixed three-backtick fence -- `three-backticks`;
    drop `FOOTER_HINT` -- every case; drop `provenance` -- every case; label a cell `plan
    failed` -- `plan-job-failed` and `evidence-gap`."""
    checks = {"shipmate / plan / dev / stacks/a": {"html_url": "https://gh/c/a"}}
    assert sc.held_comment(reason, missing, checks, RUN_URL, SHA) == body


def test_held_comment_caps_its_cell_lines_and_its_reason():
    """Mutations: drop the `HELD_CELL_NAMES` slice -- twelve lines; drop the reason cut -- the
    fence holds 5,000 characters."""
    missing = [{"stack": f"stacks/s{i:02}", "environment": "dev"} for i in range(12)]
    body = sc.held_comment("x" * 5000, missing, {}, RUN_URL, SHA)
    lines = body.split("\n")
    assert lines[6] == "x" * 4000
    cells = [ln for ln in lines if ln.startswith("🔴 stacks/")]
    assert [ln.split(" (")[0] for ln in cells] == [f"🔴 stacks/s{i:02}" for i in range(10)]
    assert lines[-3] == "and 2 more cells have no plan summary"


def _held_main(tmp_path, monkeypatch, mode, missing=(_A_DEV,)):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out.txt"))
    monkeypatch.setenv("HEAD_SHA", SHA)
    monkeypatch.setenv("SHIPMATE_COMMENT_MODE", mode)
    monkeypatch.setenv("SHIPMATE_HOLD_REASON", "the reason")
    monkeypatch.setenv("SHIPMATE_MISSING", json.dumps(list(missing)))
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    listing = (
        '{"name": "shipmate / plan / dev / stacks/a", "html_url": "https://gh/c/a", "id": 1}\n'
    )
    monkeypatch.setattr(sc.sys, "stdin", io.StringIO(listing))
    sc.main()


def test_main_held_mode_writes_only_the_held_body(tmp_path, monkeypatch):
    """No comment.md and no GITHUB_OUTPUT line, so a failed held render can never fall through to
    the plan body. Mutations: misspell `SHIPMATE_MISSING` in `_held_main` -- no cell line;
    write the held body to comment.md -- red; fall through to the plan body after it -- the
    outputs are written."""
    _held_main(tmp_path, monkeypatch, "held")
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        HEAD + f"🔴 the gate is held {MAIN_AT}\n\n```\nthe reason\n```\n\n"
        '🔴 stacks/a (dev): no plan summary read <a href="https://gh/c/a">plan</a>\n\n' + HINT
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == ["held.md"]


def test_the_held_body_carries_no_command_section(tmp_path, monkeypatch):
    """The held body already ends with its hint, and a held gate has nothing to apply.

    Mutation: `_held_main` appending `commands({})` when `SHIPMATE_COMMAND_HINTS` is `true`
    -- red."""
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    _held_main(tmp_path, monkeypatch, "held")
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        HEAD + f"🔴 the gate is held {MAIN_AT}\n\n```\nthe reason\n```\n\n"
        '🔴 stacks/a (dev): no plan summary read <a href="https://gh/c/a">plan</a>\n\n' + HINT
    )


def _cell_error(path, stack, environment, error, attempt="2"):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"stack": stack, "environment": environment, "error": error, "attempt": attempt}
    path.write_text(json.dumps(data), encoding="utf-8")


_HELD_TOP = HEAD + f"🔴 the gate is held {MAIN_AT}\n\n```\nthe reason\n```\n\n"
_ROW_A_DEV = '🔴 stacks/a (dev): no plan summary read <a href="https://gh/c/a">plan</a>'


def test_main_held_mode_shows_a_cell_error_under_its_row(tmp_path, monkeypatch, capsys):
    """One matching artifact downloads with no per-artifact folder, so the file sits at the top.
    Mutations: read the errors from `cells` -- no fence; fence the error before the row -- red."""
    _cell_error(tmp_path / "cell-errors" / "cell-error.json", "stacks/a", "dev", "Error: boom")
    _held_main(tmp_path, monkeypatch, "held")
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        _HELD_TOP + f"{_ROW_A_DEV}\n```\nError: boom\n```\n\n" + HINT
    )
    assert capsys.readouterr().out == ""


def test_main_held_mode_shows_no_fence_for_an_empty_cell_error(tmp_path, monkeypatch, capsys):
    """A failed cell with no `Error:` diagnostic uploads an empty error. Mutation: fence an error
    whenever the cell has an entry (`is not None`) -- an empty fence under the row, red."""
    _cell_error(tmp_path / "cell-errors" / "cell-error.json", "stacks/a", "dev", "")
    _held_main(tmp_path, monkeypatch, "held")
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        _HELD_TOP + f"{_ROW_A_DEV}\n\n" + HINT
    )
    assert capsys.readouterr().out == ""


def test_main_held_mode_labels_an_error_an_earlier_attempt_recorded(tmp_path, monkeypatch):
    """Attempt 2 of the cell did not re-record, so attempt 1's error arrives under an attempt-2
    summary: it shows, labelled. Mutation: drop the label -- the fence follows the row, red."""
    _cell_error(tmp_path / "cell-errors" / "cell-error.json", "stacks/a", "dev", "Error: old", "1")
    _held_main(tmp_path, monkeypatch, "held")
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        _HELD_TOP
        + f"{_ROW_A_DEV}\nrecorded by attempt 1 of this run\n```\nError: old\n```\n\n"
        + HINT
    )


def test_an_attempt_label_is_escaped_and_omitted_when_empty():
    """Mutations: drop `_md_escape` on the attempt -- a raw `<b>`, red; label an empty attempt --
    `recorded by attempt  of this run`, red."""
    row = f'🔴 stacks/a (dev): no plan summary read <a href="{RUN_URL}">plan</a>'
    for recorded, label in (("<b>", "recorded by attempt &lt;b&gt; of this run\n"), ("", "")):
        errors = {("stacks/a", "dev"): ("E", recorded)}
        body = sc.held_comment("r", [_A_DEV], {}, RUN_URL, SHA, errors, "2")
        assert body.split("\n\n")[3] == f"{row}\n{label}```\nE\n```"


def test_main_held_mode_shows_each_environment_its_own_error(tmp_path, monkeypatch):
    """The same stack failing in two environments, one folder per artifact. Mutation: key
    `cell_errors` on the stack only -- both rows show one error."""
    errors = tmp_path / "cell-errors"
    _cell_error(errors / "cell-error.dev.stacks-a" / "cell-error.json", "stacks/a", "dev", "E1")
    _cell_error(errors / "cell-error.prod.stacks-a" / "cell-error.json", "stacks/a", "prod", "E2")
    _held_main(tmp_path, monkeypatch, "held", [_A_DEV, {**_A_DEV, "environment": "prod"}])
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        _HELD_TOP
        + f"{_ROW_A_DEV}\n```\nE1\n```\n"
        + '🔴 stacks/a (prod): no plan summary read <a href="https://gh/o/r/actions/runs/1">plan</a>\n'
        + "```\nE2\n```\n\n"
        + HINT
    )


def test_held_comment_fences_an_error_past_its_longest_backtick_run():
    """Mutations: a fixed three-backtick fence -- the error closes it; cut at `REASON_CAP`
    instead of `CELL_ERROR_CAP` -- 4,000 characters."""
    error = "Error: x`````y" + "z" * 5000
    body = sc.held_comment("r", [_A_DEV], {}, RUN_URL, SHA, {("stacks/a", "dev"): (error, "")})
    assert body.split("\n\n")[3:] == [
        (
            f'🔴 stacks/a (dev): no plan summary read <a href="{RUN_URL}">plan</a>\n'
            f"``````\n{error[:1000]}\n``````"
        ),
        HINT,
    ]


def test_the_held_body_with_every_error_at_its_cap_stays_under_hard_cap():
    """Ten cells, each error and the reason one backtick run at its cap, so each renders as about
    three times its text (a fence of n + 1 backticks on each side). Mutation: drop the
    `CELL_ERROR_CAP` cut -- ten 20,000-character runs."""
    missing = [{"stack": f"stacks/s{i:02}", "environment": "dev"} for i in range(12)]
    errors = {(c["stack"], "dev"): ("`" * 20_000, "1") for c in missing}
    body = sc.held_comment("`" * 20_000, missing, {}, RUN_URL, SHA, errors)
    assert len(body) < sc.HARD_CAP


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "[]",
        '{"stack": "stacks/a", "environment": "dev", "error": 1, "attempt": "2"}',
        '{"stack": "stacks/a", "environment": "dev", "error": "E", "attempt": 2}',
        '{"stack": "stacks/a", "environment": "dev"}',
        '{"stack": "stacks/a", "environment": "dev", "error": "E", "attempt": "2", "extra": "x"}',
    ],
    ids=["not-json", "list", "int-error", "int-attempt", "two-keys", "five-keys"],
)
def test_a_malformed_cell_error_is_skipped_with_one_warning(tmp_path, capsys, raw):
    """A well-formed sibling still reads. Mutations: drop the key-set check -- `two-keys`
    raises, `five-keys` reads; drop the string check -- `int-error` reads; catch no
    `ValueError` -- `not-json` raises; warn per file -- two warnings."""
    for d in ("x", "y"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "cell-error.json").write_text(raw, encoding="utf-8")
    _cell_error(tmp_path / "z" / "cell-error.json", "stacks/b", "prod", "E")
    assert sc.cell_errors(str(tmp_path)) == {("stacks/b", "prod"): ("E", "2")}
    assert capsys.readouterr().out == (
        "::warning::a cell error file is not a JSON object of stack, environment, error and "
        "attempt strings; the held plan comment shows no error for its cell\n"
    )


def test_main_refuses_an_unknown_comment_mode(tmp_path, monkeypatch):
    """Mutation: treat any non-empty mode as `held` -- held.md is written."""
    with pytest.raises(SystemExit) as exc:
        _held_main(tmp_path, monkeypatch, "hold")
    assert exc.value.code == "::error::SHIPMATE_COMMENT_MODE must be empty or held (got: 'hold')"
    assert list(tmp_path.iterdir()) == []


def test_the_apply_checks_and_the_gate_follow_the_upsert_step_that_may_fail():
    """A failed comment listing or write fails the upsert step, so neither `Create apply checks`
    nor `Create/refresh gate`, later steps, publishes over a comment that still shows the previous
    head's plan.

    Mutations: move `Create/refresh gate` above `Write the plan comment`; move `Create apply checks`
    back above the mirror step -- red."""
    names = [s.get("name") for s in action_steps("summary")]
    assert (
        names.index("Write the plan comment")
        < names.index("Create apply checks (pending / no-changes)")
        < names.index("Create/refresh gate")
    )


@pytest.mark.parametrize("warned", ["true", "false", ""])
def test_main_writes_the_whole_comment_linking_this_run_at_the_head_sha(
    tmp_path, monkeypatch, warned
):
    """The summary job runs inside the plan run, so this run holds the logs and the artifacts
    the verdict's run link promises. The comment ends at its last cell, with no footer and no
    help hint, whatever `SHIPMATE_DOCTOR_WARNED` holds.

    Mutation: `main` passing `""` for the SHA renders `at an unknown commit`.
    Mutation: appending `FOOTER_HINT` when `SHIPMATE_DOCTOR_WARNED` is `true` -- the `true`
    case, red."""
    monkeypatch.setenv("SHIPMATE_DOCTOR_WARNED", warned)
    _run_main(tmp_path, monkeypatch, [_cell()])
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    run = "https://gh/o/r/actions/runs/1"
    assert body == (
        HEAD + f"🟡 1 of 1 cells change {MAIN_AT}\n\n#### dev-eu: 1 cell, 1 changed\n\n"
        f"<details><summary>{_bare_app(run)}</summary>\n\n```diff\n+   resource added\n\n"
        "Plan: 1 to add, 0 to change, 0 to destroy.\n```\n</details>"
    )


_MAIN_BODY = (
    HEAD + f"🟡 1 of 1 cells change {MAIN_AT}\n\n#### dev-eu: 1 cell, 1 changed\n\n"
    f"<details><summary>{_bare_app('https://gh/o/r/actions/runs/1')}</summary>\n\n```diff\n"
    "+   resource added\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n```\n</details>"
)


def test_main_ends_the_comment_with_the_command_section_when_hints_are_on(tmp_path, monkeypatch):
    """Mutation: `main` never passes `hints` -- no section, red."""
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    _run_main(tmp_path, monkeypatch, [_cell()])
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert body == _MAIN_BODY + "\n\n" + COMMANDS


def test_main_shows_no_command_section_on_a_draft(tmp_path, monkeypatch):
    """`shipmate apply` refuses a draft, so an on-demand plan of one does not invite it.

    Mutation: drop the `SHIPMATE_IS_DRAFT` condition from `main` -- the section shows, red."""
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    monkeypatch.setenv("SHIPMATE_IS_DRAFT", "true")
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == _MAIN_BODY


def test_main_names_the_targeted_environments_it_reads(tmp_path, monkeypatch):
    """Mutation: drop the `SHIPMATE_TARGETED_ENVS` read from `main` -- the bare paragraph, red."""
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    monkeypatch.setenv("SHIPMATE_TARGETED_ENVS", '["dev-eu"]')
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        _MAIN_BODY + "\n\n<details><summary>shipmate commands</summary>\n\n"
        "Comment `shipmate apply dev-eu` to apply dev-eu.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_main_warns_once_and_offers_the_bare_apply_for_a_malformed_targeted_set(
    tmp_path, monkeypatch, capsys
):
    """Mutation: drop the warning -- red; return `names` (None) for `[]` in `env_names` -- the
    section build raises, red; pass `SHIPMATE_ENV_ORDER`'s label -- the warning names
    `env-order`, red."""
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    monkeypatch.setenv("SHIPMATE_TARGETED_ENVS", '{"a":1}')
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == _MAIN_BODY + "\n\n" + COMMANDS
    assert capsys.readouterr().out == (
        "::warning::targeted-envs is not a JSON list of environment names; the commands section "
        "offers the bare shipmate apply\n"
    )


def test_main_orders_environments_by_the_env_order_input(tmp_path, monkeypatch):
    """Mutation: drop the `SHIPMATE_ENV_ORDER` read from `main` -- `live` first by name, red."""
    monkeypatch.setenv("SHIPMATE_ENV_ORDER", '["staging", "live"]')
    _run_main(tmp_path, monkeypatch, [_cell(environment="live"), _cell(environment="staging")])
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert [line for line in body.splitlines() if line.startswith("#### ")] == [
        "#### staging: 1 cell, 1 changed",
        "#### live: 1 cell, 1 changed",
    ]


_FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("name", "tally", "state"),
    [
        ("import-forget", (1, 0, 0, 1, 1), "+1 ~0 -0, 1 import, 1 forget"),
        ("import-only", (0, 0, 0, 1, 0), "+0 ~0 -0, 1 import"),
        ("forget-only", (0, 0, 0, 0, 1), "+0 ~0 -0, 1 forget"),
    ],
)
def test_import_and_forget_counts_from_raw_tofu_captures(name, tally, state):
    """Fixtures: OpenTofu 1.12.4, `tofu show -no-color`, captured raw (the command plan-cell
    runs; tofu omits a zero import or forget count from the tally line). Mutations: discarding
    the import group reddens import-forget and import-only; rendering a zero import count
    reddens forget-only."""
    got = sc.counts(_FIXTURES / f"{name}.plan.txt")
    assert got == tally
    assert sc.state({"changed": True, **dict(zip(_COUNT_KEYS, got, strict=True))}) == state


_DRIFT_BYTES = (_FIXTURES / "drift-deleted.plan.txt").read_bytes()
_DRIFT = _DRIFT_BYTES.decode("utf-8")
_DRIFT_LINES = _DRIFT.splitlines(keepends=True)
_DRIFT_NOTE = "Note: Objects have changed outside of OpenTofu\n"
_COUNTED_1 = "ℹ️ 1 object(s) changed outside OpenTofu; the full note is in this cell's apply check."
_COUNTED_2 = "ℹ️ 2 object(s) changed outside OpenTofu; the full note is in this cell's apply check."
_DRIFT_FOLDED = "\n" + _COUNTED_2 + "\n" + "".join(_DRIFT_LINES[25:])
#: A `kept_bytes` past every plan in these tests: the apply check holds the whole note.
_HOLDS_ALL = sc.CHECK_OUTPUT_CAP
_TRAILER = (
    "\n\n_Truncated; see the cell's apply check in [the Checks tab]"
    "(https://gh/o/r/pull/5/checks)._\n</details>"
)


def test_fold_drift_replaces_the_outside_changes_note_with_one_counted_line():
    """Fixture `drift-deleted.plan.txt`: OpenTofu 1.13.1 on windows_amd64 with provider
    hashicorp/local, `tofu show -no-color stack.otplan > plan.txt` (non-TTY), captured raw after
    deleting a.txt and rewriting b.txt past an apply; sha256
    10b3cef844e26213bdec27da635e882c5b6b98da545fb14e23a94560b8e3af63. Line 2 opens the
    outside-changes note, line 25 is its 77 x U+2500 rule. Mutations: leaving the rule out of the
    replaced span keeps the rule line; counting `has changed` alone renders 0."""
    assert _DRIFT_LINES[1] == _DRIFT_NOTE and _DRIFT_LINES[24:27] == [
        "─" * 77 + "\n",
        "\n",
        "OpenTofu used the selected providers to generate the following execution\n",
    ]
    assert sc.fold_drift(_DRIFT, _HOLDS_ALL) == _DRIFT_FOLDED


def test_fold_drift_counts_a_has_changed_header():
    """Derived from the capture: one `has been deleted` header rewritten to the `has changed`
    form, which no provider at hand could produce. Mutation: counting `has been deleted` alone
    renders 1."""
    derived = _DRIFT.replace(
        "  # local_file.b has been deleted\n", "  # local_file.b has changed\n"
    )
    assert derived != _DRIFT
    assert sc.fold_drift(derived, _HOLDS_ALL) == _DRIFT_FOLDED


@pytest.mark.parametrize("cut", ["before the rule", "inside the rule"])
def test_fold_drift_leaves_a_note_cut_before_its_rule_unchanged(cut):
    """A read cut by SIZE_BUDGET can stop inside the note. Mutations: folding to the end of the
    text when no rule is found reddens both; accepting the last, unterminated line as the rule
    reddens `inside the rule`."""
    text = "".join(_DRIFT_LINES[:24])
    if cut == "inside the rule":
        text += _DRIFT_LINES[24][:10]
    assert sc.fold_drift(text, _HOLDS_ALL) == text


def test_fold_drift_leaves_a_plan_without_the_note_unchanged():
    """Fixture: `import-forget.plan.txt`, raw. Mutation: returning the text without its leading
    newlines on the no-note path drops its first line."""
    text = (_FIXTURES / "import-forget.plan.txt").read_text(encoding="utf-8")
    assert sc.fold_drift(text, _HOLDS_ALL) == text


def test_fold_drift_folds_only_a_note_on_the_first_non_empty_line():
    """Derived from the capture: one line of tofu's own text before the note. Mutation: folding
    the note line wherever it sits folds it."""
    derived = "\nOpenTofu used the selected providers.\n" + "".join(_DRIFT_LINES[1:])
    assert sc.fold_drift(derived, _HOLDS_ALL) == derived


def test_a_cr_in_author_text_cannot_forge_a_drift_note(tmp_path):
    """The text-mode read ends a line at each CR in a heredoc body, so the body forges a column-0
    note line and rule around a planned line; neither is the plan's first line, which tofu
    prints. Mutation: folding the note line wherever it sits hides `hidden`."""
    plan = (
        "\n"
        "OpenTofu will perform the following actions:\n"
        "\n"
        "  # terraform_data.x will be created\n"
        '  + resource "terraform_data" "x" {\n'
        "      + input = <<-EOT\n"
        "            x\rNote: Objects have changed outside of OpenTofu\n"
        "            hidden\n"
        "            y\r" + "─" * 77 + "\n"
        "        EOT\n"
        "    }\n"
        "\n"
        "Plan: 1 to add, 0 to change, 0 to destroy.\n"
    )
    _write_cell(tmp_path, _cell(), plan)
    [(_, text)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert text == plan.replace("\r", "\n")


def _note_of_bytes(size):
    """A note of `size` UTF-8 bytes from the text's start through its rule's newline, mostly
    two-byte `é`, so its characters stay far under its bytes."""
    head = "\n" + _DRIFT_NOTE + "  # x.y has been deleted\n"
    rule = "─" * 77 + "\n"
    wide = "  " + "é" * 98 + "\n"
    k, rest = divmod(size - len((head + rule).encode("utf-8")), len(wide.encode("utf-8")))
    return head + wide * k + "  " + "a" * (rest - 3) + "\n" + rule


_URL = "https://github.com/acme/demo/actions/runs/123456789"
#: The apply check's cut room for a plan with no backtick run: the cap less `fence("", "```")`
#: and the trailer naming `_URL`, both hand-written.
_ROOM = (
    sc.CHECK_OUTPUT_CAP
    - len("```diff\n\n```")
    - len(
        "\n\n_Truncated; the plan job's raw log in [the plan run]"
        "(https://github.com/acme/demo/actions/runs/123456789) has the full plan._"
    )
)
#: ASCII lines enough to cut any plan they end.
_LONG_TAIL = "  + padded resource line for the cut\n" * 2_000


def _folds(tmp_path, plan, url=_URL):
    """(`load_cells` folded the note, the apply check's summary holds the note through its rule)
    for the one cell whose plan text is `plan`."""
    d = tmp_path / f"t{len(list(tmp_path.iterdir()))}"
    d.mkdir()
    _write_cell(d, _cell(), plan)
    [(_, text)] = sc.load_cells(str(d), url)
    summary = pc.check_output(_cell(), plan.encode("utf-8"), url)["summary"]
    note = plan[: plan.index("─" * 77) + 77]
    return text.startswith("\n" + _COUNTED_1 + "\n"), sc.diff_map(note) in summary


@pytest.mark.parametrize(
    ("size", "expected"), [(_ROOM + 1, (True, True)), (_ROOM + 2, (False, False))]
)
def test_the_fold_agrees_with_the_cut_apply_check_at_its_byte_boundary(tmp_path, size, expected):
    """The counted line says the apply check holds the full note, so the note folds exactly when
    the check `pending-checks` builds holds it through its rule. A `size`-byte note ends its rule
    at byte `size - 1`, and the cut keeps a line whose newline is byte `_ROOM + 1`. Mutations:
    `room` for `room + 1` in the cut; restore the 1,024-byte margin (`_CHECK_FRAME`)."""
    note = _note_of_bytes(size)
    assert len(note.encode("utf-8")) == size and len(note) < sc.SIZE_BUDGET
    assert _folds(tmp_path, note + _LONG_TAIL) == expected


def test_a_note_folds_when_the_whole_plan_fits_the_check_uncut(tmp_path):
    """A note longer than the cut room still folds when the whole fenced plan fits the cap,
    since that check holds every line. Mutation: measure the fold against the cut branch only
    (an uncut plan keeps nothing)."""
    note = _note_of_bytes(_ROOM + 40)
    plan = note + "\nPlan: 1 to add, 0 to change, 0 to destroy.\n"
    assert len(plan.encode("utf-8")) + len("```diff\n```") <= sc.CHECK_OUTPUT_CAP
    assert _folds(tmp_path, plan) == (True, True)


def test_a_backtick_run_past_the_comment_read_widens_the_check_fence(tmp_path):
    """The check's fence is sized over its whole 65,536-character prefix; a 2,000-backtick run
    between character 60,000 and that prefix's end takes room from the note, which `fold_drift`
    reading only the first 60,000 characters cannot see. Mutation: size the fence over the
    60,000-character text in `load_cells`."""
    note = _note_of_bytes(_ROOM - 1_000)
    pad = "  + p\n" * ((60_100 - len(note)) // 6 + 1)
    run = "`" * 2_000 + "\n"
    plain = note + pad + _LONG_TAIL
    ticked = note + pad + run + _LONG_TAIL
    assert 60_000 < ticked.index("`") < ticked.index("`") + 2_000 < sc.CHECK_OUTPUT_CAP + 1
    assert _folds(tmp_path, plain) == (True, True)
    assert _folds(tmp_path, ticked) == (False, False)


def test_a_longer_run_url_moves_the_boundary_down_by_its_extra_length(tmp_path):
    """The trailer names the run URL, so each character it adds takes a byte from the note.
    Mutation: a trailer whose length does not depend on the URL."""
    longer = _URL + "/attempts/1"
    extra = len(longer) - len(_URL)
    note = _note_of_bytes(_ROOM + 1)
    assert _folds(tmp_path, note + _LONG_TAIL) == (True, True)
    assert _folds(tmp_path, note + _LONG_TAIL, longer) == (False, False)
    assert _folds(tmp_path, _note_of_bytes(_ROOM + 1 - extra) + _LONG_TAIL, longer) == (True, True)


def test_load_cells_reads_a_long_plan_without_a_note_unchanged(tmp_path):
    """No fold, no change: the text is the plan's first SIZE_BUDGET characters, read through
    the check's longer prefix. Mutation: return the check's whole prefix."""
    plan = "  + x\n" * 20_000
    _write_cell(tmp_path, _cell(), plan)
    [(_, text)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert text == plan[: sc.SIZE_BUDGET]


def test_fold_drift_ignores_an_indented_note_header():
    """Derived from the capture: the header indented, as author text renders. Mutation:
    stripping all leading whitespace, not only newlines, folds it."""
    derived = _DRIFT.replace(_DRIFT_NOTE, "  " + _DRIFT_NOTE, 1)
    assert derived != _DRIFT
    assert sc.fold_drift(derived, _HOLDS_ALL) == derived


def test_load_cells_folds_the_drift_note_and_keeps_plan_txt_and_its_counts(tmp_path):
    """The apply check, step summary and digest read plan.txt themselves, so it must stay the
    raw capture. Mutations: dropping the fold from `load_cells` keeps the note; writing the
    folded text back to plan.txt reddens the byte comparison."""
    _write_cell(tmp_path, _cell(), _DRIFT)
    [(cell, text)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert text == _DRIFT_FOLDED
    assert tuple(cell[k] for k in _COUNT_KEYS) == (2, 1, 0, 0, 0)
    assert (tmp_path / "cell-summary.dev-eu.x" / "plan.txt").read_bytes() == _DRIFT_BYTES


def test_the_counted_drift_line_renders_verbatim_inside_the_fold_out_fence():
    """`diff_map` leaves the counted line in place: it starts with no change sign. Mutation:
    a replacement starting with `~ ` is rewritten to `! `."""
    section = sc.render_section("L", sc.fold_drift(_DRIFT, _HOLDS_ALL), sc.SIZE_BUDGET)
    lines = section.splitlines()
    start = lines.index("```diff")
    assert lines[start + 1 : start + 3] == ["", _COUNTED_2]


def test_a_cut_read_with_a_folded_drift_note_stays_visibly_cut(tmp_path):
    """The fold shrinks the first SIZE_BUDGET read; the top-up keeps the text at SIZE_BUDGET,
    above every section limit, so the fold-out still carries the trailer. Mutations: dropping
    the top-up read loses the tail and the trailer; counting the folded text instead of
    plan.txt misses the `Plan:` line past SIZE_BUDGET and renders ?."""
    rest = "\n" + "  + resource line padded to a fixed width for this test case\n" * 1_000
    rest += "\nPlan: 7 to add, 0 to change, 0 to destroy.\n"
    _write_cell(tmp_path, _cell(), "".join(_DRIFT_LINES[:25]) + rest)
    [(cell, text)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert text == ("\n" + _COUNTED_2 + "\n" + rest)[: sc.SIZE_BUDGET]
    assert tuple(cell[k] for k in _COUNT_KEYS) == (7, 0, 0, 0, 0)
    body = sc.build_comment([(cell, text)], {}, RUN_URL, SHA)[0]
    assert body.endswith(_TRAILER)


def test_a_fold_that_lengthens_the_read_is_cut_to_the_budget(tmp_path):
    """Derived from the capture: a one-character rule and a single drift header, a block shorter
    than the counted line (tofu's own 77-character rule never is). Mutation: drop the cut to
    SIZE_BUDGET after the fold."""
    block = "\n" + _DRIFT_NOTE + "  # x.y has been deleted\n─\n"
    tail = "  + b\n" * 12_000
    _write_cell(tmp_path, _cell(), block + tail)
    [(_, text)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert text == ("\n" + _COUNTED_1 + "\n" + tail)[: sc.SIZE_BUDGET]


def test_a_note_ending_past_the_comment_budget_folds_when_the_check_holds_it(tmp_path):
    """The fold reads the check's whole prefix, so a note ending between character 60,000 and
    the end of what the check keeps folds too. Mutation: fold only the first SIZE_BUDGET
    characters (the rule is past them)."""
    head = "\n" + _DRIFT_NOTE + "  # x.y has been deleted\n"
    note = head + "  " + "a" * 61_000 + "\n" + "─" * 77 + "\n"
    assert note.index("─") > sc.SIZE_BUDGET and len(note.encode("utf-8")) < _ROOM
    assert _folds(tmp_path, note + _LONG_TAIL) == (True, True)


def test_a_fold_shrinking_the_check_prefix_below_the_budget_is_topped_up_from_the_file(tmp_path):
    """A 20,000-character note folds out of the check's prefix, leaving it under SIZE_BUDGET; the
    rest comes from the file, continuing where the prefix ended. Mutation: drop the top-up read
    (the text ends short)."""
    head = "\n" + _DRIFT_NOTE + "  # x.y has been deleted\n"
    note = head + "  " + "a" * 20_000 + "\n" + "─" * 77 + "\n"
    tail = "".join(f"  + line {i:06d}\n" for i in range(6_000))
    assert len(note + tail) > sc.CHECK_OUTPUT_CAP + 1
    _write_cell(tmp_path, _cell(), note + tail)
    [(_, text)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert text == ("\n" + _COUNTED_1 + "\n" + tail)[: sc.SIZE_BUDGET]


def test_a_line_separator_in_the_note_is_measured_as_the_check_maps_it(tmp_path):
    """`diff_map` ends a line at U+2028 and writes one byte for its three, so a note over the cut
    room in raw bytes and within it mapped is held whole and folds. Mutation: measure the raw
    note against `kept_bytes`."""
    seps = 50
    base = _note_of_bytes(_ROOM + 1 - seps)
    note = base.replace("  é", "  é" + "\u2028" * seps, 1)
    assert len(note.encode("utf-8")) > _ROOM + 1 == len(sc.diff_map(note).encode("utf-8")) + 1
    assert _folds(tmp_path, note + _LONG_TAIL) == (True, True)


def test_a_plan_without_the_note_builds_no_check_frame(tmp_path, monkeypatch):
    """An unchanged cell pays nothing for the fold. Mutation: call `check_frame` for every plan."""

    def refuse(*_):
        raise AssertionError("check_frame called")

    monkeypatch.setattr(sc, "check_frame", refuse)
    _write_cell(tmp_path, _cell(), "  + x\n" * 100)
    [(_, text)] = sc.load_cells(str(tmp_path), RUN_URL)
    assert text == "  + x\n" * 100


#: The Build step's check-runs projection, hand-written.
_BUILD_JQ = ".check_runs[] | {name, html_url, id, conclusion}"
_BUILD_LISTING = (
    '{"name": "shipmate / plan / dev / a", "html_url": "https://gh/c/1", "id": 1, '
    '"conclusion": "failure"}\n'
)


def _run_build(tmp_path, checks_rc=0):
    """Run `Build comment + gate state` with no cell summaries; return (process, gh calls)."""
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "HEAD_SHA": SHA,
        "GITHUB_ACTION_PATH": str(ACTIONS / "summary"),
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_SERVER_URL": "https://gh",
        "GITHUB_RUN_ID": "1",
        "GITHUB_RUN_NUMBER": "1",
        "GITHUB_OUTPUT": str(tmp_path / "out.txt"),
    }
    return run_with_gate_gh(
        tmp_path,
        step_by("summary", name="Build comment + gate state")["run"],
        env,
        sha=SHA,
        checks=_BUILD_LISTING,
        checks_rc=checks_rc,
        checks_jq=_BUILD_JQ,
    )


@bash_only
def test_the_build_step_lists_the_heads_check_runs_with_its_projection(tmp_path):
    """Mutation: drop `html_url` from the projection -> the stub refuses the call, the step
    degrades, and the recorded argv differs."""
    proc, calls = _run_build(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert calls == [
        [
            "api",
            "--paginate",
            f"repos/acme/demo/commits/{SHA}/check-runs?filter=all&per_page=100",
            "--jq",
            _BUILD_JQ,
            *API_VERSION_ARGS,
        ]
    ]
    assert (tmp_path / "check-runs.jsonl").read_text(encoding="utf-8") == _BUILD_LISTING


@bash_only
def test_a_failed_build_listing_warns_and_renders_from_an_empty_file(tmp_path):
    """Reviewer-facing links only, so the step degrades and the gate is still written.
    Mutations: delete the `::warning::` echo -> stdout loses the line; replace the `if ! ...; fi`
    with the bare listing -> `set -e` fails the step."""
    proc, _ = _run_build(tmp_path, checks_rc=1)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == (
        "::warning::check-runs listing failed; comment links degrade to the workflow-run URL\n"
    )
    assert (tmp_path / "check-runs.jsonl").read_text(encoding="utf-8") == ""


#: Two changed cells and one unchanged, in `dev-eu`; `cell-lock marks` keys are `<stack> / <env>`.
_LOCK_CELLS = [
    (_cell(), "  + one"),
    (_cell(stack="stacks/db"), None),
    (_cell(changed=False, stack="stacks/dns"), None),
]


def test_a_changed_cell_another_pull_request_holds_names_its_holder():
    """A known holder renders its number, an unknown one `an unknown holder`. An unchanged cell
    is never marked: it has nothing to apply. Mutations: drop `cell["changed"] and` -- the dns
    line gains a marker, red; key the lookup by the bare stack -- no marker, red."""
    locks = {"stacks/app / dev-eu": 12, "stacks/db / dev-eu": None, "stacks/dns / dev-eu": 9}
    assert sc.build_comment(_LOCK_CELLS, CHECKS, RUN_URL, SHA, locks=locks)[0] == (
        HEAD + f"🟡 2 of 3 cells change {AT}\n\n"
        "#### dev-eu: 3 cells, 2 changed\n\n"
        f"<details><summary>{_bare_app('https://ck/app-eu')} 🔒 locked by #12</summary>\n\n"
        "```diff\n+   one\n```\n</details>\n\n"
        '🟡 stacks/db: +1 ~0 -0 <a href="https://gh/run/1">plan</a> 🔒 locked by an unknown '
        "holder\n"
        '🟢 stacks/dns: no changes <a href="https://gh/run/1">plan</a>'
    )


def test_lock_who_names_a_holder_and_an_unknown_holder():
    """The one spelling every lock surface renders. Mutation: change either text in
    `_shipmate.lock_who` -- red here, and in the plan, apply and evict pins."""
    assert (_shipmate.lock_who(7), _shipmate.lock_who(None)) == ("#7", "an unknown holder")


_UNMARKED_LOCK_BODY = (
    HEAD + f"🟡 1 of 1 cells change {MAIN_AT}\n\n#### dev-eu: 1 cell, 1 changed\n\n"
    f"<details><summary>{_bare_app('https://gh/o/r/actions/runs/1')}</summary>\n\n```diff\n"
    "+   resource added\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n```\n</details>"
)


def test_main_marks_a_locked_cell_and_leaves_every_output_as_it_was(tmp_path, monkeypatch):
    """The marker is reviewer-facing only: the gate and the comment mode read `count`, `pending`
    and `missing`, which must not move. Mutation: drop the `SHIPMATE_LOCKS` read from `main` --
    no marker, red."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    unmarked = _run_main(tmp_path / "a", monkeypatch, [_cell()])
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    marked = _run_main(tmp_path / "b", monkeypatch, [_cell()])
    assert marked == unmarked
    assert (tmp_path / "b" / "comment.md").read_text(encoding="utf-8") == (
        _UNMARKED_LOCK_BODY.replace("plan</a></summary>", "plan</a> 🔒 locked by #12</summary>")
    )


@pytest.mark.parametrize("raw", [None, ""], ids=["absent", "empty"])
def test_main_renders_no_marker_without_locks(tmp_path, monkeypatch, capsys, raw):
    """A failed or skipped marks step leaves `SHIPMATE_LOCKS` empty; the comment renders as
    before, with no warning of its own (the marks step already warned). Mutation: drop
    `lock_marks`' empty-value return -- the empty case warns, red."""
    if raw is not None:
        monkeypatch.setenv("SHIPMATE_LOCKS", raw)
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == _UNMARKED_LOCK_BODY
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "raw", ["not json", '["stacks/app / dev-eu"]', '{"stacks/app / dev-eu": "12"}']
)
def test_main_warns_and_marks_nothing_for_malformed_locks(tmp_path, monkeypatch, capsys, raw):
    """A holder renders after `#`, so only an int or null may reach the comment. Mutation: drop
    the holder type check -- the string holder renders `#12`, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", raw)
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == _UNMARKED_LOCK_BODY
    assert capsys.readouterr().out == (
        "::warning::the cell locks are not a JSON map of holders; the plan comment marks none\n"
    )


_STACKED_7 = (
    '🟡 stacks/app: +1 ~0 -0 <a href="https://ck/app-eu">plan</a> 🔒 locked by #7, stacked on '
    "this pull request"
)
_PLAIN_7 = '🟡 stacks/app: +1 ~0 -0 <a href="https://ck/app-eu">plan</a> 🔒 locked by #7'


def test_a_changed_cell_locked_by_a_stacked_holder_says_to_retarget_it():
    """The cell line keeps the short marker for a chained holder too; the stacked line names
    the chain. Mutations: drop the `holder in stacked` check -- a holder not in `stacked`
    renders the stacked text, red; drop the `default_branch` check -- red; append
    `stacked_through` of the chain -- the chained line, red."""
    locks = {"stacks/app / dev-eu": 7}
    line = functools.partial(sc._plan_line, _cell(), "https://ck/app-eu", locks)
    assert line({7: ()}, "main") == _STACKED_7
    assert line({7: (5, 6)}, "main") == _STACKED_7
    assert line({5: ()}, "main") == _PLAIN_7
    assert line({7: ()}, "") == _PLAIN_7
    assert line() == _PLAIN_7


def test_an_unchanged_cell_locked_by_a_stacked_holder_renders_no_stacked_text():
    """Only a changed cell has a plan to apply. Mutation: key `stacked_hold`'s count by the bare
    `<stack> / <env>` in place of `_lock_key` -- the gate text names #7, red."""
    locks = {"stacks/dns / dev-eu": 7}
    cell = _cell(changed=False, stack="stacks/dns")
    assert sc._plan_line(cell, "u", locks, {7: ()}, "main") == (
        '🟢 stacks/dns: no changes <a href="u">plan</a>'
    )
    assert sc.stacked_hold([cell], locks, {7: ()}, "main") == ""


def test_the_stacked_gate_text_names_the_lowest_stacked_holder_and_its_cells():
    """Two changed cells held by #7, one by #5, an unchanged one by #3, all stacked. Mutation:
    `max` in place of `min` -- `stacked #7 holds 2 cell(s)`, red."""
    cells = [_cell(stack=s) for s in ("a", "b", "c")] + [_cell(stack="d", changed=False)]
    locks = {"a / dev-eu": 7, "b / dev-eu": 7, "c / dev-eu": 5, "d / dev-eu": 3}
    stacked = {3: (), 5: (4, 2), 7: ()}
    assert sc.stacked_hold(cells, locks, stacked, "main") == (
        "stacked #5 holds 1 cell(s); retarget it to main and merge it first"
    )
    assert sc.stacked_hold(cells, locks, stacked, "") == ""
    assert sc.stacked_hold(cells, locks, {}, "main") == ""


def test_the_stacked_lines_name_each_stacked_holder_once_lowest_first():
    """Two changed cells held by #7, one by #5 (through #4, #2), an unchanged one by #3, one by
    #9 of unknown stacking after a failed read and an exhausted #7 (never both in one
    `marks` output, but each line renders on its own), which follow the stacked lines. dev-eu
    is blocked by #5 and #7, so neither unknown line offers the eviction. Mutations:
    `sorted(set(held), reverse=True)` -- #7 first, red; `len(held)` in place of
    `held.count(h)` -- red."""
    cells = [_cell(stack=s) for s in ("a", "b", "c", "e")] + [_cell(stack="d", changed=False)]
    locks = {"a / dev-eu": 7, "b / dev-eu": 7, "c / dev-eu": 5, "d / dev-eu": 3, "e / dev-eu": 9}
    stacked = {3: (), 5: (4, 2), 7: ()}
    unknown = {9: "a read failed", 7: "ignored: #7 is stacked"}
    blocked = {"dev-eu": [5, 7]}
    assert sc.stacked_lines(cells, locks, stacked, "main", unknown, blocked) == [
        (
            "🔒 #5 is stacked on this pull request through #4, #2 and holds 1 of its changed "
            "cell(s). Retarget #5 to main, apply it and merge it first, or close it. Then "
            "re-plan this pull request. If the lock remains, use `shipmate unlock <env> --evict` "
            "once #5's apply and auto runs have ended."
        ),
        (
            "🔒 #7 is stacked on this pull request and holds 2 of its changed cell(s). Retarget "
            "#7 to main, apply it and merge it first, or close it. Then re-plan this pull "
            "request. If the lock remains, use `shipmate unlock <env> --evict` once #7's apply "
            "and auto runs have ended."
        ),
        (
            "🔒 could not tell whether #7 is stacked on this pull request (ignored: #7 is "
            "stacked); the eviction is blocked by #5, #7"
        ),
        (
            "🔒 could not tell whether #9 is stacked on this pull request (a read failed); the "
            "eviction is blocked by #5, #7"
        ),
    ]
    assert sc.stacked_lines(cells, locks, stacked, "", unknown, blocked) == []


def test_an_unknown_holder_offers_the_eviction_only_where_nothing_blocks_it():
    """#9 holds cells in dev-eu and prod, #12 only in prod; #7 blocks dev-eu. #9's line names
    #7 although prod's eviction is offered, so no line invites a refused eviction.
    Mutations: return the hint whenever any of the holder's environments is free -- #9's line
    offers the eviction, red; take every blocked environment's holders in place of those of
    `envs` -- #12 names #7, red."""
    cells = [_cell(stack="a"), _cell(stack="b", environment="prod"), _cell(stack="c")]
    cells.append(_cell(stack="d", environment="prod"))
    locks = {"a / dev-eu": 9, "b / prod": 9, "c / dev-eu": 7, "d / prod": 12}
    unknown = {9: "HTTP 502", 12: "HTTP 404"}
    blocked = sc.blocked_envs(cells, locks, {7})
    assert blocked == {"dev-eu": [7]}
    assert sc.stacked_lines(cells, locks, {}, "main", unknown, blocked) == [
        (
            "🔒 could not tell whether #9 is stacked on this pull request (HTTP 502); the "
            "eviction is blocked by #7"
        ),
        (
            "🔒 could not tell whether #12 is stacked on this pull request (HTTP 404); re-plan "
            "or try the eviction once its apply and auto runs have ended"
        ),
    ]


def test_three_hundred_cells_locked_by_a_stacked_holder_stay_under_the_hard_cap():
    """The explanation renders once, not per cell. Mutation: append `. Retarget #7 to main, apply
    it and merge it first, or close it. Then re-plan this pull request.` to each stacked cell line
    in `_plan_line` -- the cell lines alone pass HARD_CAP and the build refuses, red."""
    cells = [(_cell(stack=f"stacks/{'s' * 40}{i:03}"), None) for i in range(300)]
    locks = {f"stacks/{'s' * 40}{i:03} / dev-eu": 7 for i in range(300)}
    body = sc.build_comment(
        cells, {}, RUN_URL, SHA, locks=locks, stacked={7: ()}, default_branch="main"
    )[0]
    assert len(body) <= sc.HARD_CAP
    assert body.count(", stacked on this pull request") == 300
    assert body.count("🔒 #7 is stacked on this pull request and holds 300 of its changed") == 1


def test_a_256_cell_plan_with_a_20_link_chain_stays_under_the_hard_cap():
    """The chain renders once, on the stacked line. Mutation: append `stacked_through` of the
    chain to every cell line -- the cell lines alone pass HARD_CAP and the build refuses,
    red."""
    chain = tuple(range(10001, 10021))
    cells = [(_cell(stack=f"stacks/{'s' * 40}{i:03}"), None) for i in range(256)]
    locks = {f"stacks/{'s' * 40}{i:03} / dev-eu": 99999 for i in range(256)}
    body = sc.build_comment(
        cells, {}, RUN_URL, SHA, locks=locks, stacked={99999: chain}, default_branch="main"
    )[0]
    assert len(body) <= sc.HARD_CAP
    through = "through " + ", ".join(f"#{n}" for n in chain)
    assert body.count(through) == 1
    assert body.count(", stacked on this pull request") == 256


def test_the_open_lines_name_each_open_holder_once_lowest_first():
    """#8 holds two changed cells, #1 one, #3 an unchanged one, #9 is not open. Mutations: count
    the locks in place of the changed cells -- #3 renders, red; drop `sorted` -- #8 first (the
    set order of 8 and 1), red; `len(held)` in place of `held.count(h)` -- red."""
    cells = [_cell(stack=s) for s in ("a", "b", "c", "e")] + [_cell(stack="d", changed=False)]
    locks = {"a / dev-eu": 8, "b / dev-eu": 8, "c / dev-eu": 1, "d / dev-eu": 3, "e / dev-eu": 9}
    assert sc.open_lines(cells, locks, {1, 3, 8}) == [
        (
            "🔒 #1 is open and holds 1 of the changed cell(s). Leave them until #1 merges or "
            "closes: this plan would undo what it applied."
        ),
        (
            "🔒 #8 is open and holds 2 of the changed cell(s). Leave them until #8 merges or "
            "closes: this plan would undo what it applied."
        ),
    ]


_OPEN_UNREAD = (
    "::warning::the open lock holders are not a JSON list of pull request numbers; the plan "
    "comment names none\n"
)


@pytest.mark.parametrize(
    ("raw", "line", "warning"),
    [
        (
            "[12]",
            (
                "🔒 #12 is open and holds 1 of the changed cell(s). Leave them until #12 merges or "
                "closes: this plan would undo what it applied.\n\n"
            ),
            "",
        ),
        ("[]", "", ""),
        ("", "", ""),
        ('["12"]', "", _OPEN_UNREAD),
    ],
    ids=["open", "none", "empty", "string"],
)
def test_main_renders_the_open_holder_line(tmp_path, monkeypatch, capsys, raw, line, warning):
    """The gate text stays empty. Mutations: drop the `SHIPMATE_OPEN_HOLDERS` read from `main` --
    no line, red; drop `open_marks`' empty-value return -- the empty case warns, red; drop its
    malformed check -- red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_OPEN_HOLDERS", raw)
    monkeypatch.setenv("SHIPMATE_DEFAULT_BRANCH", "main")
    out = _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        _UNMARKED_LOCK_BODY.replace(
            "plan</a></summary>", "plan</a> 🔒 locked by #12</summary>"
        ).replace("#### dev-eu", f"{line}#### dev-eu")
    )
    assert _stacked_hold_output(out) == ["stacked_hold="]
    assert capsys.readouterr().out == warning


def _stacked_hold_output(text):
    return [line for line in text.splitlines() if line.startswith("stacked_hold=")]


_STACKED_LOCK_BODY = (
    HEAD + f"🟡 1 of 1 cells change {MAIN_AT}\n\n"
    "🔒 #12 is stacked on this pull request and holds 1 of its changed cell(s). Retarget #12 "
    "to main, apply it and merge it first, or close it. Then re-plan this pull request. If the "
    "lock remains, use `shipmate unlock <env> --evict` once #12's apply and auto runs have "
    "ended.\n\n"
    "#### dev-eu: 1 cell, 1 changed\n\n"
    f"<details><summary>{_bare_app('https://gh/o/r/actions/runs/1')} 🔒 locked by #12, stacked "
    "on this pull request</summary>\n\n```diff\n"
    "+   resource added\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n```\n</details>"
)


def test_main_renders_the_stacked_line_and_writes_the_gate_text(tmp_path, monkeypatch, capsys):
    """Mutation: drop the `SHIPMATE_STACKED` read from `main` -- plain marker and an empty
    `stacked_hold`, red; read the default branch from another variable -- red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_STACKED", '{"12": []}')
    monkeypatch.setenv("SHIPMATE_DEFAULT_BRANCH", "main")
    out = _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == _STACKED_LOCK_BODY
    assert _stacked_hold_output(out) == [
        "stacked_hold=stacked #12 holds 1 cell(s); retarget it to main and merge it first"
    ]
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("stacked", "branch"),
    [(None, "main"), ("", "main"), ("{}", "main"), ('{"12": []}', ""), ('{"12": []}', None)],
    ids=["stacked-absent", "stacked-empty", "none-stacked", "branch-empty", "branch-absent"],
)
def test_main_degrades_to_the_plain_marker(tmp_path, monkeypatch, capsys, stacked, branch):
    """A failed holder read leaves the holder out of `stacked` (`none-stacked`), as does an empty
    head ref. Mutation: drop `_plan_line`'s `default_branch` check -- the branch cases render the
    stacked marker, red; drop `_stacked_held`'s -- they write a gate text and a stacked line,
    red; drop
    `stacked_marks`' empty-value return -- the empty case warns, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    for name, value in (("SHIPMATE_STACKED", stacked), ("SHIPMATE_DEFAULT_BRANCH", branch)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    out = _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        _UNMARKED_LOCK_BODY.replace("plan</a></summary>", "plan</a> 🔒 locked by #12</summary>")
    )
    assert _stacked_hold_output(out) == ["stacked_hold="]
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "raw",
    ["not json", "[12]", '{"12": 12}', '{"012": []}', '{"x": []}', '{"12": ["5"]}', "12"],
    ids=["not-json", "list", "int-value", "leading-zero", "not-a-number", "string-link", "int"],
)
def test_main_warns_and_renders_the_plain_marker_for_malformed_stacked(
    tmp_path, monkeypatch, capsys, raw
):
    """Degrades as `lock_marks` does. Mutations: drop the key check -- leading-zero and
    not-a-number pass, red (not-a-number raises); drop the value check -- int-value and
    string-link pass, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_STACKED", raw)
    monkeypatch.setenv("SHIPMATE_DEFAULT_BRANCH", "main")
    out = _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        _UNMARKED_LOCK_BODY.replace("plan</a></summary>", "plan</a> 🔒 locked by #12</summary>")
    )
    assert _stacked_hold_output(out) == ["stacked_hold="]
    assert capsys.readouterr().out == (
        "::warning::the stacked lock holders are not a JSON map of pull request numbers; the "
        "plan comment names none\n"
    )


_UNKNOWN_LOCK_BODY = (
    HEAD + f"🟡 1 of 1 cells change {MAIN_AT}\n\n"
    "🔒 could not tell whether #12 is stacked on this pull request (gh: @<!-- -->x | HTTP "
    "502); the eviction is blocked by #12\n\n"
    "#### dev-eu: 1 cell, 1 changed\n\n"
    f"<details><summary>{_bare_app('https://gh/o/r/actions/runs/1')} 🔒 locked by "
    "#12</summary>\n\n```diff\n"
    "+   resource added\n\nPlan: 1 to add, 0 to change, 0 to destroy.\n```\n</details>\n\n"
    "<details><summary>shipmate commands</summary>\n\n"
    "Comment `shipmate apply` to apply this plan.\n\n"
    "Comment `shipmate help` for every command.\n\n"
    "</details>"
)


def test_main_renders_the_unknown_line_and_offers_no_eviction(tmp_path, monkeypatch, capsys):
    """A walk out of pages, which `cell-lock` names blocking: the reason renders on one line,
    through `_md_name`; evict would refuse, so its line goes and the unknown line names the
    blocker; the gate text stays empty. Mutations: drop the `SHIPMATE_STACKED_UNKNOWN` read
    from `main` -- no line, red; drop the `SHIPMATE_BLOCKING` read -- an evict line, red; drop
    `one_line` -- the line splits, red; drop `_md_name` -- the `@` mentions, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_STACKED_UNKNOWN", json.dumps({"12": "gh: @x\nHTTP 502"}))
    monkeypatch.setenv("SHIPMATE_BLOCKING", "[12]")
    monkeypatch.setenv("SHIPMATE_DEFAULT_BRANCH", "main")
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    out = _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == _UNKNOWN_LOCK_BODY
    assert _stacked_hold_output(out) == ["stacked_hold="]
    assert capsys.readouterr().out == ""


_BLOCKING_UNREAD = (
    "::warning::the blocking lock holders are not a JSON list of pull request numbers; the plan "
    "comment treats only the stacked and open holders as blocking\n"
)


def test_main_reads_an_unreadable_blocking_as_the_stacked_holders(tmp_path, monkeypatch, capsys):
    """#12 is stacked and `blocking` is malformed: a stacked holder always blocks, so dev-eu
    has no evict line, with one warning. Mutation: return `set()` in place of the fallback
    -- the evict line renders, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_STACKED", '{"12": []}')
    monkeypatch.setenv("SHIPMATE_BLOCKING", '["12"]')
    monkeypatch.setenv("SHIPMATE_DEFAULT_BRANCH", "main")
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        f"{_STACKED_LOCK_BODY}\n\n{COMMANDS}"
    )
    assert capsys.readouterr().out == _BLOCKING_UNREAD


def test_main_reads_an_unreadable_blocking_as_the_open_holders(tmp_path, monkeypatch, capsys):
    """An open holder of a drift pull request's cells always blocks too. Mutation: return
    `set(stacked)` from `blocking_marks` -- the evict line renders, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_OPEN_HOLDERS", "[12]")
    monkeypatch.setenv("SHIPMATE_BLOCKING", '["12"]')
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    _run_main(tmp_path, monkeypatch, [_cell()])
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert body.endswith(f"</details>\n\n{COMMANDS}")
    assert capsys.readouterr().out == _BLOCKING_UNREAD


@pytest.mark.parametrize(
    ("raw", "warning"),
    [
        ("[]", ""),
        ("", ""),
        ('{"12": 1}', _BLOCKING_UNREAD),
        ('["12"]', _BLOCKING_UNREAD),
        ("[0]", _BLOCKING_UNREAD),
        ("[true]", _BLOCKING_UNREAD),
        ("not json", _BLOCKING_UNREAD),
    ],
    ids=["none", "empty", "object", "string", "zero", "bool", "not-json"],
)
def test_main_offers_eviction_past_a_failed_read(tmp_path, monkeypatch, capsys, raw, warning):
    """`cell-lock` leaves a failed read out of `blocking`; an unreadable `blocking` degrades to
    none with one warning. Mutations: read every unknown holder as blocking in `main`
    (`blocking | unknown.keys()`) -- no evict line and no remedy, red; drop `blocking_marks`'
    element check -- string, zero and bool pass silently, red; `isinstance(h, int)` for
    `type(h) is int` -- bool passes silently, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_STACKED_UNKNOWN", json.dumps({"12": "HTTP 502"}))
    monkeypatch.setenv("SHIPMATE_BLOCKING", raw)
    monkeypatch.setenv("SHIPMATE_DEFAULT_BRANCH", "main")
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == _UNKNOWN_LOCK_BODY.replace(
        "(gh: @<!-- -->x | HTTP 502); the eviction is blocked by #12",
        "(HTTP 502); re-plan or try the eviction once its apply and auto runs have ended",
    ).replace(
        "Comment `shipmate help`",
        "Once the apply and auto runs of #12 have ended, comment `shipmate unlock "
        "dev-eu --evict` to release the locks #12 holds; applying this pull request after that "
        "may overwrite what #12 applied to dev-eu.\n\n"
        "Comment `shipmate help`",
    )
    assert capsys.readouterr().out == warning


@pytest.mark.parametrize(
    "raw",
    [
        '{"12": 5}',
        '["x"]',
        '{"012": "x"}',
        '{"12": {"reason": "x"}}',
    ],
    ids=["int", "list", "leading-zero", "object"],
)
def test_main_warns_on_malformed_unknown_holders(tmp_path, monkeypatch, capsys, raw):
    """Mutation: drop the value check in `unknown_marks` -- `{"12": 5}` raises, red."""
    monkeypatch.setenv("SHIPMATE_LOCKS", '{"stacks/app / dev-eu": 12}')
    monkeypatch.setenv("SHIPMATE_STACKED_UNKNOWN", raw)
    monkeypatch.setenv("SHIPMATE_DEFAULT_BRANCH", "main")
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        _UNMARKED_LOCK_BODY.replace("plan</a></summary>", "plan</a> 🔒 locked by #12</summary>")
    )
    assert capsys.readouterr().out == (
        "::warning::the lock holders of unknown stacking are not a JSON map of pull request "
        "numbers; the plan comment names none\n"
    )


_MARKS = "Mark cells another pull request holds"
#: The marks step's whole run, hand-written. Its handler is a scoped degrade: the marker is
#: reviewer-facing, and `Create/refresh gate` is a later step.
MARKS_RUN = [
    "set -euo pipefail",
    'if ! python3 "$GITHUB_ACTION_PATH/../../scripts/cell-lock" marks 2>marks.err; then',
    "sed 's/^::error::/::warning::/' marks.err >&2",
    'echo "::warning::could not read the cell locks; the plan comment marks no locked cell"',
    "exit 0",
    "fi",
    "cat marks.err >&2",
]


def test_the_marks_step_reads_the_planned_cells_with_the_plan_token():
    """`SHIPMATE_LOCKS` on the build step is pinned with that step's whole env. Mutations: bind
    `SHIPMATE_CELLS` to another input -- red; `exit 0` -> `exit 1` in the handler -- red; drop
    `SHIPMATE_HEAD_REF` or `SHIPMATE_DEFAULT_BRANCH` -- red."""
    step = step_by("summary", name=_MARKS)
    assert (step["id"], step["env"], run_lines(step)) == (
        "marks",
        {
            "GH_TOKEN": "${{ steps.token.outputs.token }}",
            "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
            "SHIPMATE_CELLS": "${{ inputs.planned-cell-names }}",
            "SHIPMATE_HEAD_REF": "${{ inputs.head-ref }}",
            "SHIPMATE_DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
        },
        MARKS_RUN,
    )


@bash_only
def test_a_failed_marks_read_warns_and_the_step_passes(tmp_path):
    """cell-lock refuses as `::error::`; the step turns it into a warning and passes, so the job
    goes on to the comment and the gate. Mutation: `exit 0` -> `exit 1` in the handler -- the
    return code reddens; drop the `sed` -- the error stays an error, red."""
    stub = 'python3() { echo "::error::lock read failed" >&2; return 1; }\n'
    proc = run_step(
        tmp_path,
        stub + step_by("summary", name=_MARKS)["run"],
        {**os.environ, "GITHUB_ACTION_PATH": str(tmp_path)},
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (
        0,
        "::warning::could not read the cell locks; the plan comment marks no locked cell\n",
        "::warning::lock read failed\n",
    )


#: `auto_line`'s run facts for an autoplan started by a push.
_AUTOPLAN = {"event": "pull_request_target", "action": "synchronize", "is_draft": "false"}
_REMEDY = "push a commit, or comment `shipmate apply`."


def _auto(reason):
    return f"⚪ auto apply not started: {reason}; {_REMEDY}"


_AUTO_CELLS = [(_cell(environment="dev"), "  + one"), (_cell(changed=False, stack="b"), None)]


@pytest.mark.parametrize(
    ("action", "line"),
    [
        (
            "reopened",
            _auto(
                "this plan was started by reopening the pull request, not by a push or the "
                "ready-for-review click"
            ),
        ),
        ("", _auto("this plan's event could not be read")),
        (
            "edited",
            _auto(
                "this plan was started by changing the pull request's base branch, not by a push "
                "or the ready-for-review click"
            ),
        ),
        (
            "labeled",
            _auto(
                "this plan was started by the `labeled` event, not by a push or the "
                "ready-for-review click"
            ),
        ),
    ],
    ids=["reopened", "unreadable", "edited", "other"],
)
def test_an_autoplan_not_started_by_a_push_says_why_no_auto_apply_follows(action, line):
    """Mutations: swap the `reopened` and `""` reasons in auto-dispatch -- red; drop the
    `edited` entry (the fallback names `edited` as an event) -- red."""
    cells = [c for c, _ in _AUTO_CELLS]
    assert sc.auto_line(cells, ["dev"], {}, **_AUTOPLAN | {"action": action}) == line


def test_an_autoplan_started_by_the_ready_click_says_nothing_about_an_auto_apply():
    """It dispatches. Mutation: restore the `ready_for_review` entry of `_ACTION_REASONS` and
    drop the action from `AUTO_ACTIONS` -- the reason renders, red."""
    cells = [c for c, _ in _AUTO_CELLS]
    assert sc.auto_line(cells, ["dev"], {}, **_AUTOPLAN | {"action": "ready_for_review"}) == ""


def test_the_auto_line_sits_under_the_verdict():
    """Mutation: `action_reason` returns None for every action -- no line, red."""
    auto = sc.auto_line(
        [c for c, _ in _AUTO_CELLS], ["dev"], {}, **_AUTOPLAN | {"action": "reopened"}
    )
    assert sc.build_comment(_AUTO_CELLS, CHECKS, RUN_URL, SHA, auto=auto)[0] == (
        HEAD + f"🟡 1 of 2 cells change {AT}\n\n"
        "⚪ auto apply not started: this plan was started by reopening the pull request, not by "
        f"a push or the ready-for-review click; {_REMEDY}\n\n"
        "#### dev: 1 cell, 1 changed\n\n"
        f"<details><summary>{_bare_app(RUN_URL)}</summary>\n\n```diff\n+   one\n```\n"
        "</details>\n\n"
        "#### dev-eu: 1 cell, 0 changed\n\n"
        '🟢 b: no changes <a href="https://gh/run/1">plan</a>'
    )


@pytest.mark.parametrize(
    "facts",
    [
        pytest.param({"event": "workflow_dispatch", "action": ""}, id="on-demand"),
        pytest.param({"event": "pull_request", "action": "reopened"}, id="pull-request"),
        pytest.param(
            {"event": "workflow_dispatch", "action": "", "is_draft": "true"}, id="on-demand-draft"
        ),
    ],
)
def test_a_run_that_is_not_an_autoplan_says_nothing_about_an_auto_apply(facts):
    """An on-demand plan may run while an auto apply of the head is applying, and a
    `pull_request` consumer's push would get a remedy that never works. Mutation: drop the event
    condition from `auto_line` -- red."""
    cells = [c for c, _ in _AUTO_CELLS]
    assert sc.auto_line(cells, ["dev"], {}, **_AUTOPLAN | facts) == ""


def test_an_autoplan_of_a_draft_says_nothing_about_an_auto_apply():
    """An autoplan of a draft writes no comment, and marking it ready replans. Mutation: drop the
    draft condition from `auto_line` -- the ready reason renders, red."""
    cells = [c for c, _ in _AUTO_CELLS]
    facts = _AUTOPLAN | {"action": "reopened", "is_draft": "true"}
    assert sc.auto_line(cells, ["dev"], {}, **facts) == ""


def test_a_push_started_autoplan_says_nothing_about_an_auto_apply():
    """It dispatches. Mutation: `action_reason` returns a reason for a push action -- red."""
    assert sc.auto_line([c for c, _ in _AUTO_CELLS], ["dev"], {}, **_AUTOPLAN) == ""


@pytest.mark.parametrize(
    "cells",
    [
        pytest.param([_cell(environment="prod")], id="changed-only-elsewhere"),
        pytest.param(
            [_cell(environment="dev", changed=False), _cell(environment="prod")],
            id="unchanged-auto-cell",
        ),
    ],
)
def test_no_changed_cell_of_an_auto_environment_says_nothing(cells):
    """Mutations: render for any changed cell (`any(c["changed"] for c in cells)`) -- the first
    row renders; drop `if c["changed"]` from `changed_auto_envs` -- the second row renders."""
    facts = _AUTOPLAN | {"action": "reopened"}
    assert sc.auto_line(cells, ["dev"], {}, **facts) == ""


#: Two changed `dev` cells.
_TWO_DEV = [_cell(environment="dev"), _cell(environment="dev", stack="stacks/db")]


def test_an_auto_cell_another_pull_request_locks_says_nothing():
    """A locked cell applies on no trigger. Mutation: keep every cell in `free` (drop the
    `_lock_key` filter) -- red."""
    locks = {"stacks/app / dev": 3, "stacks/db / dev": None}
    facts = _AUTOPLAN | {"action": "reopened"}
    assert sc.auto_line(_TWO_DEV, ["dev"], locks, **facts) == ""


def test_one_unlocked_auto_cell_keeps_the_line():
    """Mutation: drop every cell from `free` when any is locked -- red."""
    facts = _AUTOPLAN | {"action": "reopened"}
    assert sc.auto_line(_TWO_DEV, ["dev"], {"stacks/app / dev": 3}, **facts) == _auto(
        "this plan was started by reopening the pull request, not by a push or the "
        "ready-for-review click"
    )


def test_the_auto_line_stays_in_a_body_over_the_size_budget():
    """The line is an outcome, not a hint: it is counted in the head, never dropped with the
    command section. Mutation: append it after the cells only when the body stays within
    SIZE_BUDGET, as the command section is -- red."""
    cells = [(_cell(environment="dev"), None)]
    cells += [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(135)]
    auto = sc.auto_line([c for c, _ in cells], ["dev"], {}, **_AUTOPLAN | {"action": "reopened"})
    body = sc.build_comment(cells, {}, RUN_URL, SHA, auto=auto)[0]
    assert len(body) > sc.SIZE_BUDGET
    assert body.split("\n\n")[2] == auto


@pytest.mark.parametrize("attempt", ["1", "2"])
def test_main_says_why_no_auto_apply_follows(tmp_path, monkeypatch, attempt):
    """A run not started by a push dispatches on no attempt, so a re-run keeps the line.
    Mutations: drop the `SHIPMATE_AUTO_ENVS_TABLE` read from `main`; pass `GITHUB_EVENT_NAME`
    as the action -- no line, red. Mutation: restore the attempt guard (render only when
    `GITHUB_RUN_ATTEMPT` is `1`) -- the attempt-2 row, red."""
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps({"action": "reopened"}), encoding="utf-8")
    (tmp_path / "run").mkdir()
    for name, value in {
        "GITHUB_EVENT_NAME": "pull_request_target",
        "GITHUB_EVENT_PATH": str(payload),
        "GITHUB_RUN_ATTEMPT": attempt,
        "SHIPMATE_IS_DRAFT": "false",
        "SHIPMATE_AUTO_ENVS_TABLE": '["dev-eu"]',
    }.items():
        monkeypatch.setenv(name, value)
    _run_main(tmp_path / "run", monkeypatch, [_cell()])
    assert (tmp_path / "run" / "comment.md").read_text(encoding="utf-8") == (
        _UNMARKED_LOCK_BODY.replace(
            f"{MAIN_AT}\n\n",
            f"{MAIN_AT}\n\n⚪ auto apply not started: this plan was started by reopening the pull "
            f"request, not by a push or the ready-for-review click; {_REMEDY}\n\n",
        )
    )


@pytest.mark.parametrize("raw", ["not json", '{"dev-eu": 1}', '["dev-eu", 1]'])
def test_main_warns_once_and_says_nothing_for_a_malformed_auto_set(
    tmp_path, monkeypatch, capsys, raw
):
    """Mutation: drop the warning -- red; accept any JSON list (`["dev-eu", 1]` renders the
    line) -- red."""
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps({"action": "reopened"}), encoding="utf-8")
    (tmp_path / "run").mkdir()
    for name, value in {
        "GITHUB_EVENT_NAME": "pull_request_target",
        "GITHUB_EVENT_PATH": str(payload),
        "GITHUB_RUN_ATTEMPT": "1",
        "SHIPMATE_IS_DRAFT": "false",
        "SHIPMATE_AUTO_ENVS_TABLE": raw,
    }.items():
        monkeypatch.setenv(name, value)
    _run_main(tmp_path / "run", monkeypatch, [_cell()])
    assert (tmp_path / "run" / "comment.md").read_text(encoding="utf-8") == _UNMARKED_LOCK_BODY
    assert capsys.readouterr().out == (
        "::warning::auto-envs is not a JSON list of environment names; the plan comment says "
        "nothing about an auto apply\n"
    )


def test_main_gives_no_auto_line_for_a_cell_another_pull_request_locks(tmp_path, monkeypatch):
    """`main` passes the `SHIPMATE_LOCKS` marks to `auto_line`. Mutation: call `auto_line` with
    `{}` for the locks in `main` -- the locked cell renders the line, red."""
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps({"action": "reopened"}), encoding="utf-8")
    (tmp_path / "run").mkdir()
    for name, value in {
        "GITHUB_EVENT_NAME": "pull_request_target",
        "GITHUB_EVENT_PATH": str(payload),
        "GITHUB_RUN_ATTEMPT": "1",
        "SHIPMATE_IS_DRAFT": "false",
        "SHIPMATE_AUTO_ENVS_TABLE": '["dev-eu"]',
        "SHIPMATE_LOCKS": '{"stacks/app / dev-eu": 12}',
    }.items():
        monkeypatch.setenv(name, value)
    _run_main(tmp_path / "run", monkeypatch, [_cell()])
    body = (tmp_path / "run" / "comment.md").read_text(encoding="utf-8")
    assert "🔒 locked by #12" in body
    assert "auto apply not started" not in body


@pytest.mark.parametrize(
    ("table", "locks", "line"),
    [
        pytest.param('["dev-eu"]', "", "auto_change=yes", id="yes"),
        pytest.param('["prod"]', "", "auto_change=no", id="no"),
        pytest.param("[]", "", "auto_change=no", id="no-auto-environment"),
        pytest.param("", "", "auto_change=", id="empty"),
        pytest.param('["dev-eu", 1]', "", "auto_change=", id="malformed"),
        pytest.param('["dev-eu"]', '{"stacks/app / dev-eu": 12}', "auto_change=yes", id="locked"),
    ],
)
def test_main_writes_whether_an_auto_apply_follows(tmp_path, monkeypatch, table, locks, line):
    """A ready-for-review run that defers to this plan skips its auto apply decision on `no`
    alone, so `no` needs a readable `auto-envs`, and a cell another pull request locks still
    counts: `deferred` filters no locks. Mutations: emit `no` when a changed cell is in an
    `auto` environment -- (yes) red; emit empty instead of `no` -- (no) red; emit `no` on a
    malformed value -- (malformed) red; pass the lock-filtered cells -- (locked) red."""
    monkeypatch.setenv("SHIPMATE_AUTO_ENVS_TABLE", table)
    monkeypatch.setenv("SHIPMATE_LOCKS", locks)
    assert _run_main(tmp_path, monkeypatch, [_cell()]).splitlines()[-1] == line


@pytest.mark.parametrize("table", ['["dev-eu"]', '["prod"]', ""], ids=["yes", "no", "empty"])
def test_the_comment_head_is_the_same_whether_an_auto_apply_follows(tmp_path, monkeypatch, table):
    """`gate-status published` reads the head's fourth line, and a writer can edit a comment, so
    nothing about an auto apply rides on it. Mutation: add `auto` text to the head when
    `auto_change` is `yes` -- (yes) red."""
    monkeypatch.setenv("SHIPMATE_AUTO_ENVS_TABLE", table)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request_target")
    monkeypatch.setenv("SHIPMATE_IS_DRAFT", "false")
    _run_main(tmp_path, monkeypatch, [_cell()])
    body = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert body.splitlines()[:4] == [
        "<!-- shipmate:summary -->",
        "### shipmate plan",
        "",
        f"🟡 1 of 1 cells change {MAIN_AT}",
    ]


def _job(run, name, conclusion, check_id):
    """A `github-actions` job check-run row of the Build step's listing, of Actions run `run`."""
    return {
        "name": name,
        "html_url": f"https://github.com/o/r/actions/runs/{run}/job/{check_id + 1000}",
        "id": check_id,
        "conclusion": conclusion,
    }


def _superseded(n, run):
    return (
        f"⚪ {n} check(s) from autoplan run [#{run}](https://gh/o/r/actions/runs/{run}) still "
        "read red on this head; this run's plan supersedes them, and they stay until a push plans "
        "a new head or a re-run of that run replaces them."
    )


def _lines(rows, ids):
    return sc.superseded_lines(sc.plan_jobs(rows), ids)


def test_every_red_conclusion_of_an_autoplan_run_counts_and_no_other():
    """Mutations: count only `failure` and `cancelled` -- `timed_out` is left out (2); drop
    `neutral` or `skipped` from the not-red conclusions -- that check counts (4)."""
    rows = [
        _job(42, f"shipmate / plan / dev-eu / s{i}", conclusion, i)
        for i, conclusion in enumerate(
            ["failure", "cancelled", "timed_out", "success", "neutral", "skipped"]
        )
    ]
    assert _lines(rows, {42}) == [_superseded(3, 42)]


def test_two_autoplan_runs_render_one_line_each_in_run_order():
    """Mutation: drop the sort -- the run listed first, 42, renders first."""
    rows = [
        _job(42, "shipmate / plan / dev-eu / stacks/app", "failure", 5),
        _job(7, "shipmate / plan / dev-eu / stacks/db", "cancelled", 2),
    ]
    assert _lines(rows, {7, 42}) == [_superseded(1, 7), _superseded(1, 42)]


def test_an_app_mirror_of_a_failed_cell_does_not_hide_its_failure():
    """The mirror shares the name, carries a newer id and no Actions job URL. Mutation: collapse
    the rows with `latest_by_name(prefix="")` before `plan_jobs` selects -- the mirror wins and no
    line."""
    mirror = {
        "name": "shipmate / plan / dev-eu / stacks/app",
        "html_url": "https://github.com/o/r/runs/50",
        "id": 50,
        "conclusion": "success",
    }
    rows = [_job(42, "shipmate / plan / dev-eu / stacks/app", "failure", 1), mirror]
    assert _lines(rows, {42}) == [_superseded(1, 42)]


def test_a_rerun_attempt_that_succeeded_a_failed_name_is_not_counted():
    """Mutation: drop the newest-per-name step -- attempt 1's failure counts."""
    rows = [
        _job(42, "shipmate / plan / dev-eu / stacks/app", "failure", 1),
        _job(42, "shipmate / plan / dev-eu / stacks/app", "success", 2),
    ]
    assert _lines(rows, {42}) == []


def test_a_running_autoplan_check_is_not_counted():
    """Mutation: drop `None` from the not-red conclusions -- the null conclusion counts."""
    assert _lines([_job(42, "shipmate / plan / dev-eu / stacks/app", None, 1)], {42}) == []


def test_a_consumer_job_named_like_a_plan_cell_outside_the_autoplan_runs_is_not_counted():
    """Mutation: drop the `autoplan_ids` membership -- run 50 renders a line."""
    rows = [
        _job(50, "shipmate / plan / lint", "failure", 1),
        _job(42, "shipmate / plan / dev-eu / x", "failure", 2),
    ]
    assert _lines(rows, {42}) == [_superseded(1, 42)]


def test_the_router_jobs_of_an_autoplan_run_are_not_counted():
    """Mutation: drop the `CALLER_PREFIX` check from `plan_jobs` -- the run's `facts` job counts."""
    assert _lines([_job(42, "facts", "failure", 1)], {42}) == []


def test_a_check_whose_url_is_no_actions_job_is_skipped():
    """Mutation: drop the `/job/<id>` tail from the pattern -- the run page row counts."""
    rows = [
        {
            "name": "shipmate / plan / dev-eu / stacks/app",
            "html_url": "https://github.com/o/r/actions/runs/42",
            "id": 1,
            "conclusion": "failure",
        }
    ]
    assert _lines(rows, {42}) == []


def test_the_superseded_lines_sit_between_the_verdict_and_the_doctor_line():
    """Mutation: put the entry after the doctor line -- red."""
    lines = [_superseded(1, 7), _superseded(2, 42)]
    assert sc.build_comment([], {}, RUN_URL, SHA, warnings=2, superseded=lines)[0] == (
        HEAD
        + f"⚪ nothing planned {AT}\n\n"
        + _superseded(1, 7)
        + "\n"
        + _superseded(2, 42)
        + "\n\n⚠️ shipmate doctor found 2 warning(s) beyond repository settings and the engine "
        "release check in this run: see [the run](https://gh/run/1)"
    )


def test_the_superseded_lines_yield_to_cell_lines_near_the_hard_cap(capsys):
    """Mutation: append the entry to `head` outside the yield loop -- the refusal raises."""
    cells = [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(130)]
    pad = sc.HARD_CAP - 10 - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    cells[0][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    capsys.readouterr()
    result = sc.build_comment(cells, {}, RUN_URL, SHA, superseded=[_superseded(1, 7)])
    assert result == (without, False, False)
    assert capsys.readouterr().out == (
        "::warning::the plan comment's cell lines leave no room under the 65,536-char comment "
        "cap for the superseded autoplan checks line; it was left out\n"
    )


def test_build_comment_returns_the_unmanaged_and_lost_flags_by_name():
    """Mutation: `return body, *named[2:]` over a list with the superseded entry first -- a
    four-tuple whose flags are shifted."""
    result = sc.build_comment(
        [], {}, RUN_URL, SHA, _named(1, "stacks/x"), superseded=[_superseded(1, 7)]
    )
    assert result[1:] == (True, False)


#: `ag.autoplan_runs`' listing call for `SHA` in `o/r`, hand-written.
_AUTOPLAN_ARGV = [
    "gh",
    "api",
    "--paginate",
    (
        "repos/o/r/actions/workflows/shipmate.yml/runs?"
        f"event=pull_request_target&head_sha={SHA}&per_page=100"
    ),
    "--jq",
    (
        ".workflow_runs[] | {id, event, head_sha, status, conclusion, run_attempt, created_at, "
        "actor: {login: .actor.login}, triggering_actor: {login: .triggering_actor.login}} | tojson"
    ),
]


def _listed(run_id):
    return json.dumps(
        {
            "id": run_id,
            "event": "pull_request_target",
            "head_sha": SHA,
            "status": "completed",
            "conclusion": "failure",
            "actor": {"login": "a"},
            "triggering_actor": {"login": "a"},
        }
    )


_FAILED_42 = json.dumps(_job(42, "shipmate / plan / dev-eu / stacks/app", "failure", 1)) + "\n"


def _stub_runner(monkeypatch, *results):
    """Stub `summary-comment`'s runner: the nth call returns `results[n]`, or raises it when it
    is an exception. Returns the argv list of every call."""
    calls = []

    def fake(args):
        calls.append(args)
        result = results[len(calls) - 1]
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(sc, "_run", fake)
    monkeypatch.setattr(_shipmate, "_sleep", lambda _: None)
    return calls


def test_main_names_the_superseded_autoplan_checks_of_a_commanded_plan(tmp_path, monkeypatch):
    """Mutations: list the autoplan runs of an empty head -- the argv differs; drop
    `superseded=` from `main`'s `build_comment` call -- no line."""
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "true")
    calls = _stub_runner(monkeypatch, _listed(42) + "\n")
    _run_main(tmp_path, monkeypatch, [], stdin=_FAILED_42)
    assert calls == [_AUTOPLAN_ARGV]
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        HEAD + f"⚪ nothing planned {MAIN_AT}\n\n" + _superseded(1, 42)
    )


def test_a_commanded_plan_names_every_listed_autoplan_s_red_checks_past_a_deferred_run(
    tmp_path, monkeypatch
):
    """Autoplan 41 (failed, its own red cell), push run 42 (published, red) and ready run 43
    (deferred) are listed; both red runs get a line and only the listing is read. Mutation: pass
    `{ag.newest_autoplan(...)["id"]}` (42) for every listed id (41's line is gone)."""
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "true")
    ended = {"event": "pull_request_target", "head_sha": SHA, "status": "completed"}
    login = {"login": "a"}
    rows = [
        ended | {"id": i, "conclusion": c, "run_attempt": 1, "actor": login}
        for i, c in ((41, "failure"), (42, "success"), (43, "success"))
    ]
    listing = "".join(json.dumps(r | {"triggering_actor": login}) + "\n" for r in rows)
    jobs = {42: plan_jobs(42), 43: deferred_jobs()}
    calls = []

    def fake(args):
        calls.append(args)
        return listing if args == _AUTOPLAN_ARGV else jobs[int(args[2].split("/")[5])]

    monkeypatch.setattr(sc, "_run", fake)
    stdin = (
        _FAILED_42
        + json.dumps(_job(41, "shipmate / plan / dev-eu / stacks/db", "failure", 2))
        + "\n"
    )
    _run_main(tmp_path, monkeypatch, [], stdin=stdin)
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        HEAD + f"⚪ nothing planned {MAIN_AT}\n\n" + _superseded(1, 41) + "\n" + _superseded(1, 42)
    )
    assert calls == [_AUTOPLAN_ARGV]


def test_an_edit_runs_route_rows_supersede_nothing(monkeypatch):
    """Edit run 48511812657's jobs (`fixtures/jobs-router-edit-48511812657.json`, provenance in
    `test_apply_gate._ROUTES`) carry Actions job URLs, but none is a plan check, and every one
    is `skipped`, so none reads red even counted as one; `_superseded` lists no runs.
    Mutations: drop the `CALLER_PREFIX` filter from `plan_jobs` -- red; drop `skipped` from
    `_NOT_RED` -- red."""
    path = pathlib.Path(__file__).parent / "fixtures" / "jobs-router-edit-48511812657.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["jobs"]
    assert sc.plan_jobs(rows) == []
    assert sc.superseded_lines([(48511812657, row) for row in rows], {48511812657}) == []
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "true")
    monkeypatch.setattr(sc, "_run", lambda args: pytest.fail(f"unexpected read: {args}"))
    assert sc._superseded(rows) == []


def test_a_transient_listing_failure_is_retried(tmp_path, monkeypatch):
    """Mutation: list without `retried` in `autoplan_runs` (`listing = run(args)`) -- the first
    failure warns, no line."""
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "true")
    transient = SystemExit("::error::command failed (1): gh api\nHTTP 502: Bad Gateway")
    calls = _stub_runner(monkeypatch, transient, _listed(42) + "\n")
    _run_main(tmp_path, monkeypatch, [], stdin=_FAILED_42)
    assert calls == [_AUTOPLAN_ARGV, _AUTOPLAN_ARGV]
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        HEAD + f"⚪ nothing planned {MAIN_AT}\n\n" + _superseded(1, 42)
    )


def test_a_persistent_listing_5xx_costs_three_reads_and_warns_once(tmp_path, monkeypatch, capsys):
    """The listing retries inside `autoplan_runs` only. Mutation: call it through
    `retried(lambda: ag.autoplan_runs(...))` again -- nine listing calls."""
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "true")
    transient = SystemExit("::error::command failed (1): gh api\nHTTP 502: Bad Gateway")
    calls = _stub_runner(monkeypatch, *[transient] * 9)
    sleeps = []
    monkeypatch.setattr(_shipmate, "_sleep", sleeps.append)
    _run_main(tmp_path, monkeypatch, [], stdin=_FAILED_42)
    warning = (
        f"::warning::could not list the autoplan runs of {SHA} (command failed (1): gh api "
        "| HTTP 502: Bad Gateway); the plan comment names no superseded checks\n"
    )
    notice = "::notice::command failed (1): gh api%0AHTTP 502: Bad Gateway\n"
    assert (calls, sleeps, capsys.readouterr()) == (
        [_AUTOPLAN_ARGV] * 3,
        [2, 5],
        (warning, notice * 2),
    )


def test_a_head_with_no_red_plan_check_lists_no_autoplan_runs(tmp_path, monkeypatch, capsys):
    """Mutation: drop the red pre-filter -- the runner is called."""
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "true")
    calls = _stub_runner(monkeypatch)
    green = json.dumps(_job(42, "shipmate / plan / dev-eu / stacks/app", "success", 1)) + "\n"
    _run_main(tmp_path, monkeypatch, [], stdin=green)
    assert calls == []
    assert capsys.readouterr().out == ""


def test_an_autoplan_lists_no_autoplan_runs_and_renders_no_superseded_line(tmp_path, monkeypatch):
    """Mutation: drop the on-demand condition -- the runner is called and the line renders."""
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "false")
    calls = _stub_runner(monkeypatch, _listed(42) + "\n")
    _run_main(tmp_path, monkeypatch, [], stdin=_FAILED_42)
    assert calls == []
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        HEAD + f"⚪ nothing planned {MAIN_AT}"
    )


@pytest.mark.parametrize(
    ("result", "cause"),
    [
        (
            SystemExit("::error::command failed (1): gh api\nHTTP 404: Not Found"),
            "command failed (1): gh api | HTTP 404: Not Found",
        ),
        (json.dumps({**json.loads(_listed(42)), "id": "42"}) + "\n", "run id is '42'"),
    ],
    ids=["failed-call", "malformed-row"],
)
def test_an_unreadable_autoplan_listing_warns_once_and_changes_nothing_else(
    tmp_path, monkeypatch, capsys, result, cause
):
    """The comment and every output equal those of a run without on-demand. Mutations: catch
    only `SystemExit` -- the malformed row's `ValueError` ends `main`; catch only `ValueError`
    -- the failed call ends `main`; drop `run=_run` -- `autoplan_runs` raises `TypeError`; drop
    the cause from the warning -- the whole line differs."""
    _stub_runner(monkeypatch, result)
    cells = [_cell()]
    (tmp_path / "plain").mkdir()
    (tmp_path / "on").mkdir()
    plain = _run_main(tmp_path / "plain", monkeypatch, cells, stdin=_FAILED_42)
    plain_body = (tmp_path / "plain" / "comment.md").read_text(encoding="utf-8")
    capsys.readouterr()
    monkeypatch.setenv("SHIPMATE_ON_DEMAND", "true")
    text = _run_main(tmp_path / "on", monkeypatch, cells, stdin=_FAILED_42)
    assert capsys.readouterr().out == (
        f"::warning::could not list the autoplan runs of {SHA} ({cause}); the plan comment "
        "names no superseded checks\n"
    )
    assert text == plain
    assert (tmp_path / "on" / "comment.md").read_text(encoding="utf-8") == plain_body


_BEHIND_REPORT: dict = {
    "base": "main",
    "tip": "c" * 40,
    "since": "d" * 40,
    "commits": {"abc1234": "edit workers (#41)", "def5678": "tune @team", "0a1b2c3": "pin net"},
    "cells": [
        {
            "stack": "stacks/workers",
            "environment": "dev-eu",
            "cause": "changed",
            "shas": ["abc1234", "def5678", "0a1b2c3"],
            "more": 4,
        },
        {"stack": "stacks/net", "environment": "prod", "cause": "changed", "shas": [], "more": 0},
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "cause": "conflict",
            "shas": [],
            "more": 0,
        },
    ],
}
_ROW_COMMITS = (
    "⏪ stacks/workers / dev-eu is behind main: `abc1234` edit workers (#41); `def5678` tune "
    "@<!-- -->team; `0a1b2c3` pin net and 4 more commit(s) changed it since this branch left "
    "main. A plan of this branch would leave out changes from main that affect it. Update the "
    "branch from main."
)
_ROW_MODULE = (
    "⏪ stacks/net / prod is behind main: merging main into this branch marks this stack as "
    "changed (base commits `ddddddd..ccccccc`). A plan of this branch would leave out changes from "
    "main that affect it. Update the branch from main."
)
_ROW_CONFLICT = (
    "⏪ stacks/app / dev-eu is behind main: the branch conflicts with main. Update the branch "
    "from main."
)
_BEHIND_FOOTER = "⏪ 3 cell(s) are not planned until the branch is updated from main."


@pytest.mark.parametrize(
    ("i", "row"),
    [(0, _ROW_COMMITS), (1, _ROW_MODULE), (2, _ROW_CONFLICT)],
    ids=["commits", "module", "conflict"],
)
def test_each_behind_cell_gets_its_row(i, row):
    """Mutations: render a subject raw -- the mention fires, `commits` red; restore the old
    `left it; a plan of this branch would revert that change.` claim -- `commits` red; drop
    the leave-out sentence -- `commits` and `module` red; restore its `the main changes`
    wording -- `commits` and `module` red; add it to the conflict form -- `conflict` red."""
    assert sc.behind_line(_BEHIND_REPORT["cells"][i], _BEHIND_REPORT) == row


def test_an_all_behind_plan_says_nothing_was_planned_and_why():
    """Rows follow the verdict, then the footer counting them. Mutations: keep `⚪ nothing
    planned` for an all-behind run -- red; drop the footer -- red."""
    assert sc.build_comment([], {}, RUN_URL, SHA, behind=_BEHIND_REPORT)[0] == (
        HEAD
        + f"⏪ nothing planned: 3 cell(s) behind main {AT}\n\n"
        + "\n\n".join([_ROW_COMMITS, _ROW_MODULE, _ROW_CONFLICT, _BEHIND_FOOTER])
    )


def test_a_behind_row_yields_to_cell_lines_near_the_hard_cap(capsys):
    """Mutation: leave the behind lines out of the HARD_CAP pre-check -- the refusal raises."""
    cells = [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(130)]
    pad = sc.HARD_CAP - 10 - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    cells[0][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    capsys.readouterr()
    one = {**_BEHIND_REPORT, "cells": _BEHIND_REPORT["cells"][2:]}
    assert sc.build_comment(cells, {}, RUN_URL, SHA, behind=one) == (without, False, False)
    assert capsys.readouterr().out.count("::warning::") == 2


def test_a_behind_cell_drops_the_apply_commands_that_would_refuse():
    """`dev-eu` (not targeted) holds a behind cell, so the bare `shipmate apply` goes; targeted
    `prod` holds one and loses its line; targeted `qa` is clean and keeps it.

    Mutations: keep the bare line -- red; keep `prod`'s line -- red."""
    cells = [(_cell(environment=e), None) for e in ("dev-eu", "prod", "qa")]
    behind = {**_BEHIND_REPORT, "cells": _BEHIND_REPORT["cells"][:2]}
    got = _section(cells, targeted=["prod", "qa"], order=["dev-eu", "prod", "qa"], behind=behind)
    assert got == (
        "<details><summary>shipmate commands</summary>\n\n"
        "Comment `shipmate apply qa` to apply qa.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_main_renders_no_row_for_an_unreadable_behind_value(tmp_path, monkeypatch, capsys):
    """The gate holds through `gate-state`; the comment warns and names no behind cell.
    Mutation: raise on an unreadable value -- red."""
    monkeypatch.setenv("SHIPMATE_BEHIND", "{")
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert "⏪" not in (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert "::warning::the behind cells could not be read; the plan comment names none" in (
        capsys.readouterr().out
    )


_CONFLICT_REPORT: dict = {
    **_BEHIND_REPORT,
    "commits": {},
    "cells": [
        {"stack": s, "environment": e, "cause": "conflict", "shas": [], "more": 0}
        for s, e in (("stacks/app", "dev-eu"), ("stacks/net", "prod"), ("stacks/workers", "qa"))
    ],
}
_CONFLICT_VERDICT = (
    "⏪ nothing planned: the branch conflicts with main (update the branch from main) "
)
_ONE_CONFLICT: dict = {**_CONFLICT_REPORT, "cells": _CONFLICT_REPORT["cells"][:1]}


@pytest.mark.parametrize("behind", [_ONE_CONFLICT, _CONFLICT_REPORT], ids=["one", "three"])
def test_a_conflict_is_stated_once_in_the_verdict(behind):
    """Mutations: keep the `<n> cell(s) behind` verdict for a conflict -- red; let
    `_behind_lines` render the conflict rows -- red; the old `. Update the branch from main.`
    wording -- red."""
    assert sc.build_comment([], {}, RUN_URL, SHA, behind=behind)[0] == (
        HEAD + _CONFLICT_VERDICT + AT
    )


def test_a_conflict_verdict_escapes_the_base():
    """Mutation: drop `_md_name` from the conflict verdict's base -- a live link and mention,
    red."""
    behind = {**_ONE_CONFLICT, "base": "[x](https://e)@team"}
    assert sc.verdict([], SHA, RUN_URL, behind) == (
        "⏪ nothing planned: the branch conflicts with &#91;x&#93;(https://e)@<!-- -->team (update "
        "the branch from &#91;x&#93;(https://e)@<!-- -->team) " + AT
    )


#: The grouped behind lines of `_BEHIND_REPORT`'s two changed cells, hand-written.
_GROUPED = (
    "⏪ 2 cell(s) are not planned: a plan of this branch would leave out changes from main that "
    "affect them. Update the branch from main.\n\n"
    "⏪ `abc1234` edit workers (#41) changed stacks/workers / dev-eu since this branch left "
    "main.\n\n"
    "⏪ `def5678` tune @<!-- -->team changed stacks/workers / dev-eu since this branch left "
    "main.\n\n"
    "⏪ `0a1b2c3` pin net changed stacks/workers / dev-eu since this branch left main.\n\n"
    "⏪ Further base commits changed stacks/workers / dev-eu (4).\n\n"
    "⏪ Merging main into this branch marks stacks/net / prod as changed (base commits "
    "`ddddddd..ccccccc`)."
)


def test_a_changed_only_report_groups_its_lines_by_base_commit():
    """A commit cell beside a no-commit cell: the count line, a line per commit, the further
    commits line, then the range line; no revert claim anywhere.

    Mutations: make `is_conflict` true for any report with cells -- red; render a
    `behind_line` per row (no grouping) -- red; put the no-commit cell on a commit line --
    red; append `; a plan of this branch would revert that change` to the grouped Merging line
    -- red; restore the count line's `the main changes` wording -- red."""
    behind = {**_BEHIND_REPORT, "cells": _BEHIND_REPORT["cells"][:2]}
    assert sc.build_comment([], {}, RUN_URL, SHA, behind=behind)[0] == (
        HEAD + f"⏪ nothing planned: 2 cell(s) behind main {AT}\n\n" + _GROUPED
    )


def _changed(stack, shas, more=0, environment="dev-eu"):
    """A `changed` behind row."""
    return {
        "stack": stack,
        "environment": environment,
        "cause": "changed",
        "shas": shas,
        "more": more,
    }


def _grouped(cells, commits=None, base="main"):
    """`_behind_lines` of a changed-only report of `cells`, as lines."""
    behind = {**_BEHIND_REPORT, "base": base, "commits": commits or {}, "cells": cells}
    return [line for line, _ in sc._behind_lines(behind, [])]


def _count_line(n):
    """The count line of `n` changed behind cells against `main`."""
    return (
        f"⏪ {n} cell(s) are not planned: a plan of this branch would leave out changes from main "
        "that affect them. Update the branch from main."
    )


def test_cells_behind_one_commit_name_it_once():
    """Mutation: render a `behind_line` per row (no grouping) -- red."""
    cells = [_changed("stacks/a", ["abc1234"]), _changed("stacks/b", ["abc1234"])]
    assert _grouped(cells, {"abc1234": "edit"}) == [
        _count_line(2),
        (
            "⏪ `abc1234` edit changed stacks/a / dev-eu and stacks/b / dev-eu since this branch "
            "left main."
        ),
    ]


def test_overlapping_commits_name_each_cell_they_changed():
    """Commit lines follow first appearance over rows, then each row's `shas`.

    Mutations: group by cell instead of commit -- red; reverse the commit lines -- red; drop
    the count line -- red."""
    cells = [_changed("stacks/a", ["c111111", "c222222"]), _changed("stacks/b", ["c222222"])]
    assert _grouped(cells, {"c111111": "one", "c222222": "two"}) == [
        _count_line(2),
        "⏪ `c111111` one changed stacks/a / dev-eu since this branch left main.",
        (
            "⏪ `c222222` two changed stacks/a / dev-eu and stacks/b / dev-eu since this branch "
            "left main."
        ),
    ]


def test_further_commits_name_each_cell_with_its_own_count():
    """Mutations: sum `more` across cells into one count -- red; name a cell with `more` 0
    -- red; drop the line -- red; count the cells with `more` in the count line -- red."""
    cells = [
        _changed("stacks/a", ["abc1234"], 4),
        _changed("stacks/b", ["abc1234"]),
        _changed("stacks/c", ["abc1234"], 2),
    ]
    assert _grouped(cells, {"abc1234": "edit"}) == [
        _count_line(3),
        (
            "⏪ `abc1234` edit changed stacks/a / dev-eu, stacks/b / dev-eu and stacks/c / dev-eu "
            "since this branch left main."
        ),
        "⏪ Further base commits changed stacks/a / dev-eu (4) and stacks/c / dev-eu (2).",
    ]


def test_grouped_lines_keep_report_order():
    """Unsorted stacks and shas keep report order; no-commit rows share one range line.

    Mutations: sort the commit lines by sha -- red; sort a line's cells -- red; one range line
    per no-commit cell -- red; count only the cells with a listed commit in the count line --
    red."""
    cells = [
        _changed("stacks/z", ["fff0000", "aaa0000"]),
        _changed("stacks/m", []),
        _changed("stacks/a", ["aaa0000"]),
        _changed("stacks/k", []),
    ]
    assert _grouped(cells, {"fff0000": "f", "aaa0000": "a"}) == [
        _count_line(4),
        "⏪ `fff0000` f changed stacks/z / dev-eu since this branch left main.",
        (
            "⏪ `aaa0000` a changed stacks/z / dev-eu and stacks/a / dev-eu since this branch left "
            "main."
        ),
        (
            "⏪ Merging main into this branch marks stacks/m / dev-eu and stacks/k / dev-eu as "
            "changed (base commits `ddddddd..ccccccc`)."
        ),
    ]


def test_grouped_lines_escape_author_text():
    """Base, stack, environment and subject are author text on every grouped line.

    Mutations, each red alone: drop `_md_name` from the base; from the stack; from the
    environment; from the subject."""
    cells = [
        _changed("s@a", ["abc1234"], 1, environment="e[1]"),
        _changed("s@b", [], environment="e<2>"),
    ]
    assert _grouped(cells, {"abc1234": "[x](https://e)@team"}, base="b@se") == [
        (
            "⏪ 2 cell(s) are not planned: a plan of this branch would leave out changes from "
            "b@<!-- -->se that affect them. Update the branch from b@<!-- -->se."
        ),
        (
            "⏪ `abc1234` &#91;x&#93;(https://e)@<!-- -->team changed s@<!-- -->a / e&#91;1&#93; "
            "since this branch left b@<!-- -->se."
        ),
        "⏪ Further base commits changed s@<!-- -->a / e&#91;1&#93; (1).",
        (
            "⏪ Merging b@<!-- -->se into this branch marks s@<!-- -->b / e&lt;2&gt; as changed "
            "(base commits `ddddddd..ccccccc`)."
        ),
    ]


def test_a_mixed_report_with_a_planned_cell_renders_a_row_per_cell():
    """A conflict row keeps every row on `behind_line` with today's footer.

    Mutation: group any report that is not `is_conflict` -- red."""
    planned = [(_cell(changed=False), None)]
    body = sc.build_comment(planned, {}, RUN_URL, SHA, behind=_BEHIND_REPORT)[0]
    assert body == (
        HEAD
        + f"🟢 no changes {AT}\n\n"
        + "\n\n".join([_ROW_COMMITS, _ROW_MODULE, _ROW_CONFLICT, _BEHIND_FOOTER])
        + '\n\n#### dev-eu: 1 cell, 0 changed\n\n🟢 stacks/app: no changes <a href="https://gh/run/1">'
        "plan</a>"
    )


#: The grouped lines of one cell behind `abc1234` with four further commits, hand-written.
_YIELD_COUNT = (
    "⏪ 1 cell(s) are not planned: a plan of this branch would leave out changes from main that "
    "affect them. Update the branch from main."
)
_YIELD_COMMIT = "⏪ `abc1234` edit changed stacks/a / dev-eu since this branch left main."
_YIELD_FURTHER = "⏪ Further base commits changed stacks/a / dev-eu (4)."
_YIELD_WARNING = (
    "::warning::the plan comment's cell lines leave no room under the 65,536-char comment "
    "cap for the behind cells line; it was left out\n"
)


def _near_cap(room):
    """130 unchanged cells whose comment, with no behind report, leaves exactly `room` characters
    under HARD_CAP, and that comment."""
    cells = [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(130)]
    pad = sc.HARD_CAP - room - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    cells[0][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(without) == sc.HARD_CAP - room
    return cells, without


@pytest.mark.parametrize(
    ("room", "kept"),
    [
        pytest.param(2 + len(_YIELD_COMMIT), [], id="count"),
        pytest.param(4 + len(_YIELD_COUNT) + len(_YIELD_FURTHER), [_YIELD_COUNT], id="commit"),
    ],
)
def test_a_grouped_line_that_yields_takes_the_later_ones_with_it(capsys, room, kept):
    """`count`: the count line does not fit, the shorter commit and further lines would; no
    behind line renders. `commit`: the count line fits, then the commit line does not and the
    shorter further line would; only the count line renders. One warning each.

    Mutations: drop the skip of the grouped lines after one that yields -- `count` renders the
    commit line, which takes the room, so the further line yields too, with two warnings;
    `commit` renders the further line after the count line, with one warning; both red. Render
    the count line after the commit lines -- `commit` keeps the commit line and drops the count
    line, red."""
    cells, without = _near_cap(room)
    capsys.readouterr()
    behind = {
        **_BEHIND_REPORT,
        "commits": {"abc1234": "edit"},
        "cells": [_changed("stacks/a", ["abc1234"], 4)],
    }
    verdict, rest = without.removeprefix(HEAD).split("\n\n", 1)
    assert sc.build_comment(cells, {}, RUN_URL, SHA, behind=behind) == (
        HEAD + "\n\n".join([verdict, *kept, rest]),
        False,
        False,
    )
    assert capsys.readouterr().out == _YIELD_WARNING


@pytest.mark.parametrize(
    ("behind", "want"),
    [
        (None, False),
        ({**_BEHIND_REPORT, "cells": []}, False),
        (_CONFLICT_REPORT, True),
        ({**_BEHIND_REPORT, "cells": _BEHIND_REPORT["cells"][:2]}, False),
        ({**_BEHIND_REPORT, "cells": _BEHIND_REPORT["cells"][1:]}, False),
    ],
    ids=["none", "empty", "all-conflict", "all-changed", "mixed"],
)
def test_is_conflict_needs_every_row_to_conflict(behind, want):
    """Mutation: test `any` row instead of `all` -- `mixed` red."""
    assert sc.is_conflict(behind) is want


def test_a_conflict_with_planned_cells_keeps_its_rows():
    """Mutation: suppress the rows on `is_conflict` alone -- red."""
    one = {**_CONFLICT_REPORT, "cells": _CONFLICT_REPORT["cells"][:1]}
    body = sc.build_comment([(_cell(changed=False), None)], {}, RUN_URL, SHA, behind=one)[0]
    assert body.split("\n\n")[2:4] == [
        _ROW_CONFLICT,
        "⏪ 1 cell(s) are not planned until the branch is updated from main.",
    ]


@pytest.mark.parametrize("behind", [_ONE_CONFLICT, _CONFLICT_REPORT], ids=["one", "three"])
def test_main_states_a_conflict_once(tmp_path, monkeypatch, behind):
    """Mutations: render the per-cell rows again -- red; append the command section -- red."""
    monkeypatch.setenv("SHIPMATE_BEHIND", json.dumps(behind))
    monkeypatch.setenv("SHIPMATE_COMMAND_HINTS", "true")
    _run_main(tmp_path, monkeypatch, [])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        HEAD + _CONFLICT_VERDICT + MAIN_AT
    )


def test_main_renders_the_grouped_behind_lines(tmp_path, monkeypatch):
    """Mutation: drop `behind=` from `main`'s `build_comment` call -- no line, red."""
    behind = {**_BEHIND_REPORT, "cells": _BEHIND_REPORT["cells"][:2]}
    monkeypatch.setenv("SHIPMATE_BEHIND", json.dumps(behind))
    _run_main(tmp_path, monkeypatch, [])
    assert (tmp_path / "comment.md").read_text(encoding="utf-8") == (
        HEAD + f"⏪ nothing planned: 2 cell(s) behind main {MAIN_AT}\n\n" + _GROUPED
    )


def test_main_renders_the_behind_rows(tmp_path, monkeypatch):
    """Mutation: drop `behind=` from `main`'s `build_comment` call -- no row, red."""
    monkeypatch.setenv("SHIPMATE_BEHIND", json.dumps(_BEHIND_REPORT))
    _run_main(tmp_path, monkeypatch, [_cell()])
    assert _ROW_CONFLICT in (tmp_path / "comment.md").read_text(encoding="utf-8").splitlines()


_HELD_CONFLICT = "⏪ the branch conflicts with release/1.x (update the branch from release/1.x)\n\n"
_HELD_ROW_A = f'🔴 stacks/a (dev): no plan summary read <a href="{RUN_URL}">plan</a>\n\n'


@pytest.mark.parametrize(
    ("behind", "line"),
    [
        (
            {
                **_BEHIND_REPORT,
                "base": "release/1.x",
                "commits": {},
                "cells": _BEHIND_REPORT["cells"][1:],
            },
            True,
        ),
        ({**_BEHIND_REPORT, "base": "release/1.x", "cells": _BEHIND_REPORT["cells"][:2]}, False),
        (None, False),
    ],
    ids=["mixed", "changed-only", "none"],
)
def test_held_comment_names_a_reported_conflict_after_the_reason(behind, line):
    """The reason fills its cap, so a line inside the fence would be cut.
    Mutations: append the line to `reason` before the fence -- `mixed` red; `is_conflict` in
    place of `any` -- `mixed` red; a hard-coded `main` -- `mixed` red; draw the line for any
    row -- `changed-only` red."""
    if behind is not None:
        assert sc.gs.behind_cells(json.dumps(behind)) is not None
    body = sc.held_comment("x" * 4000, [_A_DEV], {}, RUN_URL, SHA, behind=behind)
    assert body == (
        HEAD
        + f"🔴 the gate is held {AT}\n\n```\n{'x' * 4000}\n```\n\n"
        + (_HELD_CONFLICT if line else "")
        + _HELD_ROW_A
        + HINT
    )


def test_the_held_conflict_line_escapes_the_base():
    """Mutation: drop `_md_name` from the held conflict line's base -- a live link and mention,
    red."""
    behind = {**_ONE_CONFLICT, "base": "[x](https://e)@team"}
    body = sc.held_comment("r", [], {}, RUN_URL, SHA, behind=behind)
    assert body.split("\n\n")[3] == (
        "⏪ the branch conflicts with &#91;x&#93;(https://e)@<!-- -->team (update the branch from "
        "&#91;x&#93;(https://e)@<!-- -->team)"
    )


@pytest.mark.parametrize(("raw", "line"), [(json.dumps(_ONE_CONFLICT), True), ("{", False)])
def test_main_held_mode_names_a_reported_conflict(tmp_path, monkeypatch, raw, line):
    """Mutation: drop the `SHIPMATE_BEHIND` read in `_held_main` -- the first case red."""
    monkeypatch.setenv("SHIPMATE_BEHIND", raw)
    _held_main(tmp_path, monkeypatch, "held")
    conflict = "⏪ the branch conflicts with main (update the branch from main)\n\n"
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        _HELD_TOP + (conflict if line else "") + f"{_ROW_A_DEV}\n\n" + HINT
    )


#: The auto line for `dev-eu`, and the two sections that carry it, hand-written.
_AUTO_LINE = (
    "dev-eu applies on its own (`apply_mode: auto`); if no apply starts, comment `shipmate apply`."
)
_AUTO_HELP = (
    "<details><summary>shipmate commands</summary>\n\n"
    f"{_AUTO_LINE}\n\n"
    "Comment `shipmate help` for every command.\n\n"
    "</details>"
)
_AUTO_ONLY = f"<details><summary>shipmate commands</summary>\n\n{_AUTO_LINE}\n\n</details>"
_REOPEN_LINE = (
    "⚪ auto apply not started: this plan was started by reopening the pull request, not by a "
    f"push or the ready-for-review click; {_REMEDY}"
)
_DEV_HEADING = "#### dev-eu: 1 cell, 1 changed"


def _auto_main(tmp_path, monkeypatch, cells, facts):
    """`main`'s comment for `cells` with `dev-eu` `apply_mode: auto` under the run facts
    `facts` (`action`, `payload_draft` and environment overrides) of a push autoplan."""
    facts = dict(facts)
    payload = tmp_path / "event.json"
    pull = {"draft": facts.pop("payload_draft", False)}
    payload.write_text(
        json.dumps({"action": facts.pop("action", "synchronize"), "pull_request": pull}),
        encoding="utf-8",
    )
    (tmp_path / "run").mkdir()
    env = {
        "GITHUB_EVENT_NAME": "pull_request_target",
        "GITHUB_EVENT_PATH": str(payload),
        "GITHUB_RUN_ATTEMPT": "1",
        "SHIPMATE_IS_DRAFT": "false",
        "SHIPMATE_AUTO_ENVS_TABLE": '["dev-eu"]',
        "SHIPMATE_COMMAND_HINTS": "true",
    }
    for name, value in (env | facts).items():
        monkeypatch.setenv(name, value)
    _run_main(tmp_path / "run", monkeypatch, cells)
    return (tmp_path / "run" / "comment.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("action", ["synchronize", "ready_for_review"])
def test_an_autoplan_that_dispatches_says_the_auto_environment_applies_on_its_own(
    tmp_path, monkeypatch, action
):
    """The ready click and a push of a ready pull request. Mutations: remove the `autos`
    branch from `commands` -- the bare line renders, red; `main` never calls `auto_follows`
    -- red."""
    body = _auto_main(tmp_path, monkeypatch, [_cell()], {"action": action})
    assert body == _MAIN_BODY + "\n\n" + _AUTO_HELP


def test_a_push_run_that_landed_on_a_draft_says_what_the_ready_run_says(tmp_path, monkeypatch):
    """The push run's payload says draft, the pull request reads ready. Mutation: pass
    `event_draft()` to `skip_reason` as `payload_draft` in `auto_follows` -- the bare line
    renders, red."""
    body = _auto_main(tmp_path, monkeypatch, [_cell()], {"payload_draft": True})
    assert body == _MAIN_BODY + "\n\n" + _AUTO_HELP


_STG_PROD_ORDER = '["dev-eu", "stg", "prod"]'
_BEHIND_DEV = {**_BEHIND_REPORT, "cells": _BEHIND_REPORT["cells"][:1]}


@pytest.mark.parametrize(
    ("cells", "facts", "section", "under"),
    [
        pytest.param([_cell()], {}, _AUTO_HELP, _DEV_HEADING, id="ready-hints-on"),
        pytest.param(
            [_cell()],
            {"SHIPMATE_COMMAND_HINTS": ""},
            _AUTO_ONLY,
            _DEV_HEADING,
            id="ready-hints-off",
        ),
        pytest.param(
            [_cell()], {"payload_draft": True}, _AUTO_HELP, _DEV_HEADING, id="push-payload-draft"
        ),
        pytest.param(
            [_cell()],
            {"payload_draft": True, "SHIPMATE_COMMAND_HINTS": ""},
            _AUTO_ONLY,
            _DEV_HEADING,
            id="push-payload-draft-hints-off",
        ),
        pytest.param(
            [_cell(), _cell(environment="stg")],
            {"SHIPMATE_ENV_ORDER": _STG_PROD_ORDER},
            "<details><summary>shipmate commands</summary>\n\n"
            f"{_AUTO_LINE}\n\n"
            "Comment `shipmate apply` to apply the other environments.\n\n"
            "Comment `shipmate help` for every command.\n\n"
            "</details>",
            _DEV_HEADING,
            id="mix-bare",
        ),
        pytest.param(
            [_cell(environment="prod"), _cell()],
            {"SHIPMATE_ENV_ORDER": _STG_PROD_ORDER, "SHIPMATE_TARGETED_ENVS": '["prod"]'},
            "<details><summary>shipmate commands</summary>\n\n"
            f"{_AUTO_LINE}\n\n"
            "Comment `shipmate apply prod` to apply prod.\n\n"
            "Comment `shipmate help` for every command.\n\n"
            "</details>",
            _DEV_HEADING,
            id="mix-targeted",
        ),
        pytest.param([_cell()], {"action": "reopened"}, COMMANDS, _REOPEN_LINE, id="reopen-on"),
        pytest.param(
            [_cell()],
            {"action": "reopened", "SHIPMATE_COMMAND_HINTS": ""},
            None,
            _REOPEN_LINE,
            id="reopen-off",
        ),
        pytest.param([_cell()], {"GITHUB_RUN_ATTEMPT": "2"}, COMMANDS, _DEV_HEADING, id="re-run"),
        pytest.param(
            [_cell()],
            {"GITHUB_EVENT_NAME": "workflow_dispatch", "action": ""},
            COMMANDS,
            _DEV_HEADING,
            id="on-demand",
        ),
        pytest.param([_cell()], {"SHIPMATE_IS_DRAFT": "true"}, None, _DEV_HEADING, id="draft"),
        pytest.param(
            [_cell()],
            {"SHIPMATE_LOCKS": '{"stacks/app / dev-eu": 12}'},
            _with_evict(_EVICT_12),
            _DEV_HEADING,
            id="all-locked",
        ),
        pytest.param(
            [_cell()],
            {"SHIPMATE_BEHIND": json.dumps(_BEHIND_DEV)},
            _AUTO_HELP,
            "⏪ 1 cell(s) are not planned: a plan of this branch would leave out changes from main "
            "that affect them. Update the branch from main.",
            id="behind",
        ),
    ],
)
def test_the_auto_line_row_table(tmp_path, monkeypatch, cells, facts, section, under):
    """`dev-eu` `apply_mode: auto`, `prod` targeted, `stg` bare: the command section (None
    for no section) and the block under the verdict, per run.

    Mutations: compute `what` from the targeted lines only -- (mix-bare) red; drop the
    `skip_reason` gate from `auto_follows` -- (reopen-on, reopen-off, re-run, on-demand,
    draft) red; drop the lock filter from `auto_follows` -- (all-locked) red; `main` passing
    `"1"` for the attempt -- (re-run) red; gate the auto-only section on `hints` --
    (ready-hints-off, push-payload-draft-hints-off) red."""
    body = _auto_main(tmp_path, monkeypatch, cells, facts)
    start = body.find("<details><summary>shipmate commands</summary>")
    assert (body[start:] if start >= 0 else None) == section
    assert body.split("\n\n")[2] == under
    assert body.count("applies on its own") == (section or "").count("applies on its own")


def test_the_auto_section_shows_without_hints():
    """Mutation: gate the auto-only section on `hints` -- no section, red."""
    assert sc.build_comment(_ONE_CHANGED, CHECKS, RUN_URL, SHA, autos=["dev-eu"])[0] == (
        _ONE_CHANGED_BODY + "\n\n" + _AUTO_ONLY
    )


def test_the_auto_section_with_hints_carries_the_help_line():
    """Mutation: append the auto-only section with `hints` too -- no help line, red."""
    got = sc.build_comment(_ONE_CHANGED, CHECKS, RUN_URL, SHA, hints=True, autos=["dev-eu"])
    assert got == (_ONE_CHANGED_BODY + "\n\n" + _AUTO_HELP, False, False)


def test_an_auto_environment_and_a_bare_one_name_the_other_environments():
    """Mutation: compute `what` from the targeted lines only -- `to apply this plan`, red."""
    assert sc.commands({}, (), ["dev-eu", "stg"], autos=["dev-eu"]) == (
        "<details><summary>shipmate commands</summary>\n\n"
        f"{_AUTO_LINE}\n\n"
        "Comment `shipmate apply` to apply the other environments.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_an_auto_environment_named_shipmate_starts_its_line_with_the_name():
    """The line starts with `shipmate`; `comment-ops` skips a `[bot]` commenter and `applies`
    is no verb, so it stays inert. Mutation: skip an auto line that would start with `shipmate`
    -- red."""
    assert sc.commands({}, (), ["shipmate"], autos=["shipmate"]) == (
        "<details><summary>shipmate commands</summary>\n\n"
        "shipmate applies on its own (`apply_mode: auto`); if no apply starts, comment "
        "`shipmate apply`.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


def test_an_auto_environment_name_renders_through_md_name():
    """Mutation: render `{e}` instead of `{_md_name(e)}` in the auto line -- the `@` mentions,
    red."""
    assert sc.commands({}, (), ["dev@eu"], autos=["dev@eu"]) == (
        "<details><summary>shipmate commands</summary>\n\n"
        "dev@<!-- -->eu applies on its own (`apply_mode: auto`); if no apply starts, comment "
        "`shipmate apply`.\n\n"
        "Comment `shipmate help` for every command.\n\n"
        "</details>"
    )


#: Eight `auto` environments: their auto lines outweigh MIN_PLAN_CHARS, so pass 2's slack
#: cannot hide a missing reserve.
_AUTO_EIGHT = [f"auto{i}" for i in range(8)]


def test_a_plan_over_the_size_budget_keeps_every_auto_line():
    """Fold-outs shrink to make room for the auto lines. Mutation: drop the reserve from `used`
    -- the body passes SIZE_BUDGET, red."""
    giant = "  + r\n" * (sc.SIZE_BUDGET // 6 + 1)
    cells = [(_cell(environment=e), giant) for e in _AUTO_EIGHT]
    minimal = (
        "<details><summary>shipmate commands</summary>\n\n"
        + "".join(
            f"{e} applies on its own (`apply_mode: auto`); if no apply starts, comment "
            "`shipmate apply`.\n\n"
            for e in _AUTO_EIGHT
        )
        + "</details>"
    )
    assert len(minimal) + 2 >= sc.MIN_PLAN_CHARS
    body = sc.build_comment(cells, {}, RUN_URL, SHA, order=_AUTO_EIGHT, autos=_AUTO_EIGHT)[0]
    assert "_Truncated; see the cell's apply check" in body
    assert body.endswith("\n\n" + minimal)
    assert len(body) <= sc.SIZE_BUDGET


def test_the_auto_section_yields_to_cell_lines_near_the_hard_cap(capsys):
    """Cell lines 10 characters under HARD_CAP leave no room for the section: the body posts
    without it and warns. Mutation: append the auto-only section unconditionally -- the refusal
    raises, red."""
    cells = [(_cell(), None)]
    cells += [(_cell(stack=f"stacks/{'s' * 400}{i:03}", changed=False), None) for i in range(130)]
    pad = sc.HARD_CAP - 10 - len(sc.build_comment(cells, {}, RUN_URL, SHA)[0])
    cells[1][0]["stack"] += "p" * pad
    without = sc.build_comment(cells, {}, RUN_URL, SHA)[0]
    assert len(without) == sc.HARD_CAP - 10
    capsys.readouterr()
    assert sc.build_comment(cells, {}, RUN_URL, SHA, autos=["dev-eu"]) == (without, False, False)
    assert capsys.readouterr().out == (
        "::warning::the plan comment's cell lines leave no room under the 65,536-char comment "
        "cap for the auto apply lines; they were left out\n"
    )
