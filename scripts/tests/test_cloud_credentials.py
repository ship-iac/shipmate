"""`scripts/cloud-credentials`: the shape check of a cell's `cred`, run as its entry point.

Threat model: an accidental edit that passes a missing or malformed `cred`, or reports a valid AWS
one as no credential, so a cell runs with an identity the table did not choose. A hostile `cred`
is out of scope: the engine's own detect jobs write it.
"""

import json
import os
import subprocess
import sys

import pytest
from _loader import ENGINE

SCRIPT = ENGINE / "scripts" / "cloud-credentials"
ROLE = "arn:aws:iam::1:role/x"
REFUSAL = (
    "::error::this cell's `cred` is neither {} nor a JSON object of exactly a non-empty role and "
    "region, so no cloud credential is configured and the cell does not run; this is an engine "
    "defect.\n"
)


def _run(tmp_path, cred):
    out = tmp_path / "github_output"
    out.write_text("", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "CRED"}
    env["GITHUB_OUTPUT"] = str(out)
    if cred is not None:
        env["CRED"] = cred
    r = subprocess.run(
        [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False
    )
    return r.returncode, r.stdout, r.stderr, out.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("cred", "stdout"),
    [
        ({"role": ROLE, "region": "eu-west-1"}, ""),
        ({}, "This cell resolves no cloud credential, so the step assumes no role.\n"),
    ],
    ids=["aws", "none"],
)
def test_a_valid_cred_passes_and_writes_no_output(tmp_path, cred, stdout):
    """`docs/troubleshooting.md` quotes the `none` line. Mutations: write a `cloud` step output --
    both red; drop the line -- `none` red; print it for `aws` too -- `aws` red."""
    assert _run(tmp_path, json.dumps(cred)) == (0, stdout, "", "")


@pytest.mark.parametrize(
    "cred",
    [
        None,
        "",
        '{"role":',
        "null",
        "[]",
        json.dumps({"role": ROLE}),
        json.dumps({"role": ROLE, "region": "eu-west-1", "account": "1"}),
        json.dumps({"role": ROLE, "region": ""}),
    ],
    ids=["absent", "empty", "malformed", "null", "list", "missing-key", "extra-key", "empty-value"],
)
def test_any_other_cred_refuses_with_no_output_and_no_value(tmp_path, cred):
    """Mutations: pass instead of refusing -- all red; default an absent `CRED` to
    `{}` -- `absent` red; put the raw value in the refusal -- red."""
    assert _run(tmp_path, cred) == (1, "", REFUSAL, "")
