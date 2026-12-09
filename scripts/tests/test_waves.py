import itertools
import json
import subprocess

import pytest
from _loader import SCRIPTS as _dir
from _loader import github_outputs, load_script
from _shipmate import OUTPUT_CAP, run_annotated

w = load_script("waves")

FIXTURE = (_dir / "tests" / "fixtures" / "run-graph-stacks.dot").read_text()


def test_parse_dot_matches_fixture_dag():
    deps = w.parse_dot(FIXTURE)
    assert deps["stacks/platform"] == {"stacks/dns"}  # n4->n3
    assert deps["stacks/app"] == {"stacks/auth", "stacks/workers"}  # n2->n1, n5->n1
    assert deps["stacks/dns"] == set()
    assert deps["stacks/sandbox/box"] == set()  # isolated node, still present


ROOT_FIXTURE = (_dir / "tests" / "fixtures" / "run-graph-root-stack.dot").read_text()


def test_parse_dot_keys_the_root_stack_dot():
    """The fixture is `terramate experimental run-graph --label stack.dir` captured raw to a file
    (not a TTY) with Terramate 0.17.1, the `VERSIONS` pin, from a root stack `after =
    ["/child"]`. A stack `after` the root is a Terramate cycle, so the root takes the edge.
    Mutation: drop `or "."` from `parse_dot` (the root keys `""`)."""
    assert w.parse_dot(ROOT_FIXTURE) == {".": {"child"}, "child": set()}


def test_a_root_stack_cell_gets_a_wave():
    """`terramate list` and the tag metadata name the root stack `.`, so its cell must find that
    node; this pins a root cell under an empty env order. Mutation: drop `or "."` from
    `parse_dot` -> `stage_outputs` refuses "stack '.' is not a node in the run-graph"."""
    cell = {"stack": ".", "environment": "dev-eu", "workload": ""}
    out = _outputs({}, w.parse_dot(ROOT_FIXTURE), [cell])
    assert json.loads(out["levels"]) == [json.dumps({"L0-W1": [cell]})]  # After `child`.


def test_levels_are_topological():
    deps = w.parse_dot(FIXTURE)
    lv = w.levels(deps)
    # level 0 is the roots: dns and the isolated sandbox/box, both dependency-free.
    assert "stacks/dns" in lv[0] and "stacks/sandbox/box" in lv[0]
    assert lv[1] == ["stacks/platform"]
    assert set(lv[2]) == {"stacks/auth", "stacks/workers"}
    assert lv[3] == ["stacks/app"]
    assert set(lv[4]) == {"stacks/tenant-a", "stacks/tenant-b"}


def test_assign_waves_preserves_transitive_order_with_empty_middle():
    # Only dns (level 0) and app (level 3) in the work set, so waves 1 and 2 are empty.
    deps = w.parse_dot(FIXTURE)
    lv = w.levels(deps)
    cells = [
        {"stack": "stacks/dns", "environment": "dev-us", "workload": "net"},
        {"stack": "stacks/app", "environment": "dev-eu", "workload": "app"},
    ]
    waves = w.assign_waves(lv, cells)
    assert waves[0] == [{"stack": "stacks/dns", "environment": "dev-us", "workload": "net"}]
    assert waves[1] == [] and waves[2] == []
    assert waves[3] == [{"stack": "stacks/app", "environment": "dev-eu", "workload": "app"}]


def test_assign_waves_cross_env_edge_same_wave_index():
    # dns@dev-us must be an earlier wave than platform@dev-eu, across the cross-env edge.
    deps = w.parse_dot(FIXTURE)
    lv = w.levels(deps)
    cells = [
        {"stack": "stacks/platform", "environment": "dev-eu", "workload": ""},
        {"stack": "stacks/dns", "environment": "dev-us", "workload": ""},
    ]
    waves = w.assign_waves(lv, cells)
    assert waves[0][0]["stack"] == "stacks/dns"
    assert waves[1][0]["stack"] == "stacks/platform"


def test_assign_waves_raises_when_levels_empty_but_workset_nonempty():
    """An empty run-graph, having failed or returned nothing, with a non-empty work set fails
    loud on its first cell rather than silently dropping pending applies.

    Mutation: restore a separate `if not levels_:` refusal ahead of the node check -- its
    message differs from this one."""
    cells = [
        {"stack": "stacks/app", "environment": "dev-eu", "workload": ""},
        {"stack": "stacks/dns", "environment": "dev-eu", "workload": ""},
    ]
    with pytest.raises(SystemExit) as exc:
        w.assign_waves([], cells)
    assert str(exc.value) == (
        "::error::stack 'stacks/app' is not a node in the run-graph; cannot order it into a "
        "wave (regenerate run-graph or check the label)."
    )


def test_assign_waves_allows_empty_levels_with_empty_workset():
    assert w.assign_waves([], []) == []


def test_assign_waves_raises_when_stack_missing_from_graph():
    # A work-set stack that is not a node in the run-graph cannot be ordered, so fail loud
    # instead of raising KeyError or dropping it silently.
    deps = w.parse_dot(FIXTURE)
    lv = w.levels(deps)
    cells = [{"stack": "stacks/does-not-exist", "environment": "dev-eu", "workload": ""}]
    with pytest.raises(SystemExit) as exc_info:
        w.assign_waves(lv, cells)
    assert "stacks/does-not-exist" in str(exc_info.value)


#: The plan digest every test cell carries.
SHA = "d" * 64


def _outputs(order, deps, cells):
    """`stage_outputs` with every stack tagged with its cells' envs, `level` from `order`. Binds
    each cell without an `env_binding` to `<env>-apply`, and gives each cell without a plan run
    plan run `42` and digest `SHA`, in place."""
    for c in cells:
        c.setdefault("env_binding", f"{c['environment']}-apply")
        c.setdefault("plan_run_id", "42")
        c.setdefault("plan_sha256", SHA)
    tags = {}
    for c in cells:
        tags.setdefault(c["stack"], []).append(f"env/{c['environment']}")
    return w.stage_outputs(order, deps, cells, tags, w.cell_levels(order, tags))


def _keys(out):
    """Each lane's stage keys."""
    return [lane["keys"] for lane in json.loads(out["lanes"])]


def test_stage_outputs_keeps_transitive_order_through_an_unchanged_stack():
    """Only `a` and `c` of a -> b -> c are pending: `c` still applies a stage after `a`.

    Mutation: compute the waves in `stage_outputs` over the pending cells' graph only
    (`{s: deps[s] & pending_stacks}`) -- `c` lands in `L0-W0` beside `a`."""
    a = {"stack": "stacks/a", "environment": "dev-eu"}
    c = {"stack": "stacks/c", "environment": "dev-eu"}
    deps = {"stacks/a": set(), "stacks/b": {"stacks/a"}, "stacks/c": {"stacks/b"}}
    assert _keys(_outputs({}, deps, [a, c])) == [["L0-W0", "L0-W2"]]


def _linear_chain_dot(n):
    """A dot fixture of n nodes in a straight chain s1->...->sn: n topological levels, one node
    per level."""
    lines = ["digraph  {"]
    lines += [f'\tn{i}[label="/stacks/s{i}"];' for i in range(1, n + 1)]
    lines += [f"\tn{i}->n{i + 1};" for i in range(1, n)]
    return "\n".join(lines + ["}"])


def _chain_cells(n, env="dev-eu"):
    return [{"stack": f"stacks/s{i}", "environment": env} for i in range(1, n + 1)]


def test_stage_outputs_runs_an_eleven_wave_chain_in_eleven_stages():
    """Eleven stack-waves, refused by the old eight-wave cap, run as stages `L0-W0`..`L0-W10`.

    Mutation: `MATRIX_LIMIT = 8` in `waves` -- the chain refuses, red."""
    out = _outputs({}, w.parse_dot(_linear_chain_dot(11)), _chain_cells(11))
    assert _keys(out) == [[f"L0-W{i}" for i in range(11)]]


def test_stage_outputs_orders_waves_numerically():
    """`L0-W2` runs before `L0-W10`.

    Mutation: `return sorted(run, key=lambda r: r[0])` in `_run_order` -- `L0-W10` sorts first,
    red."""
    deps = w.parse_dot(_linear_chain_dot(11))
    cells = [
        {"stack": "stacks/s3", "environment": "dev"},
        {"stack": "stacks/s11", "environment": "dev"},
    ]
    assert _keys(_outputs({}, deps, cells)) == [["L0-W2", "L0-W10"]]


def test_stage_outputs_orders_env_levels_numerically():
    """`L2` runs before `L10`.

    Mutation: `return sorted(run, key=lambda r: r[0])` in `_run_order` -- `L10-W0` sorts first,
    red."""
    cells = [
        {"stack": "stacks/app", "environment": "prod"},
        {"stack": "stacks/app", "environment": "e2"},
    ]
    out = _outputs(_chain(10), {"stacks/app": set()}, cells)  # prod at 10, e2 at 2.
    assert _keys(out) == [["L2-W0", "L10-W0"]]


def test_stage_outputs_keeps_a_key_when_the_pending_set_shrinks():
    """A wave emptied by a shrinking pending set keeps the later stage's key.

    Mutation: renumber the populated waves (`enumerate([w for w in waves if w])`) -- `s3`
    reads `L0-W1`, red."""
    deps = w.parse_dot(_linear_chain_dot(3))
    cells = [
        {"stack": "stacks/s1", "environment": "dev"},
        {"stack": "stacks/s3", "environment": "dev"},
    ]
    assert _keys(_outputs({}, deps, cells)) == [["L0-W0", "L0-W2"]]


def test_stage_outputs_levels_a_cell_after_a_predecessor_env_with_no_pending_cell():
    """`prod` needs `dev`, which has no pending cell: `prod` stays at env-level 1.

    Mutation: compute the env levels over the pending envs only (drop every predecessor
    outside them) -- `prod` reads `L0-W0`, red."""
    cell = {"stack": "stacks/app", "environment": "prod"}
    out = _outputs({"prod": ["dev"]}, {"stacks/app": set()}, [cell])
    assert _keys(out) == [["L1-W0"]]


def test_stage_outputs_emits_every_output_whole():
    """Two env-levels, so one lane, the first level with two stages. `levels[k]` is a JSON string
    of that level's stage map; `first` is true once per level; `bindings` holds the first
    env-level's alone.

    Mutations: emit each `levels` element as an object (no inner `json.dumps`) -- red;
    `first` true only for `n == 0` -- red; `level` as the env-level `i` -- red; drop
    `plan_sha256` from `PROJECTED` -- red."""
    dns_eu = {"stack": "stacks/dns", "environment": "dev-eu", "workload": "x"}
    app_eu = {"stack": "stacks/app", "environment": "dev-eu", "workload": "x"}
    dns_us = {"stack": "stacks/dns", "environment": "dev-us", "workload": "x"}
    deps = {"stacks/dns": set(), "stacks/app": {"stacks/dns"}}
    out = _outputs({"dev-us": ["mid"], "mid": ["dev-eu"]}, deps, [dns_eu, app_eu, dns_us])
    assert out == {
        "lanes": json.dumps(
            [
                {
                    "lane": 0,
                    "of": 1,
                    "stages": [
                        {"key": "L0-W0", "n": 0, "level": 0, "first": True},
                        {"key": "L0-W1", "n": 1, "level": 0, "first": False},
                        {"key": "L2-W0", "n": 2, "level": 1, "first": True},
                    ],
                    "keys": ["L0-W0", "L0-W1", "L2-W0"],
                    "counts": [1, 1, 1],
                }
            ]
        ),
        "levels": json.dumps(
            [
                json.dumps({"L0-W0": [dns_eu], "L0-W1": [app_eu]}),
                json.dumps({"L2-W0": [dns_us]}),
            ]
        ),
        "projections": json.dumps(
            [
                json.dumps(
                    {
                        "L0-W0": [_projected("stacks/dns", "dev-eu")],
                        "L0-W1": [_projected("stacks/app", "dev-eu")],
                    }
                ),
                json.dumps({"L2-W0": [_projected("stacks/dns", "dev-us")]}),
            ]
        ),
        "bindings": '["dev-eu-apply"]',
        "cells": json.dumps(
            [
                {"stack": "stacks/dns", "environment": "dev-eu"},
                {"stack": "stacks/app", "environment": "dev-eu"},
                {"stack": "stacks/dns", "environment": "dev-us"},
            ]
        ),
        "empty": False,
        "lock_in_entry": "true",
        "one_cell": "false",
    }


def test_stage_outputs_of_no_cell_is_empty():
    """Mutation: `"empty": False` -- red."""
    assert w.stage_outputs({}, {"stacks/a": set()}, [], {}, {}) == {
        "lanes": "[]",
        "levels": "[]",
        "projections": "[]",
        "bindings": "[]",
        "cells": "[]",
        "empty": True,
        "lock_in_entry": "false",
        "one_cell": "false",
    }


def test_stage_outputs_locks_in_entry_for_exactly_one_lane():
    """`lock_in_entry` reads "true" for one lane with stages, "false" for two lanes or none.

    Mutations: `count == 1` to `count >= 1` -- the two-lane case reads "true": red;
    `count <= 1` -- the empty case reads "true": red."""
    deps = {"stacks/a": set(), "stacks/b": {"stacks/a"}, "stacks/e": set()}
    one = _outputs({}, deps, [{"stack": "stacks/a", "environment": "dev"}])
    two = _outputs(
        {},
        deps,
        [{"stack": s, "environment": "dev"} for s in ("stacks/a", "stacks/b", "stacks/e")],
    )
    none = _outputs({}, deps, [])
    assert (len(_keys(one)), len(_keys(two)), len(_keys(none))) == (1, 2, 0)
    assert (one["lock_in_entry"], two["lock_in_entry"], none["lock_in_entry"]) == (
        "true",
        "false",
        "false",
    )


def test_stage_outputs_marks_a_run_of_exactly_one_cell():
    """`one_cell` reads "true" for one cell, "false" for two cells in one stage or none.

    Mutations: `len(run) == 1` to `len(run) >= 1` -- the two-cell case reads "true": red;
    `len(run) <= 1` -- the empty case reads "true": red."""
    deps = {"stacks/a": set(), "stacks/b": set()}
    one = _outputs({}, deps, [{"stack": "stacks/a", "environment": "dev"}])
    two = _outputs({}, deps, [{"stack": s, "environment": "dev"} for s in ("stacks/a", "stacks/b")])
    none = _outputs({}, deps, [])
    assert (_keys(one), _keys(two), _keys(none)) == ([["L0-W0"]], [["L0-W0"]], [])
    assert (one["one_cell"], two["one_cell"], none["one_cell"]) == ("true", "false", "false")


def test_stage_outputs_empty_order_is_a_single_level():
    """A targeted apply passes an empty order, which puts every env at level 0.

    Mutation: give every env level 1 when `order` is empty -- the key reads `L1-W0`."""
    pending = [
        {"stack": "stacks/dns", "environment": "dev-eu"},
        {"stack": "stacks/dns", "environment": "dev-us"},
    ]
    out = _outputs({}, {"stacks/dns": set()}, pending)
    assert json.loads(out["levels"]) == [json.dumps({"L0-W0": pending})]


def test_stage_outputs_allows_256_stages_and_refuses_257():
    """Mutations: `> 257` in the stage-count refusal -- 257 passes, red; `>= 256` -- 256
    refuses, red."""
    ok = _outputs({}, w.parse_dot(_linear_chain_dot(256)), _chain_cells(256))
    assert [len(keys) for keys in _keys(ok)] == [256]
    with pytest.raises(SystemExit) as exc:
        _outputs({}, w.parse_dot(_linear_chain_dot(257)), _chain_cells(257))
    assert str(exc.value) == (
        "::error::the apply spans 257 stages (> 256), one per populated env-level and "
        "stack-wave pair; split the change."
    )


def test_stage_outputs_allows_a_256_cell_stage_and_refuses_257():
    """Mutations: `> 257` in the per-stage refusal -- 257 passes, red; `>= 256` -- 256 refuses,
    red."""

    def cells(n):
        return [{"stack": "stacks/app", "environment": f"e{i}"} for i in range(n)]

    ok = _outputs({}, {"stacks/app": set()}, cells(256))
    assert [lane["counts"] for lane in json.loads(ok["lanes"])] == [[256]]
    with pytest.raises(SystemExit) as exc:
        _outputs({}, {"stacks/app": set()}, cells(257))
    assert str(exc.value) == "::error::stage L0-W0 holds 257 cells (> 256); split the change."


def _padded_level(size):
    """One-cell `stage_outputs` input whose level projection is exactly `size` bytes, padded in
    `env_binding`, and whose full level carries 200,000 more bytes of `tf_vars`."""
    cell = {
        "stack": "stacks/app",
        "environment": "dev",
        "env_binding": "",
        "plan_run_id": "42",
        "plan_sha256": SHA,
    }
    base = len(json.dumps({"L0-W0": [cell]}))
    return [{**cell, "env_binding": "x" * (size - base), "tf_vars": {"TF_VAR_pad": "y" * 200_000}}]


def test_stage_outputs_allows_a_128000_byte_projection_and_refuses_128001():
    """The full level of the passing case is over 128,000 bytes. Mutations: drop the size check
    -- 128001 passes, red; `>=` in `oversized` -- 128000 refuses, red; measure the full level
    text instead of the projection -- 128000 refuses, red."""
    ok = _outputs({}, {"stacks/app": set()}, _padded_level(128_000))
    assert len(json.loads(ok["projections"])[0]) == 128_000
    assert len(json.loads(ok["levels"])[0]) > 128_000
    with pytest.raises(SystemExit) as exc:
        _outputs({}, {"stacks/app": set()}, _padded_level(128_001))
    assert str(exc.value) == (
        "::error::lane 0 env-level L0 holds 1 cells whose env projection is 128001 bytes "
        "(> 128000), past what one environment variable carries; split the change across pull "
        "requests so each env-level holds fewer cells."
    )


def test_refuse_oversized_level_counts_utf8_bytes_not_characters():
    """64,001 characters, 128,002 UTF-8 bytes. `stage_outputs` escapes non-ASCII today, so this
    pins the measure directly. Mutations: `len(text)` in `oversized` -- passes, red; drop
    `lane {lane} ` from the message -- red."""
    with pytest.raises(SystemExit) as exc:
        w.refuse_oversized_level("\xe9" * 64_001, 3, 2, 7)
    assert str(exc.value) == (
        "::error::lane 3 env-level L2 holds 7 cells whose env projection is 128002 bytes "
        "(> 128000), past what one environment variable carries; split the change across pull "
        "requests so each env-level holds fewer cells."
    )


def test_refuse_oversized_cells_passes_the_limit_and_refuses_one_byte_past():
    """Mutations: drop the check -- 120001 passes, red; `>=` -- 120000 refuses, red."""
    w.refuse_oversized_cells("x" * 120_000, 2)
    with pytest.raises(SystemExit) as exc:
        w.refuse_oversized_cells("x" * 120_001, 2)
    assert str(exc.value) == (
        "::error::the run's 2 cells make a lock handoff of 120001 bytes (> 120000), past what one "
        "environment variable carries; split the change across pull requests."
    )


def test_oversized_returns_the_utf8_size_past_the_limit_alone():
    """Mutations: `>=` -- the at-limit case returns 4, red; `len(text)` -- the two-byte case
    returns None, red."""
    assert (w.oversized("abcd", 4), w.oversized("abcde", 4), w.oversized("\xe9" * 3, 4)) == (
        None,
        5,
        6,
    )


def test_stage_outputs_passes_a_256_cell_level_whose_full_map_is_over_the_limit():
    """256 cells of 60-byte paths, a role ARN and 500 bytes of `tf_vars`: the projection fits one
    environment variable and the full map does not, and the level's outputs fit `OUTPUT_CAP`.
    Mutation: measure the full level text in `_emit` -- refuses, red."""
    cells = [
        {
            "stack": f"stacks/{n:03}/" + "p" * 49,
            "environment": "dev-eu",
            "workload": "app",
            "role_arn": "arn:aws:iam::123456789012:role/shipmate-dev-eu-apply",
            "cred_region": "eu-west-1",
            "tf_vars": {"TF_VAR_pad": "v" * 500},
            "config_path": "apply",
        }
        for n in range(256)
    ]
    assert {len(c["stack"]) for c in cells} == {60}
    out = _outputs({}, {c["stack"]: set() for c in cells}, cells)
    assert len(json.loads(out["projections"])[0]) < 128_000 < len(json.loads(out["levels"])[0])
    assert sum(len(out[k]) for k in ("levels", "projections", "cells")) < OUTPUT_CAP


def test_stack_levels_refuses_a_cycle_naming_it():
    """Mutation: return `levels(deps)` from `stack_levels` without the `CycleError` handler -- the
    raw `CycleError` is not a `SystemExit`."""
    with pytest.raises(SystemExit) as exc:
        w.stack_levels({"stacks/a": {"stacks/b"}, "stacks/b": {"stacks/a"}})
    assert str(exc.value) == (
        "::error::stack ordering cycle through stacks/a, stacks/b: a stack ordered after itself, "
        "directly or through other stacks, has no first wave. Remove one `after` or `before` "
        "entry on that loop in the stack configuration."
    )


_CYCLE = (
    "::error::stack ordering cycle through {}: a stack ordered after itself, directly or through "
    "other stacks, has no first wave. Remove one `after` or `before` entry on that loop in the "
    "stack configuration."
)

_CYCLE_SHAPES = [
    ("self", {"a": {"a"}}, "a"),
    ("two", {"a": {"b"}, "b": {"a"}}, "a, b"),
    ("three", {"a": {"c"}, "b": {"a"}, "c": {"b"}}, "a, b, c"),
    ("offcycle", {"a": {"b"}, "b": {"a"}, "c": set()}, "a, b"),
]


def _cycle_fixture(shape):
    return (_dir / "tests" / "fixtures" / f"run-graph-cycle-{shape}.dot").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(("shape", "deps", "_stacks"), _CYCLE_SHAPES)
def test_parse_dot_keeps_cycle_edges(shape, deps, _stacks):
    """Each fixture is `terramate experimental run-graph --label stack.dir` captured raw to a
    file (not a TTY, exit 0, empty stderr) with Terramate 0.17.1, the `VERSIONS` pin, from
    scratch stacks holding only `stack { after = [...] }`: self `a` after `/a`; two `a`/`b`
    after each other; three `a` after `/c`, `b` after `/a`, `c` after `/b`; offcycle the two
    loop plus `c` after nothing. Terramate marks each cycle edge `[color="red"]`.

    Mutations: skip a `parse_dot` line containing `color="red"` (every shape loses its loop);
    skip an edge whose two ends are the same node (self loses `a`'s edge)."""
    assert w.parse_dot(_cycle_fixture(shape)) == deps


@pytest.mark.parametrize(("shape", "_deps", "stacks"), _CYCLE_SHAPES)
def test_stack_levels_refuses_each_cycle_shape(shape, _deps, stacks):
    """Fixtures and provenance as `test_parse_dot_keeps_cycle_edges`. The self-cycle names its
    one stack; the stack off the loop (offcycle `c`) is not named.

    Mutations: skip a `parse_dot` line containing `color="red"` (no shape refuses); skip a
    self-edge in `parse_dot` (self does not refuse); restore the previous message, which
    printed the raw `CycleError` (every shape red); join `e.args[1]` unsorted with duplicates
    (every shape red, self as `a, a`)."""
    with pytest.raises(SystemExit) as exc:
        w.stack_levels(w.parse_dot(_cycle_fixture(shape)))
    assert str(exc.value) == _CYCLE.format(stacks)


def _boom(*args, **kwargs):
    raise AssertionError(f"waves ran a subprocess: {args}")


def test_the_level_computation_reads_nothing(monkeypatch):
    """The ordering map arrives as an argument from the mapping the operation already loaded.
    `subprocess.run` raises, which every reader in the engine reaches through env-config's
    `_run` wrapper; the repository is set so a reader gets as far as its first subprocess
    instead of a `KeyError`.

    Mutation: add `_load("env-config").read_table()` to `env_levels` -- `_boom` fires.
    """
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(subprocess, "run", _boom)
    assert w.env_levels({"prod": ["dev-eu"]}, ["dev-eu", "prod"]) == {"dev-eu": 0, "prod": 1}


def test_linear_order():
    lv = w.env_levels({"dev-us": ["dev-eu"]}, ["dev-eu", "dev-us"])
    assert lv == {"dev-eu": 0, "dev-us": 1}


def test_unlisted_is_level_zero():
    lv = w.env_levels({"dev-us": ["dev-eu"]}, ["dev-eu", "dev-us", "sbx"])
    assert lv["sbx"] == 0


def test_diamond_partial_order():
    order = {"prod": ["dev-eu", "dev-us"]}
    lv = w.env_levels(order, ["dev-eu", "dev-us", "prod"])
    assert lv["dev-eu"] == 0 and lv["dev-us"] == 0 and lv["prod"] == 1


def test_predecessor_absent_from_envs_still_orders():
    # dev-eu has no changed cells this run, but still constrains dev-us.
    lv = w.env_levels({"dev-us": ["dev-eu"]}, ["dev-us"])
    assert lv == {"dev-us": 1}


def test_empty_order_all_level_zero():
    lv = w.env_levels({}, ["dev-eu", "dev-us"])
    assert lv == {"dev-eu": 0, "dev-us": 0}


def _chain(depth):
    """An order placing `prod` at env-level `depth` through predecessors e0..e{depth-1}."""
    envs = [f"e{i}" for i in range(depth)] + ["prod"]
    return {envs[i]: [envs[i - 1]] for i in range(1, len(envs))}


def test_stage_outputs_refuses_a_cyclic_stack_graph():
    """deploy-detect and both apply-detect forms sort the stack graph only here.

    Mutation: `levels` for `stack_levels` in `stage_outputs` -- a raw `CycleError`
    escapes instead of the `SystemExit`."""
    with pytest.raises(SystemExit) as exc:
        _outputs(
            {},
            {"stacks/a": {"stacks/b"}, "stacks/b": {"stacks/a"}},
            [{"stack": "stacks/a", "environment": "prod"}],
        )
    assert str(exc.value) == (
        "::error::stack ordering cycle through stacks/a, stacks/b: a stack ordered after itself, "
        "directly or through other stacks, has no first wave. Remove one `after` or `before` "
        "entry on that loop in the stack configuration."
    )


def test_stage_outputs_levels_the_cells_by_the_env_order():
    """Mutation: compute the env levels in `stage_outputs` from `{}` instead of `order` --
    dev-us lands in `L0-W0` beside dev-eu, red."""
    eu = {"stack": "stacks/app", "environment": "dev-eu"}
    us = {"stack": "stacks/app", "environment": "dev-us"}
    out = _outputs({"dev-us": ["dev-eu"]}, {"stacks/app": set()}, [eu, us])
    assert json.loads(out["levels"]) == [json.dumps({"L0-W0": [eu]}), json.dumps({"L1-W0": [us]})]


def test_blocked_envs_direct_predecessor():
    order = {"stage": ["dev"], "prod": ["stage"]}
    assert w.blocked_envs(order, {"stage"}, {"dev", "prod"}) == {"prod"}


def test_blocked_envs_transitive():
    # prod -> stage -> dev, so dev being unavailable blocks prod through stage.
    order = {"stage": ["dev"], "prod": ["stage"]}
    assert w.blocked_envs(order, {"dev"}, {"stage", "prod"}) == {"stage", "prod"}


def test_blocked_envs_unrelated_env_not_blocked():
    # sbx does not list stage anywhere in its predecessor chain.
    order = {"prod": ["stage"], "sbx": ["dev"]}
    assert w.blocked_envs(order, {"stage"}, {"dev", "sbx", "prod"}) == {"prod"}


def test_blocked_envs_nothing_unavailable():
    assert w.blocked_envs({"prod": ["stage"]}, set(), {"stage", "prod"}) == set()


def _tags(**envs):
    """`{stack: ["env/<e>", ...]}` from `stack="e1 e2"` keywords."""
    return {s: [f"env/{e}" for e in es.split()] for s, es in envs.items()}


def _cell(stack, env):
    return {"stack": stack, "environment": env}


def _wait(stack, env, after_stack, after_env):
    return {
        "stack": stack,
        "environment": env,
        "after_stack": after_stack,
        "after_environment": after_env,
    }


def test_env_stacks_and_cell_levels_read_every_env_tag():
    """Mutations: drop the `startswith("env/")` filter -- `load/app` becomes an env; or
    build `cell_levels` from `order` alone -- `qa` drops out."""
    tags = {"vpc": ["env/dev-us", "env/dev-eu"], "app": ["env/qa", "workload/app"], "m": []}
    assert w.env_stacks(tags) == {"dev-eu": ["vpc"], "dev-us": ["vpc"], "qa": ["app"]}
    assert w.cell_levels({"dev-us": ["dev-eu"]}, tags) == {"dev-eu": 0, "dev-us": 1, "qa": 0}


def test_upstream_keeps_a_shared_stack_inside_its_environment():
    """Rule 1. Mutation: drop the same-environment branch -- rule 2 then also returns
    `("vpc", "dev-eu")`."""
    tags = _tags(app="dev-eu dev-us", vpc="dev-eu dev-us")
    level = w.cell_levels({"dev-us": ["dev-eu"]}, tags)
    assert w.upstream(("app", "dev-us"), {"app": {"vpc"}}, tags, level) == {("vpc", "dev-us")}


def test_upstream_drops_instances_needs_orders_after_the_root():
    """Rule 2's level filter, prod shape. Mutation: drop the level filter -- `platform/dev-eu`
    also reaches `dns/prod-us`."""
    tags = _tags(dns="dev-us prod-us", platform="dev-eu prod-eu")
    order = {"prod-eu": ["dev-eu", "dev-us"], "prod-us": ["dev-eu", "dev-us"]}
    level = w.cell_levels(order, tags)
    deps = {"platform": {"dns"}}
    assert w.upstream(("platform", "dev-eu"), deps, tags, level) == {("dns", "dev-us")}
    assert w.upstream(("platform", "prod-eu"), deps, tags, level) == {
        ("dns", "dev-us"),
        ("dns", "prod-us"),
    }


def test_upstream_filters_by_the_root_level_across_two_hops():
    """Mutation: filter at `(a, uu)` by the walked node's level (L0) -- `(b, zz)` drops."""
    tags = _tags(v="ee", a="uu", b="ww zz")
    level = w.cell_levels({"ee": ["uu"], "zz": ["ww"]}, tags)
    deps = {"v": {"a"}, "a": {"b"}}
    assert w.upstream(("v", "ee"), deps, tags, level) == {("a", "uu"), ("b", "ww"), ("b", "zz")}


def test_upstream_walks_through_a_stack_with_no_env_tag():
    """Rule 3. Mutation: `continue` at an untagged stack -- the result is empty."""
    tags = {"s": ["env/dev-eu"], "m": ["workload/app"], "a": ["env/dev-eu"]}
    deps = {"s": {"m"}, "m": {"a"}}
    assert w.upstream(("s", "dev-eu"), deps, tags, w.cell_levels({}, tags)) == {("a", "dev-eu")}


def test_a_dead_end_reaches_the_later_instance_and_refuses():
    """Mutation: return no instances at a dead end -- no pair."""
    tags = _tags(v="eu", a="us")
    level = w.cell_levels({"us": ["eu"]}, tags)
    present = {("v", "eu"), ("a", "us")}
    pairs = w.inversions([_cell("v", "eu")], present, {"v": {"a"}}, tags, level)
    assert pairs == [(("v", "eu"), ("a", "us"))]


_PROBE_DEPS = {"dns": set(), "platform": {"dns"}, "edge": {"platform"}, "gr": {"edge", "dns"}}
_PROBE_TAGS = _tags(dns="dev-us", platform="dev-eu", edge="dev-us", gr="dev-eu")
_PROBE_CELLS = [
    _cell("dns", "dev-us"),
    _cell("platform", "dev-eu"),
    _cell("edge", "dev-us"),
    _cell("gr", "dev-eu"),
]
_PROBE_PRESENT = {(c["stack"], c["environment"]) for c in _PROBE_CELLS}


def test_the_zigzag_with_no_needs_refuses_nothing():
    """Mutation: `>=` for `>` -- level 0 = level 0 refuses."""
    level = w.cell_levels({}, _PROBE_TAGS)
    assert w.inversions(_PROBE_CELLS, _PROBE_PRESENT, _PROBE_DEPS, _PROBE_TAGS, level) == []


def test_the_gate_description_keeps_the_inversion_remedy_over_a_long_pair(monkeypatch, tmp_path):
    """`gate-state`'s `main` cuts `detect failed: <refusal>` to 140 characters, where `refusal`
    is the `run_annotated` output: the whole first error, its lines joined. These paths run past
    the cut, which drops the pair's tail, never the remedy. Mutation: put the pair first and the
    remedy last on the first line -- the remedy is cut."""
    pairs = [(("stacks/platform/network", "prod-eu"), ("stacks/dns/zones", "prod-us"))]
    order = {"prod-us": ["prod-eu"]}
    code = w.inversion_error(pairs, order, {"prod-eu": 0, "prod-us": 1})
    out = tmp_path / "out.txt"
    out.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))

    def refuse():
        raise SystemExit(code)

    with pytest.raises(SystemExit):
        run_annotated(refuse, refusal_output=True)
    refusal = github_outputs(out)["refusal"]
    gap = load_script("gate-state")._detect_gap("failure", refusal)[:140]
    assert gap == (
        "detect failed: needs order inverted, fix default-branch needs or tags: "
        "stacks/platform/network / prod-eu before stacks/dns/zones / prod-us, "
    )


def test_the_zigzag_under_needs_names_every_inverted_pair():
    """Mutation: drop the level comparison -- `edge / dev-us` after `platform / dev-eu` (a
    level lower) joins the message. Mutation: put the pair before the remedy on the first line
    -- red."""
    order = {"dev-us": ["dev-eu"]}
    level = w.cell_levels(order, _PROBE_TAGS)
    pairs = w.inversions(_PROBE_CELLS, _PROBE_PRESENT, _PROBE_DEPS, _PROBE_TAGS, level)
    assert w.inversion_error(pairs, order, level, "Open a new pull request.") == (
        "::error::needs order inverted, fix default-branch needs or tags: gr / dev-eu before "
        "dns / dev-us, which it runs after\n"
        "- gr / dev-eu (env-level 0) after dns / dev-us (env-level 1); dev-us's level comes "
        "from dev-eu -> dev-us\n"
        "- gr / dev-eu (env-level 0) after edge / dev-us (env-level 1); dev-us's level comes "
        "from dev-eu -> dev-us\n"
        "- platform / dev-eu (env-level 0) after dns / dev-us (env-level 1); dev-us's level "
        "comes from dev-eu -> dev-us\n"
        "Env-levels apply in order, so `after` cannot be met. Drop or reverse a `needs` entry "
        "in that chain on the default branch, or retag the stacks so the edge stays inside "
        "environments that order it. Open a new pull request."
    )


def test_inversions_roots_only_run_cells():
    """Mutation: iterate `present` instead of `cells` as roots -- the `v`/`a` pair appears."""
    tags = _tags(v="eu", a="us")
    level = w.cell_levels({"us": ["eu"]}, tags)
    assert w.inversions([], {("v", "eu"), ("a", "us")}, {"v": {"a"}}, tags, level) == []


def test_a_zigzag_without_needs_refuses_nothing():
    """Six cross-environment edges over two environments, no `needs`.

    Mutation: `>=` for `>` -- every edge refuses."""
    tags = {f"s{i}": [f"env/{'eu' if i % 2 else 'us'}"] for i in range(7)}
    deps = {f"s{i}": {f"s{i - 1}"} for i in range(1, 7)}
    cells = [_cell(s, t[0][len("env/") :]) for s, t in tags.items()]
    present = {(c["stack"], c["environment"]) for c in cells}
    assert w.inversions(cells, present, deps, tags, w.cell_levels({}, tags)) == []


def test_upstream_reads_an_environment_missing_from_the_levels_as_level_zero():
    """`layout: folder`/`workspace` envs need no table entry. Mutation: `level[env]` for
    `level.get(env, 0)` -- `KeyError`."""
    tags = _tags(app="qa", vpc="stg")
    assert w.upstream(("app", "qa"), {"app": {"vpc"}}, tags, {}) == {("vpc", "stg")}


def test_upstream_visits_each_node_of_a_diamond_lattice_once():
    """40 stacks, `s_i` after `s_{i-1}` and `s_{i-2}`, environments alternating.

    Mutation: drop `seen` -- 2^n paths; the test runs past `timeout 60`."""
    tags = {f"s{i}": [f"env/{'b' if i % 2 else 'a'}"] for i in range(40)}
    deps = {f"s{i}": {f"s{j}" for j in (i - 1, i - 2) if j >= 0} for i in range(40)}
    reached = w.upstream(("s39", "b"), deps, tags, w.cell_levels({}, tags))
    assert reached == {(f"s{i}", "b" if i % 2 else "a") for i in range(39)}


def test_a_run_cell_waits_on_a_pending_cell_outside_the_run():
    """Mutation: `out = pending & run` -- the first case returns `[]`."""
    tags = _tags(platform="eu", dns="us")
    level = w.cell_levels({}, tags)
    deps = {"platform": {"dns"}}
    run = [_cell("platform", "eu")]
    pending = {("dns", "us"), ("platform", "eu")}
    assert w.waiting_cells(run, pending, deps, tags, level) == [
        _wait("platform", "eu", "dns", "us")
    ]
    assert w.waiting_cells(run, {("platform", "eu")}, deps, tags, level) == []


def test_the_blocker_is_a_cell_the_user_can_apply_now():
    """`platform / eu` sorts first but waits on `zdns / us` itself.

    Mutation: take the sorted-first member without the own-upstream test -- `platform / eu`."""
    tags = _tags(zdns="us", platform="eu", edge="us")
    deps = {"platform": {"zdns"}, "edge": {"platform"}}
    pending = {("zdns", "us"), ("platform", "eu"), ("edge", "us")}
    got = w.waiting_cells([_cell("edge", "us")], pending, deps, tags, w.cell_levels({}, tags))
    assert got == [_wait("edge", "us", "zdns", "us")]


def test_three_targeted_runs_apply_a_zigzag_without_deadlock():
    """`dns/us -> platform/eu -> edge/us`, both environments targeted: apply us, eu, us.

    Mutation: drop the `- run` subtraction from `out` -- run 1 names `dns / us`, which it
    applies, as the blocker."""
    tags = _tags(dns="us", platform="eu", edge="us")
    level = w.cell_levels({}, tags)
    deps = {"platform": {"dns"}, "edge": {"platform"}}
    run1 = [_cell("dns", "us"), _cell("edge", "us")]
    pending = {("dns", "us"), ("platform", "eu"), ("edge", "us")}
    assert w.waiting_cells(run1, pending, deps, tags, level) == [
        _wait("edge", "us", "platform", "eu")
    ]
    pending -= {("dns", "us")}
    assert w.waiting_cells([_cell("platform", "eu")], pending, deps, tags, level) == []
    pending -= {("platform", "eu")}
    assert w.waiting_cells([_cell("edge", "us")], pending, deps, tags, level) == []


#: `r` (e1) after `b` (e0) after `a` (e1 e2) after `c` (ex e1); e1 needs ez, e2 needs e1.
_DEAD_END_TAGS = _tags(r="e1", b="e0", a="e1 e2", c="ex e1")
_DEAD_END_DEPS = {"r": {"b"}, "b": {"a"}, "a": {"c"}}
_DEAD_END_ORDER = {"e1": ["ez"], "e2": ["e1"]}


def test_a_cell_after_a_waiting_cell_waits_on_its_blocker():
    """`r`'s walk reaches `b` and never `c / ex`; `b`'s walk dead-ends at `a`, reaches `a / e2`
    and through it `c / ex`. So `b` waits on `c / ex`, and `r`, which runs after `b`, waits on
    that same blocker.

    Mutation: `break` after the first pass of the loop in `waiting_cells` -- `r` is missing."""
    level = w.cell_levels(_DEAD_END_ORDER, _DEAD_END_TAGS)
    run = [_cell("r", "e1"), _cell("b", "e0")]
    pending = {("r", "e1"), ("b", "e0"), ("c", "ex")}
    assert w.waiting_cells(run, pending, _DEAD_END_DEPS, _DEAD_END_TAGS, level) == [
        _wait("b", "e0", "c", "ex"),
        _wait("r", "e1", "c", "ex"),
    ]


def test_upstream_excludes_the_root_on_a_cycle():
    """Mutation: return `reached` without `- {root}` -- `a / e` is in its own walk."""
    tags = _tags(a="e", b="e")
    got = w.upstream(("a", "e"), {"a": {"b"}, "b": {"a"}}, tags, w.cell_levels({}, tags))
    assert got == {("b", "e")}


def _bound(stack, env):
    return {
        "stack": stack,
        "environment": env,
        "env_binding": f"{env}-apply",
        "plan_run_id": "42",
        "plan_sha256": SHA,
    }


def _projected(stack, env):
    """A `_bound` or `_outputs` cell's env projection, written out field by field."""
    return {
        "stack": stack,
        "environment": env,
        "plan_run_id": "42",
        "plan_sha256": SHA,
        "env_binding": f"{env}-apply",
    }


def _lane_ids(order, deps, cells, tags, level):
    """Each lane's (stack, env) cells in run order, as `stage_outputs`' `lanes` and `levels`
    resolve them."""
    out = w.stage_outputs(order, deps, cells, tags, level)
    maps = [json.loads(text) for text in json.loads(out["levels"])]
    return [
        [(c["stack"], c["environment"]) for s in lane["stages"] for c in maps[s["level"]][s["key"]]]
        for lane in json.loads(out["lanes"])
    ]


def test_lanes_join_cells_through_an_unchanged_middle_stack():
    """Pin: a cell shares its upstream cell's lane, later in run order. Mutation: union only on
    direct `deps` between present cells (`_components` iterates
    `{(s, k[1]) for s in deps.get(k[0], ())}` instead of `upstream`) -- `a` and `c` split, `a`
    merges with `d` on key list [L0-W0]: red. Within a stage, run order is `cells` order, so
    `d`'s lane is first. Mutation: `sorted(g, reverse=True)` in `_lane_groups`' return -- `c`
    before `a`: red."""
    tags = _tags(a="dev", b="dev", c="dev", d="dev")
    deps = {"a": set(), "b": {"a"}, "c": {"b"}, "d": set()}
    cells = [_bound("c", "dev"), _bound("d", "dev"), _bound("a", "dev")]
    level = w.cell_levels({}, tags)
    assert _lane_ids({}, deps, cells, tags, level) == [[("d", "dev")], [("a", "dev"), ("c", "dev")]]


def test_lanes_partition_the_cells():
    """Pin: every cell in exactly one lane. Mutation: `_components` returns
    `list(out.values())[:-1]` -- `c`'s lane drops and `check_handoff` refuses: red."""
    tags = _tags(a="dev", b="dev prod", c="dev")
    deps = {"a": set(), "m": set(), "b": {"m"}, "n": {"m"}, "c": {"n"}}
    cells = [_bound("c", "dev"), _bound("b", "prod"), _bound("a", "dev"), _bound("b", "dev")]
    out = _lane_ids({}, deps, cells, tags, w.cell_levels({}, tags))
    assert len(out) == 3
    flat = [c for lane in out for c in lane]
    assert sorted(flat) == sorted((c["stack"], c["environment"]) for c in cells)
    assert len(flat) == len(cells)


def test_lanes_two_populated_env_levels_are_one_lane():
    """Pin: two independent chains on two env-levels run as one lane, in run order. Mutation:
    delete the more-than-one-env-level branch of `_lane_groups` -- two lanes: red."""
    tags = _tags(a="dev", b="dev", c="prod", d="prod")
    deps = {"a": set(), "b": {"a"}, "c": set(), "d": {"c"}}
    order = {"prod": ["dev"]}
    cells = [_bound("d", "prod"), _bound("b", "dev"), _bound("c", "prod"), _bound("a", "dev")]
    assert _lane_ids(order, deps, cells, tags, w.cell_levels(order, tags)) == [
        [("a", "dev"), ("b", "dev"), ("c", "prod"), ("d", "prod")]
    ]


def test_lanes_merge_equal_key_lists_and_split_different_ones():
    """Pin: independent components on the same stages share a lane; a different key list is
    its own. Mutation: key `merged` by `min(g)` instead of the key tuple -- `a` and `c`
    split into two lanes: red; `g` for `sorted(g)` in `_lane_groups`' return -- the merged lane
    leaves run order and `check_handoff` refuses: red."""
    tags = _tags(a="dev", b="dev", c="dev", d="dev", e="dev")
    deps = {"a": set(), "b": {"a"}, "c": set(), "d": {"c"}, "e": set()}
    cells = [_bound(s, "dev") for s in "edcba"]
    assert _lane_ids({}, deps, cells, tags, w.cell_levels({}, tags)) == [
        [("e", "dev")],
        [("c", "dev"), ("a", "dev"), ("d", "dev"), ("b", "dev")],
    ]


def test_lanes_read_the_level_map_for_reach():
    """Pin: `level` narrows `upstream`'s reach, so `R/e` does not reach `A/e` through
    `B/z`, an instance `needs` orders after the root. Mutation: pass `{}` as `level` to
    `upstream` in `_components` -- one lane: red."""
    order = {"z": ["x"]}
    tags = _tags(R="e", B="x z", A="x e")
    deps = {"A": set(), "B": {"A"}, "R": {"B"}}
    level = w.cell_levels(order, tags)
    assert level == {"e": 0, "x": 0, "z": 1}
    cells = [_bound("R", "e"), _bound("A", "e")]
    assert _lane_ids(order, deps, cells, tags, level) == [[("A", "e")], [("R", "e")]]


def _paired(n):
    """`n` lanes of two `dev` cells each, `p<i>-<j>` on wave `i` and `q<i>-<j>` after it on wave
    `j`, waves set by an untagged backbone `b<k>` on wave `k`: each lane's key list is its own
    pair, so none merge, over at most 24 stages."""
    deps = {f"b{k}": ({f"b{k - 1}"} if k else set()) for k in range(24)}
    cells = []
    for i, j in list(itertools.combinations(range(24), 2))[:n]:
        lo, hi = f"p{i}-{j}", f"q{i}-{j}"
        deps[lo] = {f"b{i - 1}"} if i else set()
        deps[hi] = {lo, f"b{j - 1}"}
        cells += [_bound(lo, "dev"), _bound(hi, "dev")]
    return cells, deps, {c["stack"]: ["env/dev"] for c in cells}


def test_lanes_allow_256_and_refuse_257():
    """Mutations: `> 257` in the lane-count refusal -- 257 passes: red; `>= 256` -- 256
    refuses: red."""
    cells, deps, tags = _paired(256)
    assert len(_lane_ids({}, deps, cells, tags, {})) == 256
    cells, deps, tags = _paired(257)
    with pytest.raises(SystemExit) as exc:
        w.stage_outputs({}, deps, cells, tags, {})
    assert str(exc.value) == (
        "::error::the apply spans 257 lanes (> 256), one per set of cells that order against "
        "each other; split the change."
    )


def _two_lanes():
    """`a` then `b` in `dev`, and `c` in `qa` ordered against neither: lane 0 holds `L0-W0` and
    `L0-W1`, lane 1 `L0-W0` alone. Returns (cells, deps, tags)."""
    cells = [_bound("a", "dev"), _bound("c", "qa"), _bound("b", "dev")]
    return cells, {"a": set(), "b": {"a"}, "c": set()}, _tags(a="dev", b="dev", c="qa")


def test_stage_outputs_emits_two_lanes_whole():
    """Both lanes hold `L0-W0`; `levels` is lane-major, `n` lane-local, `cells` in global run
    order. Mutations: build `cells` from the rows (lane-major: `a`, `b`, `c`) -- red; drop
    `"of"` from each lane -- red."""
    cells, deps, tags = _two_lanes()
    a, c, b = cells
    out = w.stage_outputs({}, deps, cells, tags, w.cell_levels({}, tags))
    assert out == {
        "lanes": json.dumps(
            [
                {
                    "lane": 0,
                    "of": 2,
                    "stages": [
                        {"key": "L0-W0", "n": 0, "level": 0, "first": True},
                        {"key": "L0-W1", "n": 1, "level": 0, "first": False},
                    ],
                    "keys": ["L0-W0", "L0-W1"],
                    "counts": [1, 1],
                },
                {
                    "lane": 1,
                    "of": 2,
                    "stages": [{"key": "L0-W0", "n": 0, "level": 1, "first": True}],
                    "keys": ["L0-W0"],
                    "counts": [1],
                },
            ]
        ),
        "levels": json.dumps(
            [json.dumps({"L0-W0": [a], "L0-W1": [b]}), json.dumps({"L0-W0": [c]})]
        ),
        "projections": json.dumps(
            [
                json.dumps({"L0-W0": [_projected("a", "dev")], "L0-W1": [_projected("b", "dev")]}),
                json.dumps({"L0-W0": [_projected("c", "qa")]}),
            ]
        ),
        "bindings": '["dev-apply", "qa-apply"]',
        "cells": json.dumps(
            [
                {"stack": "a", "environment": "dev"},
                {"stack": "c", "environment": "qa"},
                {"stack": "b", "environment": "dev"},
            ]
        ),
        "empty": False,
        "lock_in_entry": "false",
        "one_cell": "false",
    }


def test_bindings_cover_every_lane_of_the_first_env_level_and_no_later_one():
    """Mutations: emit only `levels[0]`'s bindings (`rows[:1]` in `_emit`'s binding set) --
    `qa-apply` drops and the self-check refuses: red; emit every level's (drop `if i == first`)
    -- `prod-apply` joins and the self-check refuses: red."""
    cells, deps, tags = _two_lanes()
    out = w.stage_outputs({}, deps, cells, tags, w.cell_levels({}, tags))
    assert json.loads(out["bindings"]) == ["dev-apply", "qa-apply"]
    order = {"prod": ["dev"]}
    cells = [_bound("a", "prod"), _bound("a", "dev")]
    tags = _tags(a="dev prod")
    out = w.stage_outputs(order, {"a": set()}, cells, tags, w.cell_levels(order, tags))
    assert (_keys(out), json.loads(out["bindings"])) == ([["L0-W0", "L1-W0"]], ["dev-apply"])


def _handoff():
    """`_two_lanes`' outputs parsed, with the rows, cells and first-level cells they came from."""
    cells, deps, tags = _two_lanes()
    a, c, b = cells
    out = w.stage_outputs({}, deps, cells, tags, w.cell_levels({}, tags))
    parsed = {
        "lanes": json.loads(out["lanes"]),
        "levels": [json.loads(t) for t in json.loads(out["levels"])],
        "projections": [json.loads(t) for t in json.loads(out["projections"])],
        "bindings": json.loads(out["bindings"]),
        "empty": out["empty"],
    }
    rows = [(0, "L0-W0", 0, [a]), (0, "L0-W1", 0, [b]), (1, "L0-W0", 0, [c])]
    return parsed, rows, cells


def _check(parsed, rows, cells):
    out = {
        "lanes": json.dumps(parsed["lanes"]),
        "levels": json.dumps([json.dumps(m) for m in parsed["levels"]]),
        "projections": json.dumps([json.dumps(m) for m in parsed["projections"]]),
        "bindings": json.dumps(parsed["bindings"]),
        "empty": parsed["empty"],
    }
    w.check_handoff(out, rows, cells, cells)


def _wrong_n(p, rows, cells):
    p["lanes"][0]["stages"][1]["n"] = 0
    return rows, cells


def _level_as_text(p, rows, cells):
    p["lanes"][0]["stages"][0]["level"] = "0"
    return rows, cells


def _wrong_key(p, rows, cells):
    p["lanes"][0]["keys"][1] = "L0-W0"
    return rows, cells


def _wrong_count(p, rows, cells):
    p["lanes"][0]["counts"][0] = 2
    return rows, cells


def _lane_1_reads_lane_0s_map(p, rows, cells):
    p["lanes"][1]["stages"][0]["level"] = 0
    return rows, cells


def _empty_stage(p, rows, cells):
    p["levels"][1]["L0-W0"] = []
    p["lanes"][1]["counts"][0] = 0
    p["bindings"] = ["dev-apply"]
    return [*rows[:2], (1, "L0-W0", 0, [])], cells[::2]


def _empty_lane(p, rows, cells):
    p["lanes"][1].update(stages=[], keys=[], counts=[])
    p["bindings"] = ["dev-apply"]
    return rows[:2], cells[::2]


def _dropped_lane(p, rows, cells):
    del p["lanes"][1]
    p["lanes"][0]["of"] = 1
    return rows[:2], cells


def _scheduled_twice(p, rows, cells):
    p["levels"][0]["L0-W1"].append(cells[1])
    p["lanes"][0]["counts"][1] = 2
    return [rows[0], (0, "L0-W1", 0, [cells[2], cells[1]]), rows[2]], cells


def _no_bindings(p, rows, cells):
    p["bindings"] = []
    return rows, cells


def _lane_0s_binding_missing(p, rows, cells):
    p["bindings"] = ["qa-apply"]
    return rows, cells


def _projection_dropped(p, rows, cells):
    del p["projections"][1]
    return rows, cells


def _projection_without_digest(p, rows, cells):
    del p["projections"][0]["L0-W1"][0]["plan_sha256"]
    return rows, cells


def _projection_rekeyed(p, rows, cells):
    p["projections"][1] = {"L0-W1": p["projections"][1]["L0-W0"]}
    return rows, cells


def _cell_without_digest(p, rows, cells):
    for c in (cells[0], p["levels"][0]["L0-W0"][0], p["projections"][0]["L0-W0"][0]):
        del c["plan_sha256"]
    return rows, cells


def _lanes_swapped(p, rows, cells):
    p["lanes"].reverse()
    return rows, cells


def _extra_stage(p, rows, cells):
    lane = p["lanes"][0]
    lane["stages"].append({"key": "L0-W0", "n": 2, "level": 1, "first": False})
    lane["keys"].append("L0-W0")
    lane["counts"].append(1)
    return rows, cells


def _lane_as_false(p, rows, cells):
    p["lanes"][0]["lane"] = False
    return rows, cells


def _empty_over_cells(p, rows, cells):
    p["empty"] = True
    return rows, cells


def _wrong_first(p, rows, cells):
    p["lanes"][0]["stages"][1]["first"] = True
    return rows, cells


def _first_as_one(p, rows, cells):
    p["lanes"][0]["stages"][0]["first"] = 1
    return rows, cells


def _stages_reversed(p, rows, cells):
    """Lane 0 runs `L0-W1` before `L0-W0`, renumbered and with `first` by position, so every
    stage resolves by its own key."""
    lane = p["lanes"][0]
    lane["stages"].reverse()
    for n, stage in enumerate(lane["stages"]):
        stage.update(n=n, first=n == 0)
    lane["keys"].reverse()
    lane["counts"].reverse()
    return rows, cells


@pytest.mark.parametrize(
    ("corrupt", "reason"),
    [
        (_wrong_n, "lane 0 stage 1 does not resolve to its cells"),
        (_wrong_key, "lane 0 stage 1 does not resolve to its cells"),
        (_level_as_text, "lane 0 stage 0 does not resolve to its cells"),
        (_wrong_count, "lane 0 stage 0 does not resolve to its cells"),
        (_lane_1_reads_lane_0s_map, "lane 1 stage 0 does not resolve to its cells"),
        (_empty_stage, "lane 1 stage 0 does not resolve to its cells"),
        (_empty_lane, "lane 1 holds no stage"),
        (_dropped_lane, "a cell is scheduled other than once"),
        (_scheduled_twice, "a cell is scheduled other than once"),
        (_no_bindings, "the bindings are not those of the first env-level"),
        (_lane_0s_binding_missing, "the bindings are not those of the first env-level"),
        (_lanes_swapped, "lane 0 is numbered 1 of 2"),
        (_lane_as_false, "lane 0 is numbered False of 2"),
        (_extra_stage, "lane 0 holds 3 stages, not 2"),
        (_empty_over_cells, "empty reads True for 3 cells"),
        (_wrong_first, "lane 0 stage 1 does not resolve to its cells"),
        (_first_as_one, "lane 0 stage 0 does not resolve to its cells"),
        (_stages_reversed, "lane 0 stage 0 does not resolve to its cells"),
        (_projection_dropped, "1 projections for 2 levels"),
        (_projection_without_digest, "projection 0 is not level 0 cut to its projected fields"),
        (_projection_rekeyed, "projection 1 is not level 1 cut to its projected fields"),
        (_cell_without_digest, "a cell of level 0 lacks plan_sha256"),
    ],
)
def test_check_handoff_refuses_a_corrupted_handoff(corrupt, reason):
    """Each case breaks one property alone. Mutations, one per check in `check_handoff` and
    `_resolved`, each turns its cases red: drop `and _is(stage["n"], n)` (`_wrong_n`); the
    `keys[n]` test (`_wrong_key`); the `counts[n]` test (`_wrong_count`); `and got == row`
    (`_lane_1_reads_lane_0s_map`); `got and` (`_empty_stage`); the no-stage refusal
    (`_empty_lane`); the scheduled-once refusal (`_dropped_lane`, `_scheduled_twice`); the
    bindings refusal (`_no_bindings`, `_lane_0s_binding_missing`); the numbering refusal
    (`_lanes_swapped`); drop `_is`'s int type test (`_lane_as_false`, as `0 == False`); catch
    only `IndexError` and `KeyError` in `_resolved` (`_level_as_text` raises `TypeError`);
    drop the stage-count refusal (`_extra_stage`, an `IndexError`); drop the
    `empty` refusal (`_empty_over_cells`); drop the `first` comparison (`_wrong_first`); compare
    `first` with `!=` (`_first_as_one`, as `1 == True`); look the row up by the stage's own key,
    `(lane, key)`, instead of by position (`_stages_reversed`); the projection-count refusal
    (`_projection_dropped`); the projection equality (`_projection_without_digest`,
    `_projection_rekeyed`); the missing-field refusal (`_cell_without_digest`)."""
    parsed, rows, cells = _handoff()
    _check(parsed, rows, cells)
    rows, cells = corrupt(parsed, rows, cells)
    with pytest.raises(SystemExit) as exc:
        _check(parsed, rows, cells)
    assert str(exc.value) == (
        f"::error::the apply's lane handoff does not resolve to its stages ({reason}); this is an "
        "engine defect, so nothing applies. Report it with this run's detect log."
    )


def test_stage_outputs_refuses_a_corrupted_emitter(monkeypatch):
    """Mutation: delete the `check_handoff` call in `stage_outputs` -- the wrong `n` is returned:
    red."""
    emit = w._emit

    def corrupted(rows, run):
        out = emit(rows, run)
        lanes = json.loads(out["lanes"])
        lanes[0]["stages"][1]["n"] = 0
        return {**out, "lanes": json.dumps(lanes)}

    monkeypatch.setattr(w, "_emit", corrupted)
    cells, deps, tags = _two_lanes()
    with pytest.raises(SystemExit) as exc:
        w.stage_outputs({}, deps, cells, tags, w.cell_levels({}, tags))
    assert str(exc.value) == (
        "::error::the apply's lane handoff does not resolve to its stages (lane 0 stage 1 does not "
        "resolve to its cells); this is an engine defect, so nothing applies. Report it with this "
        "run's detect log."
    )


def test_stage_outputs_refuses_a_cell_without_a_projected_field():
    """A cell without `plan_sha256` refuses as a handoff defect, not a `KeyError`. Mutation: cut
    the projection with `if f in c` and no refusal -- the run is returned, red."""
    cell = {"stack": "a", "environment": "dev", "env_binding": "dev-apply", "plan_run_id": "42"}
    with pytest.raises(SystemExit) as exc:
        w.stage_outputs({}, {"a": set()}, [cell], _tags(a="dev"), {})
    assert str(exc.value) == (
        "::error::the apply's lane handoff does not resolve to its stages (a cell of level 0 "
        "lacks plan_sha256); this is an engine defect, so nothing applies. Report it with this "
        "run's detect log."
    )


def test_stage_outputs_refuses_a_zero_cell_handoff_read_as_work(monkeypatch):
    """With no cell, an emitter that writes `empty: False` is refused. Mutation: call
    `check_handoff` only when the run holds a cell (`if run:`) -- returned, red."""
    emit = w._emit
    monkeypatch.setattr(w, "_emit", lambda rows, run: {**emit(rows, run), "empty": False})
    with pytest.raises(SystemExit) as exc:
        w.stage_outputs({}, {"stacks/a": set()}, [], {}, {})
    assert str(exc.value) == (
        "::error::the apply's lane handoff does not resolve to its stages (empty reads False for 0 "
        "cells); this is an engine defect, so nothing applies. Report it with this run's detect "
        "log."
    )
