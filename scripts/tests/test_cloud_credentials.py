"""`scripts/cloud-credentials`: the shape check of a cell's `cred`, the Google and the Azure login,
run as its entry point. Only the transport is replaced; one test runs the real one against
127.0.0.1.

Threat model: an accidental edit that passes a missing or malformed `cred`, or reads a valid one
as another cloud's or as none, so a cell runs with an identity the table did not choose; one that
exports a credential the cloud did not accept; and one that lets a token, or a line of the cloud's
answer, reach the log. A hostile `cred` is out of scope: the engine's own detect jobs write it.
"""

import base64
import errno
import http.client
import http.server
import json
import os
import pathlib
import socket
import stat
import subprocess
import sys
import threading
import urllib.error
import urllib.parse

import pytest
from _loader import ENGINE, load_script
from _shipmate import run_annotated

SCRIPT = ENGINE / "scripts" / "cloud-credentials"
ROLE = "arn:aws:iam::1:role/x"
REFUSAL = (
    "::error::this cell's `cred` is neither {} nor a JSON object of exactly a non-empty role and "
    "region, a non-empty provider and service_account, or a non-empty client_id, subscription_id "
    "and tenant_id, so no cloud credential is configured and the cell does not run; this is an "
    "engine defect.\n"
)

PROVIDER = (
    "projects/123456789/locations/global/workloadIdentityPools/github-pool/providers/github-oidc"
)
ACCOUNT = "shipmate-plan@acme-infra.iam.gserviceaccount.com"
SUB = "repo:acme/infra:environment:dev-plan"
REQUEST_URL = "https://runner.actions.example/idtoken?api-version=2.0"
BEARER = "BEARER-canary-1"
FEDERATED = "ya29.FEDERATED-canary-3"
ACCESS = "ya29.ACCESS-canary-4"

TENANT = "11111111-1111-1111-1111-111111111111"
SUBSCRIPTION = "22222222-2222-2222-2222-222222222222"
CLIENT = "33333333-3333-3333-3333-333333333333"
AZURE_CRED = {"client_id": CLIENT, "subscription_id": SUBSCRIPTION, "tenant_id": TENANT}
ISSUER = "https://token.actions.githubusercontent.com"
ARM_ACCESS = "eyJ0.ARM-canary-5"


def _jwt(payload):
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return "eyJh." + base64.urlsafe_b64encode(raw).decode().rstrip("=") + ".JWT-canary-2"


JWT = _jwt({"sub": SUB})
JSON_HEADER = {"Content-Type": "application/json"}

#: The login's three requests, hand-written whole: method, URL, headers, body.
AUDIENCE_URL = (
    "https://runner.actions.example/idtoken?api-version=2.0&audience=https%3A%2F%2F"
    "iam.googleapis.com%2Fprojects%2F123456789%2Flocations%2Fglobal%2FworkloadIdentityPools%2F"
    "github-pool%2Fproviders%2Fgithub-oidc"
)
REQUESTS = [
    ("GET", AUDIENCE_URL, {"Authorization": "Bearer BEARER-canary-1"}, None),
    (
        "POST",
        "https://sts.googleapis.com/v1/token",
        JSON_HEADER,
        {
            "audience": (
                "//iam.googleapis.com/projects/123456789/locations/global/workloadIdentityPools/"
                "github-pool/providers/github-oidc"
            ),
            "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
            "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
            "scope": "https://www.googleapis.com/auth/cloud-platform",
            "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
            "subjectToken": JWT,
        },
    ),
    (
        "POST",
        (
            "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/"
            "shipmate-plan@acme-infra.iam.gserviceaccount.com:generateAccessToken"
        ),
        {**JSON_HEADER, "Authorization": "Bearer ya29.FEDERATED-canary-3"},
        {"scope": ["https://www.googleapis.com/auth/cloud-platform"]},
    ),
]

#: The credential file, hand-written whole.
CREDENTIAL_FILE = {
    "type": "external_account",
    "audience": (
        "//iam.googleapis.com/projects/123456789/locations/global/workloadIdentityPools/"
        "github-pool/providers/github-oidc"
    ),
    "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
    "token_url": "https://sts.googleapis.com/v1/token",
    "service_account_impersonation_url": (
        "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/"
        "shipmate-plan@acme-infra.iam.gserviceaccount.com:generateAccessToken"
    ),
    "credential_source": {
        "url": AUDIENCE_URL,
        "headers": {"Authorization": "Bearer BEARER-canary-1"},
        "format": {"type": "json", "subject_token_field_name": "value"},
    },
}

AZURE_JWT = _jwt({"iss": ISSUER, "sub": SUB})
FORM_HEADER = {"Content-Type": "application/x-www-form-urlencoded"}

#: The Azure login's two requests, hand-written whole; the body is the form's sorted pairs.
AZURE_REQUESTS = [
    (
        "GET",
        (
            "https://runner.actions.example/idtoken?api-version=2.0"
            "&audience=api%3A%2F%2FAzureADTokenExchange"
        ),
        {"Authorization": "Bearer BEARER-canary-1"},
        None,
    ),
    (
        "POST",
        (
            "https://login.microsoftonline.com/11111111-1111-1111-1111-111111111111"
            "/oauth2/v2.0/token"
        ),
        FORM_HEADER,
        [
            ("client_assertion", AZURE_JWT),
            ("client_assertion_type", "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"),
            ("client_id", "33333333-3333-3333-3333-333333333333"),
            ("grant_type", "client_credentials"),
            ("scope", "https://management.azure.com/.default"),
        ],
    ),
]

#: What the Azure login appends to `$GITHUB_ENV`, hand-written whole.
AZURE_EXPORTS = """\
ARM_CLIENT_ID<<SHIPMATE_EOF
33333333-3333-3333-3333-333333333333
SHIPMATE_EOF
ARM_SUBSCRIPTION_ID<<SHIPMATE_EOF
22222222-2222-2222-2222-222222222222
SHIPMATE_EOF
ARM_TENANT_ID<<SHIPMATE_EOF
11111111-1111-1111-1111-111111111111
SHIPMATE_EOF
ARM_USE_AZUREAD<<SHIPMATE_EOF
true
SHIPMATE_EOF
ARM_USE_CLI<<SHIPMATE_EOF
false
SHIPMATE_EOF
ARM_USE_OIDC<<SHIPMATE_EOF
true
SHIPMATE_EOF
"""

AZURE_GITHUB_OK = (200, json.dumps({"value": AZURE_JWT}))
AZURE_ANSWERS = [AZURE_GITHUB_OK, (200, json.dumps({"access_token": ARM_ACCESS}))]

GITHUB_OK = (200, json.dumps({"value": JWT}))
EXCHANGE_OK = (200, json.dumps({"access_token": FEDERATED}))
IMPERSONATE_OK = (200, json.dumps({"accessToken": ACCESS}))
ANSWERS = [GITHUB_OK, EXCHANGE_OK, IMPERSONATE_OK]

#: Every variable that beats the credential file or moves the login's endpoints, hand-written.
COMPETING = (
    "GOOGLE_CREDENTIALS",
    "GOOGLE_CLOUD_KEYFILE_JSON",
    "GCLOUD_KEYFILE_JSON",
    "GOOGLE_OAUTH_ACCESS_TOKEN",
    "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT",
    "GOOGLE_BACKEND_CREDENTIALS",
    "GOOGLE_BACKEND_IMPERSONATE_SERVICE_ACCOUNT",
    "GOOGLE_BACKEND_STORAGE_CUSTOM_ENDPOINT",
    "GOOGLE_STORAGE_CUSTOM_ENDPOINT",
    "STORAGE_EMULATOR_HOST",
    "GOOGLE_BACKEND_UNIVERSE_DOMAIN",
)


#: Four names the Azure login refuses, sorted: two of its own, a known and an invented `ARM_` one.
AZURE_COMPETING = (
    "ARM_CLIENT_SECRET",
    "ARM_INVENTED",
    "AZURESUBSCRIPTION_SERVICE_CONNECTION_ID",
    "AZURE_FEDERATED_TOKEN_FILE",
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
        ({}, "This cell resolves no cloud credential, so the step configures none.\n"),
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
        json.dumps(
            {"role": ROLE, "region": "eu-west-1", "provider": PROVIDER, "service_account": ACCOUNT}
        ),
        json.dumps({"provider": PROVIDER}),
        json.dumps({"provider": PROVIDER, "service_account": ""}),
        json.dumps({"client_id": CLIENT, "subscription_id": SUBSCRIPTION}),
        json.dumps({**AZURE_CRED, "tenant_id": ""}),
        json.dumps({"provider": PROVIDER, "service_account": ACCOUNT, "tenant_id": TENANT}),
    ],
    ids=[
        "absent",
        "empty",
        "malformed",
        "null",
        "list",
        "missing-key",
        "extra-key",
        "empty-value",
        "both-clouds",
        "missing-google-key",
        "empty-service-account",
        "missing-azure-key",
        "empty-tenant",
        "azure-key-beside-google",
    ],
)
def test_any_other_cred_refuses_with_no_output_and_no_value(tmp_path, cred):
    """Mutations: pass instead of refusing -- all red; default an absent `CRED` to
    `{}` -- `absent` red; put the raw value in the refusal -- red."""
    assert _run(tmp_path, cred) == (1, "", REFUSAL, "")


def _sent(headers, body):
    """A request's body, decoded as its `Content-Type` says; a form as its sorted pairs, repeated
    and empty fields included."""
    if headers.get("Content-Type") == "application/x-www-form-urlencoded":
        return sorted(
            urllib.parse.parse_qsl(body.decode(), keep_blank_values=True, strict_parsing=True)
        )
    return body and json.loads(body)


class _Cell:
    """One cell's runner: real `$GITHUB_ENV`, `$GITHUB_OUTPUT` and `$RUNNER_TEMP`, and the script
    with `_send` replaced by `answers`, each an `(status, body)` or an exception to raise."""

    def __init__(self, monkeypatch, tmp_path, capsys, sleeps):
        self.monkeypatch, self.capsys, self.sleeps = monkeypatch, capsys, sleeps
        self.env, self.out, self.temp = (tmp_path / n for n in ("env", "output", "temp"))
        self.env.touch()
        self.out.touch()
        self.temp.mkdir()
        arm = [name for name in os.environ if name.startswith("ARM_")]
        for name in (*COMPETING, *AZURE_COMPETING, *arm):
            monkeypatch.delenv(name, raising=False)
        for name, value in {
            "CRED": json.dumps({"provider": PROVIDER, "service_account": ACCOUNT}),
            "GITHUB_ENV": str(self.env),
            "GITHUB_OUTPUT": str(self.out),
            "RUNNER_TEMP": str(self.temp),
            "ACTIONS_ID_TOKEN_REQUEST_URL": REQUEST_URL,
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": BEARER,
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(subprocess, "Popen", self._no_child)
        self.script = load_script("cloud-credentials")

    @staticmethod
    def _no_child(*args, **kwargs):
        pytest.fail(f"the login started a child process: {args}")

    def written(self):
        """What the runner's files hold, and every path under `$RUNNER_TEMP`."""
        return self.env.read_text(), self.out.read_text(), sorted(self.temp.rglob("*"))

    def login(self, answers):
        """`(exit code, stdout, stderr)`. Each call must find nothing written since the start."""
        self.requests, answers, before = [], list(answers), self.written()

        def send(method, url, headers, body):
            assert self.written() == before
            self.requests.append((method, url, headers, _sent(headers, body)))
            answer = answers.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        self.monkeypatch.setattr(self.script, "_send", send)
        code = 0
        try:
            run_annotated(self.script.main)
        except SystemExit as exc:
            code = exc.code
        assert not answers
        return code, *self.capsys.readouterr()


@pytest.fixture
def cell(monkeypatch, tmp_path, capsys, sleeps):
    return _Cell(monkeypatch, tmp_path, capsys, sleeps)


@pytest.fixture
def azure(cell):
    """`cell` with an Azure identity."""
    cell.monkeypatch.setenv("CRED", json.dumps(AZURE_CRED))
    return cell


def test_a_login_makes_three_requests_and_exports_one_credential_file(cell):
    """Mutations: export before the impersonation call, or write the file before it --
    `_Cell.login`'s check at each call red; put the `https:` audience in the file; create it 0644;
    print the exchange response; write a step output -- red."""
    assert cell.login(ANSWERS) == (0, "", "")
    assert cell.requests == REQUESTS
    assert cell.sleeps == []
    directory, path = sorted(cell.temp.rglob("*"))
    assert json.loads(path.read_text()) == CREDENTIAL_FILE
    assert path.parent == directory
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert cell.env.read_text() == (
        f"GOOGLE_APPLICATION_CREDENTIALS<<SHIPMATE_EOF\n{path}\nSHIPMATE_EOF\n"
    )
    assert cell.out.read_text() == ""


def test_a_second_login_leaves_the_first_file_unchanged(cell):
    """A self-hosted runner may keep `$RUNNER_TEMP` between the runs of one cell.

    Mutation: write to a fixed directory under `$RUNNER_TEMP`."""
    cell.login(ANSWERS)
    first = next(cell.temp.glob("*/*"))
    kept = first.read_bytes(), first.stat().st_mtime_ns, first.stat().st_ino
    cell.monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "another")
    assert cell.login(ANSWERS)[0] == 0
    assert (first.read_bytes(), first.stat().st_mtime_ns, first.stat().st_ino) == kept
    assert len(list(cell.temp.iterdir())) == 2
    second = next(p for p in cell.temp.glob("*/*") if p != first)
    assert cell.env.read_text().splitlines()[-2] == str(second)


def _google(status, message, name="INVALID_ARGUMENT"):
    return status, json.dumps({"error": {"code": status, "message": message, "status": name}})


GITHUB_FAILED = "::error::GitHub issued no identity token for the Google Cloud login: {}\n"
EXCHANGE_FAILED = (
    "::error::Google Cloud did not exchange this job's GitHub token at the provider "
    f"{PROVIDER}, subject {SUB}: {{}}\n"
)
IMPERSONATE_FAILED = (
    f"::error::Google Cloud issued no access token for the service account {ACCOUNT}: {{}}\n"
)
BINDING_HINT = (
    "%0AIf that is the right service account for this job and the binding is missing, grant "
    "roles/iam.workloadIdentityUser on that service account to "
    "principal://iam.googleapis.com/projects/123456789/locations/global/workloadIdentityPools/"
    f"github-pool/subject/{SUB}. A new binding can take minutes to work. Never bind an apply "
    "account to an <env>-plan environment."
)
REFUSED_CONNECTION = urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


@pytest.mark.parametrize(
    ("answers", "stderr", "slept"),
    [
        ([(401, "no")], GITHUB_FAILED.format("HTTP 401"), []),
        (
            [REFUSED_CONNECTION] * 3,
            GITHUB_FAILED.format("network error: [Errno 111] Connection refused"),
            [2, 5],
        ),
        (
            [ValueError(f"Invalid header value b'Bearer {BEARER}'")] * 3,
            GITHUB_FAILED.format("network error: ValueError"),
            [2, 5],
        ),
        (
            [GITHUB_OK, (400, '{"error": "invalid_target", "error_description": "No such pool."}')],
            EXCHANGE_FAILED.format("HTTP 400: No such pool."),
            [],
        ),
        (
            [GITHUB_OK, *[http.client.IncompleteRead(FEDERATED.encode())] * 3],
            EXCHANGE_FAILED.format("network error: IncompleteRead"),
            [2, 5],
        ),
        (
            [GITHUB_OK, EXCHANGE_OK, _google(403, "Denied.", "PERMISSION_DENIED")],
            IMPERSONATE_FAILED.format(f"HTTP 403: Denied.{BINDING_HINT}"),
            [],
        ),
        (
            [GITHUB_OK, EXCHANGE_OK, _google(403, "API disabled.", "FAILED_PRECONDITION")],
            IMPERSONATE_FAILED.format("HTTP 403: API disabled."),
            [],
        ),
        (
            [GITHUB_OK, EXCHANGE_OK, _google(404, "Not found.", "PERMISSION_DENIED")],
            IMPERSONATE_FAILED.format("HTTP 404: Not found."),
            [],
        ),
        (
            [GITHUB_OK, EXCHANGE_OK, *[_google(503, "Try later.")] * 3],
            IMPERSONATE_FAILED.format("HTTP 503: Try later."),
            [2, 5],
        ),
        (
            [GITHUB_OK, EXCHANGE_OK, (403, '{"error": "no"}')],
            IMPERSONATE_FAILED.format("HTTP 403"),
            [],
        ),
        ([GITHUB_OK, (302, "")], EXCHANGE_FAILED.format("HTTP 302"), []),
        ([GITHUB_OK, (400, "<html>")], EXCHANGE_FAILED.format("HTTP 400"), []),
        ([GITHUB_OK, (400, '{"error": {"message": 1}}')], EXCHANGE_FAILED.format("HTTP 400"), []),
    ],
    ids=[
        "github-status",
        "github-network",
        "github-invalid-header",
        "exchange-status",
        "exchange-cut-short",
        "impersonate-no-binding",
        "impersonate-other-403",
        "impersonate-404",
        "impersonate-503",
        "impersonate-error-not-an-object",
        "redirect",
        "not-json",
        "message-not-text",
    ],
)
def test_a_failed_login_says_why_and_leaves_nothing_behind(cell, answers, stderr, slept):
    """Mutations: print a transport exception whole; print the binding hint on every 403, or on
    every `PERMISSION_DENIED`; read the status of an `error` that is no object; retry a 403; stop
    retrying a 503 -- red."""
    assert cell.login(answers) == (1, "", stderr)
    assert cell.sleeps == slept
    assert cell.written() == ("", "", [])


@pytest.mark.parametrize("transient", [REFUSED_CONNECTION, (429, ""), (500, ""), (599, "")])
def test_a_transient_failure_is_retried(cell, transient):
    """Mutation: drop 429, the 5xx or the network error from what `_attempt` calls transient."""
    answers = [transient, transient, GITHUB_OK, transient, EXCHANGE_OK, IMPERSONATE_OK]
    assert cell.login(answers) == (0, "", "")
    assert cell.sleeps == [2, 5, 2]


#: Bodies of a 200 that hold no usable token in the field `%s`.
NO_TOKEN = [
    "{}",
    '{"%s": null}',
    '{"%s": ""}',
    '{"%s": 7}',
    '{"%s": ["x"]}',
    '{"%s": "SPLIT\\ncanary"}',
    '{"%s": "SPLIT\\n"}',
    '{"%s": "SPLIT canary"}',
    '{"%s": "SPLIT\xe9"}',
    "[]",
    "SPLIT",
]


@pytest.mark.parametrize("body", NO_TOKEN)
@pytest.mark.parametrize(
    ("step", "field", "message"),
    [
        (0, "value", GITHUB_FAILED),
        (1, "access_token", EXCHANGE_FAILED),
        (2, "accessToken", IMPERSONATE_FAILED),
    ],
    ids=["github", "exchange", "impersonate"],
)
def test_a_200_without_a_usable_token_fails(cell, step, field, message, body):
    """Mutations: accept `null`, `""` or a number as a token in one of the three calls; match a
    token with `match` instead of `fullmatch`."""
    answers = [*ANSWERS[:step], (200, body.replace("%s", field))]
    assert cell.login(answers) == (1, "", message.format("HTTP 200 without a token"))
    assert cell.written() == ("", "", [])


@pytest.mark.parametrize("payload", [b"\xff", b"[]", b'{"sub": 1}', b"{", b'{"sub": ""}'])
def test_an_undecodable_subject_reads_unknown(cell, payload):
    """Mutation: let one of `_claim`'s errors escape."""
    answers = [(200, json.dumps({"value": _jwt(payload)})), (400, "")]
    assert cell.login(answers) == (
        1,
        "",
        EXCHANGE_FAILED.replace(SUB, "unknown").format("HTTP 400"),
    )


def test_a_token_without_a_payload_reads_unknown(cell):
    """Mutation: drop `LookupError` from `_claim`'s handler."""
    answers = [(200, '{"value": "opaque"}'), (400, "")]
    assert cell.login(answers)[2] == EXCHANGE_FAILED.replace(SUB, "unknown").format("HTTP 400")


@pytest.mark.parametrize(
    ("held", "message"),
    [
        ([BEARER], GITHUB_FAILED),
        ([BEARER, JWT], EXCHANGE_FAILED),
        ([BEARER, JWT, FEDERATED], IMPERSONATE_FAILED),
    ],
    ids=["github", "exchange", "impersonate"],
)
def test_a_token_in_an_answer_is_replaced_before_the_text_is_cut(cell, held, message):
    """Each answer echoes every token the script holds at that call. The last one crosses
    character 300 of the raw text, so a cut first leaves its head.

    Mutations: cut the text before replacing the tokens; hold no token at the GitHub call, or
    only the bearer at one of the other two."""
    echo = " ".join(held) + " "
    text = echo + "x" * (295 - len(echo)) + held[-1] + "y" * 300
    shown = ("*** " * len(held) + "x" * (295 - len(echo)) + "***" + "y" * 300)[:300]
    answers = [*ANSWERS[: len(held) - 1], _google(400, text)]
    assert cell.login(answers) == (1, "", message.format(f"HTTP 400: {shown}"))


def test_no_answer_starts_a_workflow_command(cell):
    """Mutations: print the message without `one_line`; print it without `print_annotated`."""
    text = f"a\n::add-mask::b\r::error::c{chr(0x2028)}::stop-commands::d %0A::notice::e"
    assert cell.login([GITHUB_OK, _google(400, text)])[2] == EXCHANGE_FAILED.format(
        "HTTP 400: a | ::add-mask::b | ::error::c | ::stop-commands::d %250A::notice::e"
    )


def test_only_the_bearer_reaches_a_file(cell, tmp_path):
    """Each token holds its own canary, and `_Cell` fails on a child process.

    Mutations: print the exchange response; add the access token to the credential file."""
    assert cell.login(ANSWERS) == (0, "", "")
    files = {p: p.read_text() for p in tmp_path.rglob("*") if p.is_file()}
    held = {
        canary: [p.parent.parent for p, text in files.items() if canary in text]
        for canary in ("canary-1", "canary-2", "canary-3", "canary-4")
    }
    assert held == {"canary-1": [cell.temp], "canary-2": [], "canary-3": [], "canary-4": []}


COMPETING_REFUSAL = (
    "::error::this runner's environment sets {}. The Google Cloud provider or the gcs backend "
    "would use that in place of the credential the environment table resolves. Unset it on the "
    "runner. See CONTRACT.md §Cloud credentials.\n"
)


def test_every_competing_variable_is_named_in_one_refusal(cell):
    """Whole tuple against a hand-written one. Mutation: drop one name."""
    assert cell.script._COMPETING == COMPETING
    for name in COMPETING:
        cell.monkeypatch.setenv(name, "s3cr3t")
    assert cell.login([]) == (1, "", COMPETING_REFUSAL.format(", ".join(COMPETING)))
    assert cell.written() == ("", "", [])


def test_only_a_competing_variable_with_a_value_refuses(cell):
    """Mutation: refuse a name that is set and empty."""
    cell.monkeypatch.setenv("GOOGLE_CREDENTIALS", "")
    assert cell.login(ANSWERS)[0] == 0
    cell.monkeypatch.setenv("STORAGE_EMULATOR_HOST", "localhost:9000")
    assert cell.login([]) == (1, "", COMPETING_REFUSAL.format("STORAGE_EMULATOR_HOST"))


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ACTIONS_ID_TOKEN_REQUEST_URL", ""),
        ("ACTIONS_ID_TOKEN_REQUEST_URL", None),
        ("ACTIONS_ID_TOKEN_REQUEST_TOKEN", ""),
        ("ACTIONS_ID_TOKEN_REQUEST_TOKEN", None),
        ("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "BEARER\ncanary"),
    ],
)
@pytest.mark.parametrize(
    ("cred", "cloud"),
    [({"provider": PROVIDER, "service_account": ACCOUNT}, "Google Cloud"), (AZURE_CRED, "Azure")],
    ids=["google", "azure"],
)
def test_a_job_without_a_token_request_names_the_permission(cell, cred, cloud, name, value):
    """Mutations: check only one of the two; send a bearer that holds a newline."""
    cell.monkeypatch.setenv("CRED", json.dumps(cred))
    if value is None:
        cell.monkeypatch.delenv(name)
    else:
        cell.monkeypatch.setenv(name, value)
    assert cell.login([]) == (
        1,
        "",
        (
            "::error::this job cannot request a GitHub identity token, so it cannot log in to "
            f"{cloud}. Grant id-token: write to the job that calls shipmate.\n"
        ),
    )
    assert cell.written() == ("", "", [])


def _disk_full(path, *args, **kwargs):
    pathlib.Path(path).write_text("{")
    raise OSError(errno.ENOSPC, "No space left on device", str(path))


@pytest.mark.parametrize("fails", ["credential-file", "github-env"])
def test_a_failed_write_leaves_no_credential_file(cell, fails):
    """The file holds a bearer. Mutation: leave the directory behind when a write fails."""
    if fails == "credential-file":
        cell.monkeypatch.setattr(cell.script, "open", _disk_full, raising=False)
        cause = "No space left on device"
    else:
        cell.monkeypatch.setenv("GITHUB_ENV", str(cell.temp.parent))
        cause = "Is a directory"
    assert cell.login(ANSWERS) == (
        1,
        "",
        f"::error::the Google Cloud credential file could not be written and exported: {cause}\n",
    )
    assert cell.written() == ("", "", [])


def test_an_azure_login_makes_two_requests_and_exports_six_variables(azure):
    """Mutations: export before the exchange -- `_Cell.login`'s check at each call red; drop
    `ARM_USE_AZUREAD`; send JSON; send a second `client_id` first; send an empty extra field; swap
    the client and tenant ids; write a step output or a file -- red."""
    assert azure.login(AZURE_ANSWERS) == (0, "", "")
    assert azure.requests == AZURE_REQUESTS
    assert azure.sleeps == []
    assert azure.written() == (AZURE_EXPORTS, "", [])


def _entra(status, description, *codes):
    answer = {"error": "invalid_client", "error_description": description, "error_codes": codes}
    return status, json.dumps(answer)


AZURE_GITHUB_FAILED = "::error::GitHub issued no identity token for the Azure login: {}\n"
AZURE_EXCHANGE_FAILED = (
    "::error::Azure issued no access token for the client 33333333-3333-3333-3333-333333333333, "
    f"subject {SUB}: {{}}\n"
)
CREDENTIAL_HINT = (
    "%0AIf that is the right client for this job, give it a federated credential with issuer {}, "
    f"subject {SUB} and audience api://AzureADTokenExchange. A new one can take minutes to work. "
    "Never give an apply client the subject of an <env>-plan environment."
)
DEFAULT_HINT = CREDENTIAL_HINT.format("https://token.actions.githubusercontent.com")


@pytest.mark.parametrize(
    ("answers", "stderr", "slept"),
    [
        ([(401, "no")], AZURE_GITHUB_FAILED.format("HTTP 401"), []),
        (
            [REFUSED_CONNECTION] * 3,
            AZURE_GITHUB_FAILED.format("network error: [Errno 111] Connection refused"),
            [2, 5],
        ),
        (
            [AZURE_GITHUB_OK, _entra(401, "AADSTS700213: No match.\r\nTrace ID: 1", 700213)],
            AZURE_EXCHANGE_FAILED.format(
                f"HTTP 401: AADSTS700213: No match. | Trace ID: 1{DEFAULT_HINT}"
            ),
            [],
        ),
        (
            [AZURE_GITHUB_OK, _entra(401, "AADSTS700211: No issuer.", 700211)],
            AZURE_EXCHANGE_FAILED.format(f"HTTP 401: AADSTS700211: No issuer.{DEFAULT_HINT}"),
            [],
        ),
        (
            [AZURE_GITHUB_OK, _entra(401, "AADSTS700212: No audience.", 700212)],
            AZURE_EXCHANGE_FAILED.format(f"HTTP 401: AADSTS700212: No audience.{DEFAULT_HINT}"),
            [],
        ),
        (
            [AZURE_GITHUB_OK, _entra(401, "AADSTS70025: None configured.", 70025)],
            AZURE_EXCHANGE_FAILED.format(f"HTTP 401: AADSTS70025: None configured.{DEFAULT_HINT}"),
            [],
        ),
        (
            [AZURE_GITHUB_OK, _entra(400, "AADSTS700016: No such client.", 700016)],
            AZURE_EXCHANGE_FAILED.format("HTTP 400: AADSTS700016: No such client."),
            [],
        ),
        (
            [AZURE_GITHUB_OK, (401, '{"error": "invalid_client", "error_codes": 700213}')],
            AZURE_EXCHANGE_FAILED.format("HTTP 401"),
            [],
        ),
        (
            [AZURE_GITHUB_OK, *[_entra(503, "Try later.", 90033)] * 3],
            AZURE_EXCHANGE_FAILED.format("HTTP 503: Try later."),
            [2, 5],
        ),
        ([AZURE_GITHUB_OK, (302, "")], AZURE_EXCHANGE_FAILED.format("HTTP 302"), []),
        ([AZURE_GITHUB_OK, (400, "<html>")], AZURE_EXCHANGE_FAILED.format("HTTP 400"), []),
    ],
    ids=[
        "github-status",
        "github-network",
        "no-subject-matches",
        "no-issuer-matches",
        "no-audience-matches",
        "no-credential-configured",
        "another-code",
        "codes-not-a-list",
        "exchange-503",
        "redirect",
        "not-json",
    ],
)
def test_a_failed_azure_login_says_why_and_exports_nothing(azure, answers, stderr, slept):
    """Mutations: hint on every refusal; drop one of the four codes; look a code up in an
    `error_codes` that is no list -- red."""
    assert azure.login(answers) == (1, "", stderr)
    assert azure.sleeps == slept
    assert azure.written() == ("", "", [])


@pytest.mark.parametrize(
    ("claims", "issuer"),
    [
        (
            {"iss": "https://token.actions.githubusercontent.com/acme"},
            "https://token.actions.githubusercontent.com/acme",
        ),
        ({}, "unknown"),
        ({"iss": 1}, "unknown"),
        ({"iss": "https://a.example\n::error::b"}, "https://a.example | ::error::b"),
    ],
    ids=["enterprise", "absent", "not-text", "two-lines"],
)
def test_the_hint_names_the_issuer_of_the_token(azure, claims, issuer):
    """Mutation: write the default issuer into the hint."""
    github = (200, json.dumps({"value": _jwt({"sub": SUB, **claims})}))
    hint = CREDENTIAL_HINT.format(issuer)
    assert azure.login([github, _entra(401, "No.", 700213)]) == (
        1,
        "",
        AZURE_EXCHANGE_FAILED.format(f"HTTP 401: No.{hint}"),
    )


@pytest.mark.parametrize("body", NO_TOKEN)
@pytest.mark.parametrize(
    ("step", "field", "message"),
    [(0, "value", AZURE_GITHUB_FAILED), (1, "access_token", AZURE_EXCHANGE_FAILED)],
    ids=["github", "exchange"],
)
def test_an_azure_200_without_a_usable_token_fails(azure, step, field, message, body):
    """Mutation: accept `null`, `""` or a number as a token."""
    answers = [*AZURE_ANSWERS[:step], (200, body.replace("%s", field))]
    assert azure.login(answers) == (1, "", message.format("HTTP 200 without a token"))
    assert azure.written() == ("", "", [])


@pytest.mark.parametrize(
    ("held", "message"),
    [([BEARER], AZURE_GITHUB_FAILED), ([BEARER, AZURE_JWT], AZURE_EXCHANGE_FAILED)],
    ids=["github", "exchange"],
)
def test_a_token_in_an_azure_answer_is_replaced_before_the_text_is_cut(azure, held, message):
    """The answer echoes every token held at that call, the last one across character 300.

    Mutations: cut the text before replacing the tokens; hold only the bearer at the exchange;
    print Azure's answer."""
    echo = " ".join(held) + " "
    text = echo + "x" * (295 - len(echo)) + held[-1] + "y" * 300
    shown = ("*** " * len(held) + "x" * (295 - len(echo)) + "***" + "y" * 300)[:300]
    answers = [*AZURE_ANSWERS[: len(held) - 1], _entra(400, text, 700016)]
    assert azure.login(answers) == (1, "", message.format(f"HTTP 400: {shown}"))
    assert azure.written() == ("", "", [])


def test_no_token_of_an_azure_login_reaches_a_file(azure, tmp_path):
    """Mutation: export the access token or the job's bearer."""
    assert azure.login(AZURE_ANSWERS) == (0, "", "")
    files = [p.read_text() for p in tmp_path.rglob("*") if p.is_file()]
    assert files
    assert [text for text in files if "canary" in text] == []


AZURE_COMPETING_REFUSAL = (
    "::error::this runner's environment sets {}. Azure settings on the runner can replace the "
    "identity the environment table resolves or change the backend's configuration. Unset them on "
    "the runner. See CONTRACT.md §Cloud credentials.\n"
)


@pytest.mark.parametrize(
    "names",
    [AZURE_COMPETING, *((name,) for name in AZURE_COMPETING)],
    ids=["all", *AZURE_COMPETING],
)
def test_azure_settings_on_the_runner_are_named_in_one_refusal(azure, names):
    """Mutations: look the names up in a list without the prefix; drop one of the two full names;
    print a value."""
    for name in names:
        azure.monkeypatch.setenv(name, "s3cr3t")
    assert azure.login([]) == (1, "", AZURE_COMPETING_REFUSAL.format(", ".join(names)))
    assert azure.written() == ("", "", [])


def test_a_hosted_runners_azure_settings_and_an_empty_one_pass(azure):
    """GitHub's runner images set `AZURE_EXTENSION_DIR`.

    Mutations: refuse the `AZURE_` prefix; refuse a name that is set and empty."""
    azure.monkeypatch.setenv("AZURE_EXTENSION_DIR", "/opt/az/azcliextensions")
    azure.monkeypatch.setenv("ARM_CLIENT_SECRET", "")
    assert azure.login(AZURE_ANSWERS) == (0, "", "")


def test_a_failed_azure_export_says_why(azure):
    """Mutation: let the `OSError` escape."""
    azure.monkeypatch.setenv("GITHUB_ENV", str(azure.temp.parent))
    assert azure.login(AZURE_ANSWERS) == (
        1,
        "",
        "::error::the Azure settings could not be exported: Is a directory\n",
    )


class _Server(http.server.BaseHTTPRequestHandler):
    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.server.seen.append(
            (self.command, self.path, self.headers["Authorization"], self.rfile.read(length))
        )
        status, body, location, unsent = self.server.answer
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Length", str(len(body) + unsent))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer

    def log_message(self, *args):
        pass


@pytest.fixture
def serve(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    servers = []

    def start(status, body=b"", location=None, unsent=0):
        server = http.server.HTTPServer(("127.0.0.1", 0), _Server)
        server.answer, server.seen = (status, body, location, unsent), []
        poll = {"poll_interval": 0.01}
        threading.Thread(target=server.serve_forever, kwargs=poll, daemon=True).start()
        servers.append(server)
        return server, f"http://127.0.0.1:{server.server_port}/x"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_real_transport(serve, sleeps, capsys):
    """Mutations: follow redirects -- the second server sees a request; drop the body of an error
    status; retry a 403; stop retrying a 503; print the headers or the body in `_send` -- red."""
    script = load_script("cloud-credentials")
    header = {"Authorization": f"Bearer {BEARER}"}
    body = JWT.encode()
    other, other_url = serve(200, b'{"value": "stolen"}')
    for status in (301, 302, 303, 307, 308):
        first, url = serve(status, location=other_url)
        assert script._attempt("GET", url, header, None) == (status, "")
        assert first.seen == [("GET", "/x", header["Authorization"], b"")]
    assert other.seen == []

    denied, url = serve(403, b'{"error": "no"}')
    assert script._attempt("POST", url, header, body) == (403, '{"error": "no"}')
    assert denied.seen == [("POST", "/x", header["Authorization"], body)]
    assert sleeps == []

    down, url = serve(503, b"later")
    assert script._attempt("POST", url, header, body) == (503, "later")
    assert down.seen == [("POST", "/x", header["Authorization"], body)] * 3
    assert sleeps == [2, 5]
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("status", "cause", "requests"),
    [(403, "HTTP 403", 1), (200, "network error: IncompleteRead", 3)],
)
def test_an_answer_whose_body_is_cut(cell, serve, status, cause, requests):
    """An error keeps its status, so a cut 403 fails at once. A cut 200 may have held a token, so
    it is retried.

    Mutations: let the read of an error body raise; answer a cut 200 with its status."""
    server, url = serve(status, b'{"error": "no', unsent=9)
    cell.monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", url)
    with pytest.raises(SystemExit) as exit_:
        run_annotated(cell.script.main)
    assert (exit_.value.code, *cell.capsys.readouterr()) == (1, "", GITHUB_FAILED.format(cause))
    assert len(server.seen) == requests
    assert cell.written() == ("", "", [])


def test_a_server_that_never_answers_times_out(monkeypatch, sleeps, capsys):
    """The listener closes after five seconds, so a call without a timeout ends with another error
    instead of hanging.

    Mutations: drop `timeout=` from `_send`; set `_CALL_TIMEOUT` to None."""
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    script = load_script("cloud-credentials")
    assert script._CALL_TIMEOUT == 30
    monkeypatch.setattr(script, "_CALL_TIMEOUT", 0.05)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        closer = threading.Timer(5, silent.close)
        closer.start()
        url = f"http://127.0.0.1:{silent.getsockname()[1]}/x"
        header = {"Authorization": f"Bearer {BEARER}"}
        assert script._attempt("POST", url, header, JWT.encode()) == (None, "TimeoutError")
        closer.cancel()
    assert sleeps == [2, 5]
    assert capsys.readouterr() == ("", "")
