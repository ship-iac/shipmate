import hashlib
import json

from _loader import load_script

pc = load_script("plan-classify")


def _rc(*actions):
    return {"change": {"actions": list(actions)}}


def test_classify_counts_add_change_destroy():
    plan = {
        "resource_changes": [
            _rc("create"),
            _rc("update"),
            _rc("delete"),
            _rc("no-op"),
            _rc("read"),
        ]
    }
    assert pc.classify(plan) == {"changed": True, "add": 1, "change": 1, "destroy": 1}


def test_classify_no_op_and_read_are_not_changes():
    plan = {"resource_changes": [_rc("no-op"), _rc("read")]}
    assert pc.classify(plan) == {"changed": False, "add": 0, "change": 0, "destroy": 0}


def test_classify_import_only_is_a_change():
    """Reddens when classify ignores `change.importing`."""
    plan = {"resource_changes": [{"change": {"actions": ["no-op"], "importing": {"id": "x"}}}]}
    assert pc.classify(plan) == {"changed": True, "add": 0, "change": 0, "destroy": 0}


def test_classify_applied_import_block_is_not_a_change():
    """Reddens when classify tests for the `importing` key rather than a non-null value."""
    plan = {"resource_changes": [{"change": {"actions": ["no-op"], "importing": None}}]}
    assert pc.classify(plan) == {"changed": False, "add": 0, "change": 0, "destroy": 0}


#: `resource_changes` of `tofu show -json` (1.13.1) on a plan whose one difference is a `moved`
#: block, captured raw; the tally of that plan is `Plan: 0 to add, 0 to change, 0 to destroy.`.
_MOVED = {
    "address": "terraform_data.b",
    "previous_address": "terraform_data.a",
    "mode": "managed",
    "type": "terraform_data",
    "name": "b",
    "provider_name": "terraform.io/builtin/terraform",
    "change": {
        "actions": ["no-op"],
        "before": {
            "id": "7cc7f036-e2ff-0e62-ad6c-d06480c5c59e",
            "input": "v",
            "output": "v",
            "triggers_replace": None,
        },
        "after": {
            "id": "7cc7f036-e2ff-0e62-ad6c-d06480c5c59e",
            "input": "v",
            "output": "v",
            "triggers_replace": None,
        },
        "after_unknown": {},
        "before_sensitive": {},
        "after_sensitive": {},
    },
}


def test_classify_moved_only_is_a_change():
    """The apply writes the new address to the state. Without it a later removal of the `moved`
    block plans a destroy and a create. Reddens when classify ignores `previous_address`."""
    assert pc.classify({"resource_changes": [_MOVED]}) == {
        "changed": True,
        "add": 0,
        "change": 0,
        "destroy": 0,
    }


def test_classify_output_only_change_is_a_change():
    plan = {"resource_changes": [], "output_changes": {"name": {"actions": ["update"]}}}
    assert pc.classify(plan)["changed"] is True


def test_classify_empty_plan():
    assert pc.classify({}) == {"changed": False, "add": 0, "change": 0, "destroy": 0}


def test_fingerprint_excludes_non_tfvar_and_is_sorted_deterministic():
    a = pc.fingerprint(
        {"TF_VAR_env": "dev-eu", "TF_VAR_region": "eu", "AWS_SECRET": "x", "PATH": "/"}
    )
    b = pc.fingerprint({"TF_VAR_region": "eu", "TF_VAR_env": "dev-eu"})
    assert a == b and len(a) == 64


def test_fingerprint_includes_tf_workspace_only_when_set():
    with_ws = pc.fingerprint({"TF_WORKSPACE": "dev-us"})
    with_ws2 = pc.fingerprint({"TF_WORKSPACE": "dev-eu"})
    empty = pc.fingerprint({})
    empty_blank_ws = pc.fingerprint({"TF_WORKSPACE": ""})
    assert with_ws != with_ws2  # env identity disambiguates workspaces
    assert empty == empty_blank_ws  # unset/blank == excluded (stacks/folders unchanged)


def test_fingerprint_excludes_empty_tfvar():
    # set-empty TF_VAR_* must hash identically to absent (folders inject nothing)
    assert pc.fingerprint({"TF_VAR_env": ""}) == pc.fingerprint({})


def test_fingerprint_empty_tfvar_matches_absent_with_others():
    a = pc.fingerprint({"TF_VAR_env": "dev-eu", "TF_VAR_region": ""})
    b = pc.fingerprint({"TF_VAR_env": "dev-eu"})
    assert a == b


def test_fingerprint_stacks_flavor_matches_tfvar_only_algo():
    # Base algo is sorted TF_VAR_* name->value JSON; TF_WORKSPACE unset must not change it.
    env = {"TF_VAR_env": "dev-eu", "TF_VAR_region": "eu-west-1"}
    base = hashlib.sha256(
        json.dumps(dict(sorted(env.items())), sort_keys=True).encode()
    ).hexdigest()
    assert pc.fingerprint(env) == base


def test_main_classifies_the_plan_json_in_the_working_directory(tmp_path, monkeypatch):
    """Mutation: open `"plan.jsonx"` in `main`."""
    plan = {"resource_changes": [_rc("create"), _rc("update"), _rc("delete", "create")]}
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    pc.main(["plan-classify"])
    assert (tmp_path / "out").read_text(encoding="utf-8") == (
        "changed=true\nadd=2\nchange=1\ndestroy=1\n"
    )
