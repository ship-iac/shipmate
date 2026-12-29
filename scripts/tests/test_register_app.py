import email.message
import http.client
import http.server
import io
import socket
import stat
import subprocess
import sys
import threading
import urllib.error

import pytest
from _loader import load_script

ra = load_script("register-app")


def _stub_run(monkeypatch):
    """Record every `gh` argv and every conversion (as `("convert", code)`); answer the
    conversion with a fixed App."""
    calls = []

    def fake_run(args, secrets=(), stdin=None):
        calls.append(args)
        return ""

    def fake_convert(code):
        calls.append(("convert", code))
        return {"id": 42, "pem": "PRIVATE_KEY", "slug": "shipmate-acme", "owner": {"login": "Org"}}

    monkeypatch.setattr(ra, "_run", fake_run)
    monkeypatch.setattr(ra, "_convert", fake_convert)
    return calls


def test_main_writes_the_key_to_a_file_and_creates_no_repository_secret(monkeypatch, tmp_path):
    # The whole command list, not a scan: a `gh secret set` restored anywhere in the file puts
    # the App key in a repository secret, readable by any workflow on any branch, which is the
    # placement docs/github-app.md §5 exists to avoid.
    out = tmp_path / "key.pem"
    calls = _stub_run(monkeypatch)

    ra.main(["--name", "shipmate-acme", "--repo", "org/repo", "--out", str(out), "--code", "c123"])

    assert calls == [
        ("convert", "c123"),
        ["gh", "variable", "set", "SHIPMATE_APP_ID", "--repo", "org/repo", "--body", "42"],
    ]
    assert out.read_text(encoding="utf-8") == "PRIVATE_KEY"
    if sys.platform != "win32":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_main_refuses_an_out_path_that_already_exists(monkeypatch, tmp_path):
    # POSIX applies the mode only on creation, so writing into a file left by an earlier
    # bootstrap would inherit its 0644. The refusal comes before the conversion call: refusing
    # after it costs an App key nothing can mint again.
    out = tmp_path / "key.pem"
    out.write_text("AN EARLIER KEY", encoding="utf-8")
    calls = _stub_run(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        ra.main(
            ["--name", "shipmate-acme", "--repo", "org/repo", "--out", str(out), "--code", "c123"]
        )

    assert str(out) in str(exc.value)
    assert out.read_text(encoding="utf-8") == "AN EARLIER KEY"
    assert calls == []


def test_main_refuses_an_out_path_whose_directory_does_not_exist(monkeypatch, tmp_path):
    # os.open raises here too, but only after the App exists, and then the PEM is in process
    # memory alone. Refuse while refusing is still free.
    out = tmp_path / "nope" / "key.pem"
    calls = _stub_run(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        ra.main(
            ["--name", "shipmate-acme", "--repo", "org/repo", "--out", str(out), "--code", "c123"]
        )

    assert str(out) in str(exc.value)
    assert calls == []


def test_the_app_id_is_printed_before_the_key_is_written(monkeypatch, tmp_path, capsys):
    # A refusal from _write_key leaves an App that exists on GitHub, and without the id the
    # operator cannot even find it to generate a replacement key.
    _stub_run(monkeypatch)
    monkeypatch.setattr(ra, "_write_key", lambda path, pem: (_ for _ in ()).throw(SystemExit("no")))

    with pytest.raises(SystemExit):
        ra.main(
            [
                "--name",
                "shipmate-acme",
                "--repo",
                "org/repo",
                "--out",
                str(tmp_path / "key.pem"),
                "--code",
                "c123",
            ]
        )

    assert "App created: id=42 slug=shipmate-acme" in capsys.readouterr().out


def test_an_app_created_under_another_account_is_refused_before_any_write(monkeypatch, tmp_path):
    """Mutation: delete the owner check in `main` -> red, no refusal. Mutation: drop both
    `.lower()` calls -> `test_main_writes_the_key_to_a_file_and_creates_no_repository_secret`
    red, since its fake App's owner `Org` matches `org/repo` only case-insensitively."""
    out = tmp_path / "key.pem"
    calls = _stub_run(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        ra.main(
            ["--name", "shipmate-acme", "--repo", "alice/repo", "--out", str(out), "--code", "c123"]
        )

    assert str(exc.value) == (
        "the App was created under Org, not alice, the owner of --repo; no key was written. "
        "Delete it in Org's App settings, then run again to register from alice's App "
        "settings, with the browser signed in as alice for a personal account or as an owner "
        "of the alice organization."
    )
    assert calls == [("convert", "c123")]
    assert not out.exists()


def test_an_app_whose_answer_names_no_owner_is_refused_before_any_write(monkeypatch, tmp_path):
    """Mutation: drop the no-owner branch -> red on the message, which names `` for the owner."""
    out = tmp_path / "key.pem"
    calls = _stub_run(monkeypatch)
    monkeypatch.setattr(
        ra, "_convert", lambda code: {"id": 42, "pem": "K", "slug": "shipmate-acme"}
    )

    with pytest.raises(SystemExit) as exc:
        ra.main(
            ["--name", "shipmate-acme", "--repo", "org/repo", "--out", str(out), "--code", "c123"]
        )

    assert str(exc.value) == (
        "GitHub's answer named no owner for App shipmate-acme; no key was written. Delete the "
        "App where it was registered (the organization or personal account whose App settings "
        "created it), then run again to "
        "register from org's App settings, with the browser signed in as org for a personal "
        "account or as an owner of the org organization."
    )
    assert calls == []
    assert not out.exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("--repo", "org/../../evil"),
        ("--repo", "org"),
        ("--name", "shipmate' onload='alert(1)"),
    ],
)
def test_main_refuses_an_operator_value_before_it_reaches_gh(monkeypatch, tmp_path, field, value):
    # --repo's owner half is interpolated into the registration URL, and both halves into
    # `gh variable set --repo`. --name is embedded in the local HTML form, where a quote escapes
    # the attribute holding it.
    calls = _stub_run(monkeypatch)
    argv = {
        "--name": "shipmate-acme",
        "--repo": "org/repo",
        "--out": str(tmp_path / "key.pem"),
        "--code": "c123",
        field: value,
    }

    with pytest.raises(SystemExit) as exc:
        ra.main([token for pair in argv.items() for token in pair])

    assert repr(value) in str(exc.value)
    assert calls == []


def test_main_refuses_an_owner_that_could_be_read_as_a_flag(monkeypatch, tmp_path):
    # `--repo`'s value is its own argv element in `gh variable set --repo <value>`, so one
    # starting with '-' is the shape a CLI reads as a flag; GitHub logins cannot start with '-'
    # either. Written in the `--repo=` form deliberately: argparse refuses the space-separated
    # form, so that shape never reaches the regex and would prove nothing about it.
    calls = _stub_run(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        ra.main(
            [
                "--name",
                "shipmate-acme",
                "--repo=-evil/repo",
                "--out",
                str(tmp_path / "key.pem"),
                "--code",
                "c123",
            ]
        )

    assert str(exc.value) == "--repo must be <owner>/<repo>: '-evil/repo'"
    assert calls == []


def test_main_refuses_a_manifest_code_that_would_retarget_the_api_path(monkeypatch, tmp_path):
    # The code lands in `app-manifests/<code>/conversions` and arrives over a loopback socket, so
    # a '/' in it points the conversion at another endpoint. The refusal must not echo it,
    # because it converts into a private key.
    calls = _stub_run(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        ra.main(
            [
                "--name",
                "shipmate-acme",
                "--repo",
                "org/repo",
                "--out",
                str(tmp_path / "key.pem"),
                "--code",
                "../../user/repo/keys",
            ]
        )

    assert str(exc.value) == ("the manifest code must be letters, digits, '_' or '-'; refusing it.")
    assert calls == []


def test_out_is_required(monkeypatch):
    # An optional --out defaults to writing the key nowhere, which is the same failure as writing
    # it to a secret: the key is minted and then unreachable.
    _stub_run(monkeypatch)

    with pytest.raises(SystemExit) as exc:
        ra.main(["--name", "shipmate-acme", "--repo", "org/repo", "--code", "c123"])

    assert exc.value.code == 2


def _get(server, path):
    handled = threading.Thread(target=server.handle_request, daemon=True)
    handled.start()
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    conn.request("GET", path)
    status = conn.getresponse().status
    conn.close()
    handled.join(5)
    return status


def test_the_listener_captures_the_code_and_refuses_a_request_without_one():
    """The capture is what keeps the single-use code off the clipboard. The browser asks for
    /favicon.ico on the same port, and answering that as a capture would end the wait with no
    code at all. A callback carrying a code but not this run's state is another App's
    registration, delivered by anything that can reach the port: converting it would write that
    App's key to --out and store its id as SHIPMATE_APP_ID."""
    ra._Handler.code = None
    ra._Handler.state = "this-runs-state"
    server = http.server.HTTPServer(("127.0.0.1", 0), ra._Handler)
    try:
        assert _get(server, "/favicon.ico") == 404
        assert ra._Handler.code is None
        assert _get(server, "/callback?code=forged&state=shipmate-setup") == 404
        assert ra._Handler.code is None
        assert _get(server, "/callback?code=abc123&state=this-runs-state") == 200
        assert ra._Handler.code == "abc123"
    finally:
        server.server_close()


def test_a_connection_that_sends_nothing_does_not_hold_the_listener():
    """A browser's speculative connection would otherwise block the redirect behind it.

    Mutation: drop `_Handler.timeout` -- the request never returns, and the join gives up."""
    server = http.server.HTTPServer(("127.0.0.1", 0), ra._Handler)
    with socket.create_connection(("127.0.0.1", server.server_port)):
        turn = threading.Thread(target=server.handle_request, daemon=True)
        turn.start()
        turn.join(10)
        alive = turn.is_alive()
    server.server_close()
    assert not alive


def _failing_gh(monkeypatch, stderr):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kw: subprocess.CompletedProcess(args, 1, b"", stderr.encode("utf-8")),
    )


def test_run_error_scrubs_the_secret_out_of_the_argv(monkeypatch, capsys):
    """The argv carries the App private key, and the key fails exactly when it has been
    minted but not yet stored, so the failure message must carry it scrubbed. Enforced only
    here, because the real failure needs a broken gh.

    Mutation: drop the `scrub(...)` around the argv in `_shipmate.run`'s message.
    """
    _failing_gh(monkeypatch, "gh: HTTP 403\n")

    with pytest.raises(SystemExit) as exc:
        ra._run(
            ["gh", "secret", "set", "SHIPMATE_APP_PRIVATE_KEY", "--body", "SECRET_PEM"],
            secrets=("SECRET_PEM",),
        )

    assert str(exc.value) == (
        "command failed (1): gh secret set SHIPMATE_APP_PRIVATE_KEY --body ***\ngh: HTTP 403"
    )
    assert capsys.readouterr() == ("", "")


def test_run_error_scrubs_secrets_out_of_ghs_own_stderr(monkeypatch, capsys):
    """gh can quote the value it was handed, so scrubbing the argv is not enough: anything the
    caller declares as a secret must be scrubbed from gh's message too, and the diagnosis itself
    survives.

    Mutation: drop the `scrub(...)` around the stderr in `_shipmate.run`'s message.
    """
    _failing_gh(monkeypatch, "gh: HTTP 403 (value SECRET_PEM rejected)\n")

    with pytest.raises(SystemExit) as exc:
        ra._run(
            ["gh", "secret", "set", "SHIPMATE_APP_PRIVATE_KEY"],
            secrets=("SECRET_PEM",),
            stdin="SECRET_PEM",
        )

    assert str(exc.value) == (
        "command failed (1): gh secret set SHIPMATE_APP_PRIVATE_KEY\n"
        "gh: HTTP 403 (value *** rejected)"
    )
    assert capsys.readouterr() == ("", "")


class _Answer:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


def test_convert_posts_the_quoted_code_to_the_conversions_endpoint(monkeypatch):
    """Mutation: drop `urllib.parse.quote` -> the URL carries the raw code; send GET -> red."""
    seen = []

    def fake_urlopen(req, timeout):
        seen.append((req.full_url, req.get_method(), timeout))
        return _Answer(b'{"id": 7, "pem": "K"}')

    monkeypatch.setattr(ra.urllib.request, "urlopen", fake_urlopen)
    assert ra._convert("a b") == {"id": 7, "pem": "K"}
    assert seen == [("https://api.github.com/app-manifests/a%20b/conversions", "POST", 30)]


def test_convert_sends_the_pinned_api_version(monkeypatch):
    """Mutation: keep `2022-11-28` in `_convert`'s headers."""
    seen = []

    def fake_urlopen(req, timeout):
        seen.append(req.headers)
        return _Answer(b"{}")

    monkeypatch.setattr(ra.urllib.request, "urlopen", fake_urlopen)
    ra._convert("c")
    assert seen == [{"Accept": "application/vnd.github+json", "X-github-api-version": "2026-03-10"}]


def test_convert_failure_scrubs_the_code_out_of_the_url_and_answer(monkeypatch):
    """Mutation: drop `scrub` -> the code appears in the refusal."""

    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(
            req.full_url,
            404,
            "Not Found",
            email.message.Message(),
            io.BytesIO(b'{"message": "code CODE123 not found"}'),
        )

    monkeypatch.setattr(ra.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(SystemExit) as exc:
        ra._convert("CODE123")
    assert str(exc.value) == (
        "converting the manifest code failed: HTTP 404 from "
        "https://api.github.com/app-manifests/***/conversions\n"
        '{"message": "code *** not found"}\n'
        "If the App was created anyway, this code is spent: delete the App in the owning "
        "organization's or account's settings and register again."
    )


@pytest.mark.parametrize(
    ("raised", "why"),
    [
        (TimeoutError("timed out"), "timed out"),
        (ValueError("Expecting value"), "Expecting value"),
        (ra.http.client.IncompleteRead(b"x"), "IncompleteRead(1 bytes read)"),
    ],
    ids=["read-timeout", "not-json", "truncated"],
)
def test_convert_refuses_a_read_or_decode_failure_after_the_post(monkeypatch, raised, why):
    """A failure after GitHub accepted the POST still refuses with the scrubbed URL and the
    spent-code remedy, never a traceback. Mutations: catch only `urllib.error.URLError` -> the
    timeout escapes; drop `http.client.HTTPException` from `_FAILURES` -> the truncated read
    escapes; restore "in the org's settings" -> every row red."""

    class _Failing(_Answer):
        def read(self):
            raise raised

    monkeypatch.setattr(ra.urllib.request, "urlopen", lambda req, timeout: _Failing(b""))
    with pytest.raises(SystemExit) as exc:
        ra._convert("CODE123")
    assert str(exc.value) == (
        f"converting the manifest code failed: {why} from "
        "https://api.github.com/app-manifests/***/conversions\n"
        "If the App was created anyway, this code is spent: delete the App in the owning "
        "organization's or account's settings and register again."
    )


def test_convert_refuses_when_reading_the_error_body_fails(monkeypatch):
    """Mutation: drop `ValueError` from the guarded body read -> the closed-file error escapes."""

    class _Closed(io.BytesIO):
        def read(self, size=-1):
            raise ValueError("I/O operation on closed file")

    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(
            req.full_url, 502, "Bad Gateway", email.message.Message(), _Closed()
        )

    monkeypatch.setattr(ra.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(SystemExit) as exc:
        ra._convert("CODE123")
    assert str(exc.value) == (
        "converting the manifest code failed: HTTP 502 from "
        "https://api.github.com/app-manifests/***/conversions\n"
        "If the App was created anyway, this code is spent: delete the App in the owning "
        "organization's or account's settings and register again."
    )


ORG_SETTINGS = "https://github.com/organizations/acme/settings/apps/new"
USER_SETTINGS = "https://github.com/settings/apps/new"


def _owner_type(monkeypatch, answer):
    """Record every `_run` argv; answer a `users/` read with `answer`."""
    calls = []

    def fake_run(args, secrets=(), stdin=None):
        calls.append(args)
        return answer if args[2].startswith("users/") else ""

    monkeypatch.setattr(ra, "_run", fake_run)
    return calls


@pytest.mark.parametrize(
    ("answer", "url"),
    [("Organization\n", ORG_SETTINGS), ("User\n", USER_SETTINGS)],
    ids=["organization", "user"],
)
def test_the_settings_url_follows_the_owner_type(monkeypatch, answer, url):
    """The newline is gh's own output. Mutations, each red: return the organization URL for
    every type (the user case); drop the `.strip()` (both cases)."""
    calls = _owner_type(monkeypatch, answer)
    assert ra._settings_url("acme") == url
    assert calls == [["gh", "api", "users/acme", "--jq", ".type"]]


@pytest.mark.parametrize(
    ("answer", "shown"),
    [("Bot\n", "'Bot'"), ("Enterprise\n", "'Enterprise'"), ("", "''")],
    ids=["bot", "enterprise", "empty"],
)
def test_an_unsupported_owner_type_is_refused(monkeypatch, answer, shown):
    """Synthetic answers. Mutation: fall back to the organization URL -> red."""
    _owner_type(monkeypatch, answer)
    with pytest.raises(SystemExit) as exc:
        ra._settings_url("acme")
    assert str(exc.value) == (
        f"the owner of --repo, acme, has account type {shown}, which the App manifest flow "
        "does not support. Register the App by hand in that account's settings "
        "(docs/github-app.md)."
    )


def _record(monkeypatch, calls, name):
    def record(*args):
        calls.append((name, *args))
        raise AssertionError(f"{name} reached")

    monkeypatch.setattr(ra, name, record)


def test_a_failed_owner_read_stops_before_the_browser(monkeypatch, tmp_path):
    """A synthetic gh failure on the `users/` read propagates unchanged, before the browser,
    the conversion, the key file and the variable. Mutation: catch the failure and fall back
    to the organization URL -> red."""
    out = tmp_path / "key.pem"
    calls = []
    failure = SystemExit("gh: Not Found (HTTP 404)")

    def fake_run(args, secrets=(), stdin=None):
        calls.append(args)
        if args[2].startswith("users/"):
            raise failure
        return ""

    monkeypatch.setattr(ra, "_run", fake_run)
    for name in ("_capture_code", "_convert", "_write_key"):
        _record(monkeypatch, calls, name)

    with pytest.raises(SystemExit) as exc:
        ra.main(["--name", "shipmate-acme", "--repo", "acme/repo", "--out", str(out)])

    assert exc.value is failure
    assert calls == [["gh", "api", "users/acme", "--jq", ".type"]]
    assert not out.exists()


def test_the_browser_form_posts_to_the_settings_url(monkeypatch):
    """Mutation: hard-code the organization action in `_capture_code`, ignoring
    `settings_url` -> red."""
    actions = []
    real_form = ra._manifest_form

    def record_form(name, manifest, action):
        actions.append(action)
        return real_form(name, manifest, action)

    monkeypatch.setattr(ra, "_manifest_form", record_form)
    monkeypatch.setattr(ra.webbrowser, "open", lambda url: None)
    monkeypatch.setattr(ra._Handler, "code", "c1")

    assert ra._capture_code("n", USER_SETTINGS) == "c1"
    assert actions == [f"https://github.com/settings/apps/new?state={ra._Handler.state}"]
    form = real_form("n", {"name": "n"}, "https://example.test/new?state=s")
    lines = form.splitlines()
    assert lines.count('<form id="f" action="https://example.test/new?state=s" method="post">') == 1
    assert sum(line.startswith("<form") for line in lines) == 1


def test_a_given_code_reads_no_owner_type(monkeypatch, tmp_path):
    """Mutation: call `_settings_url` unconditionally -> red on the unexpected lookup."""
    calls = _owner_type(monkeypatch, "Organization\n")
    monkeypatch.setattr(
        ra, "_convert", lambda code: {"id": 42, "pem": "K", "slug": "s", "owner": {"login": "acme"}}
    )

    ra.main(
        ["--name", "n", "--repo", "acme/repo", "--out", str(tmp_path / "k.pem"), "--code", "c1"]
    )

    assert [c for c in calls if c[2].startswith("users/")] == []
