import hashlib
import hmac
import os
import pathlib
import subprocess

import pytest
from _loader import load_script, step_by

pcx = load_script("plan-crypt")

PLAIN = b"PK\x03\x04SECRET_PLAN_BODY\nresource null_resource.x {}\n"
# The top-level keys, in order, of a plan OpenTofu v1.12.4 writes under an
# `encryption { plan { ... } }` block (pbkdf2 key provider, aes_gcm method); values shortened.
ENVELOPE = (
    b'{"meta":{"key_provider.pbkdf2.k":"e30="},"encrypted_data":"AAAA","encryption_version":"v0"}'
)
NON_ASCII = "korrekt hæst ✓"
UNSET = (
    "::error::SHIPMATE_ENCRYPTION_KEY is not set or is empty; it is required to encrypt and "
    "decrypt plan artifacts. Set the secret and forward it in shipmate.yml."
)
_RUNNER = (
    "Fix a self-hosted runner's openssl or disk, then comment the same apply command "
    "again (after an automatic apply, `shipmate apply`, which can also apply other environments' "
    "pending cells); on a hosted runner the new job "
    "clears a transient disk failure."
)
#: Hand-written, never read from the module.
_HEADER = b"shipmate-crypt-v1\n"
_OPENSSL_ARGV = [
    "openssl",
    "enc",
    "-aes-256-ctr",
    "-pbkdf2",
    "-iter",
    "1",
    "-md",
    "sha256",
    "-nosalt",
    "-pass",
    "env:SHIPMATE_CRYPT_KEY",
]


def _write(tmp_path, data=PLAIN):
    f = tmp_path / "stack.otplan"
    f.write_bytes(data)
    return f


def _encrypted(tmp_path, monkeypatch, data):
    monkeypatch.setenv("ENCRYPTION_KEY", NON_ASCII)
    f = _write(tmp_path, data)
    pcx.encrypt(str(f))
    return f


def _unauthenticated(path):
    return (
        f"::error::plan artifact `{path}` failed authentication: it was encrypted with another "
        "encryption key (a rotated one, or different values on <env>-plan and <env>-apply), or "
        "it is corrupt, truncated or altered. Nothing was applied. docs/troubleshooting.md "
        "section `plan artifact ... failed authentication` gives each remedy."
    )


def _runner_failure(path):
    return (
        f"::error::plan artifact `{path}` could not be decrypted: openssl or the disk failed "
        f"on the runner. Nothing was applied. {_RUNNER}"
    )


def _record_openssl(monkeypatch):
    """Replace openssl with a recorder that fails the test's expectation by being called."""
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        raise AssertionError("openssl ran")

    monkeypatch.setattr(pcx.subprocess, "run", fake_run)
    return calls


def _failing_openssl(monkeypatch, error):
    def fake_run(args, **kwargs):
        raise error

    monkeypatch.setattr(pcx.subprocess, "run", fake_run)


def test_encrypt_without_encryption_key_refuses(tmp_path, monkeypatch):
    """Mutations: make encrypt's empty-key branch `return` (the old no-op); add `and
    local state` to the refusal."""
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    f = _write(tmp_path)
    with pytest.raises(SystemExit) as exc:
        pcx.encrypt(str(f))
    assert exc.value.code == UNSET
    assert f.read_bytes() == PLAIN


@pytest.mark.parametrize("data", [PLAIN, b""])
def test_round_trip_with_a_non_ascii_encryption_key(tmp_path, monkeypatch, data):
    """Mutations: `decrypt=False` in `decrypt`'s openssl call, and the body is encrypted twice;
    `return` before `encrypt`'s `_replace`, and the file stays plaintext; `MIN_LEN` one higher,
    and an empty plaintext's file refuses."""
    f = _encrypted(tmp_path, monkeypatch, data)
    assert f.read_bytes() != data
    pcx.decrypt(str(f))
    assert f.read_bytes() == data
    assert sorted(p.name for p in tmp_path.iterdir()) == ["stack.otplan"]


def test_encrypt_writes_the_v1_header(tmp_path, monkeypatch):
    """Mutation: change one byte of `MAGIC`."""
    assert _encrypted(tmp_path, monkeypatch, PLAIN).read_bytes()[:18] == _HEADER


def test_two_encrypts_draw_different_salts(tmp_path, monkeypatch):
    """Mutation: `salt = bytes(SALT_LEN)` in encrypt."""
    first = _encrypted(tmp_path, monkeypatch, PLAIN).read_bytes()
    second = _encrypted(tmp_path, monkeypatch, PLAIN).read_bytes()
    assert first[18:34] != second[18:34]


def test_decrypt_accepts_a_captured_v1_plan(tmp_path, monkeypatch):
    """`fixtures/plan-crypt-v1.raw` is raw, written by OpenSSL 3.5.5 over the plaintext below:
    `ENCRYPTION_KEY='fixture key' python3 scripts/plan-crypt encrypt plan-crypt-v1.raw`.

    Mutations: `shipmate-crypt-v1 plans` as `_keys`' label; drop the four zero bytes from
    `_tag`'s input."""
    raw = pathlib.Path(__file__).parent / "fixtures" / "plan-crypt-v1.raw"
    monkeypatch.setenv("ENCRYPTION_KEY", "fixture key")
    f = _write(tmp_path, raw.read_bytes())
    pcx.decrypt(str(f))
    assert f.read_bytes() == b"SHIPMATE-FIXTURE\nresource null_resource.x {}\n"


def test_decrypt_accepts_a_hand_built_v1_file(tmp_path, monkeypatch):
    """The derivation is PBKDF2-HMAC-SHA256, 600,000 iterations, 32 bytes, over the file's salt,
    then the two labelled HMACs; the tag covers four zero bytes and the file. Every constant here
    is hand-written.

    Mutations: `ITERATIONS = 600001`; `"sha512"` in `_keys`' pbkdf2_hmac; `+ b"enx"` as the enc
    label; `+ b"max"` as the mac label; `bytes(8)` in `_tag`.
    """
    salt = bytes(range(16))
    master = hashlib.pbkdf2_hmac("sha256", NON_ASCII.encode("utf-8"), salt, 600000)
    label = b"shipmate-crypt-v1 plan "
    enc_key = hmac.new(master, label + b"enc", "sha256").digest()
    mac_key = hmac.new(master, label + b"mac", "sha256").digest()
    body = subprocess.run(
        [*_OPENSSL_ARGV[:-1], "env:HAND_BUILT_KEY"],
        input=PLAIN,
        stdout=subprocess.PIPE,
        env={**os.environ, "HAND_BUILT_KEY": enc_key.hex()},
        check=True,
    ).stdout
    head = b"shipmate-crypt-v1\n" + salt + body
    f = _write(tmp_path, head + hmac.new(mac_key, bytes(4) + head, "sha256").digest())
    monkeypatch.setenv("ENCRYPTION_KEY", NON_ASCII)
    pcx.decrypt(str(f))
    assert f.read_bytes() == PLAIN


@pytest.mark.parametrize("offset", [21, 54, -1], ids=["salt", "body", "tag"])
def test_a_flipped_byte_fails_authentication_before_openssl(tmp_path, monkeypatch, offset):
    """Mutation: call `_openssl(body, enc_key, decrypt=True)` before the tag compare in
    `decrypt`."""
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    data = bytearray(f.read_bytes())
    data[offset] ^= 0x01
    f.write_bytes(data)
    calls = _record_openssl(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert (exc.value.code, calls) == (_unauthenticated(f), [])
    assert f.read_bytes() == data


def test_a_wrong_encryption_key_fails_authentication_and_keeps_the_ciphertext(
    tmp_path, monkeypatch
):
    """Mutation: drop the tag compare in `decrypt`, and openssl's garbage replaces the
    ciphertext."""
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    ciphertext = f.read_bytes()
    monkeypatch.setenv("ENCRYPTION_KEY", "wrong donkey")
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert exc.value.code == _unauthenticated(f)
    assert f.read_bytes() == ciphertext
    assert sorted(p.name for p in tmp_path.iterdir()) == ["stack.otplan"]


def test_the_openssl_key_reaches_only_the_child_environment(tmp_path, monkeypatch):
    """Mutations: `os.environ[KEY_VAR] = enc_key.hex()` in `_openssl`; `-pass pass:<key>` in
    place of `env:`."""
    monkeypatch.delenv("SHIPMATE_CRYPT_KEY", raising=False)
    seen = []
    real_run = subprocess.run

    def spy(args, **kwargs):
        seen.append((list(args), dict(kwargs.get("env") or os.environ)))
        return real_run(args, **kwargs)

    monkeypatch.setattr(pcx.subprocess, "run", spy)
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    pcx.decrypt(str(f))
    assert "SHIPMATE_CRYPT_KEY" not in os.environ
    assert len(seen) == 2
    for args, env in seen:
        key = env["SHIPMATE_CRYPT_KEY"]
        assert len(key) == 64
        assert not any(key in a for a in args)


@pytest.mark.parametrize("case", ["zip", "envelope", "salted"])
def test_a_file_without_the_v1_header_fails_authentication(tmp_path, monkeypatch, case):
    """Plaintext and foreign ciphertext refuse before openssl runs. Mutation: make both
    authentication checks in `decrypt` pass."""
    data = {
        "zip": PLAIN,
        "envelope": ENVELOPE,
        "salted": b"Salted__" + bytes(range(64)),
    }[case]
    f = _write(tmp_path, data)
    monkeypatch.setenv("ENCRYPTION_KEY", NON_ASCII)
    calls = _record_openssl(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert (exc.value.code, calls) == (_unauthenticated(f), [])
    assert f.read_bytes() == data


def _damaged(kind, whole):
    first = bytearray(whole)
    first[0] ^= 0x08  # `s` becomes `{`
    inner = bytearray(whole)
    inner[5] ^= 0x01
    return {
        "empty": b"",
        "cut-in-magic": whole[:11],
        "magic-byte": bytes(inner),
        "magic-brace": bytes(first),
        "cut-at-salt": whole[:18],
        "cut-in-salt": whole[:30],
        "cut-at-body": whole[:34],
        "cut-in-body": whole[:60],
        "one-below-minimum": whole[:65],
        "cut-tag-byte": whole[:-1],
    }[kind]


@pytest.mark.parametrize(
    "damage",
    [
        "empty",
        "cut-in-magic",
        "magic-byte",
        "magic-brace",
        "cut-at-salt",
        "cut-in-salt",
        "cut-at-body",
        "cut-in-body",
        "one-below-minimum",
        "cut-tag-byte",
    ],
)
def test_a_cut_or_damaged_v1_file_fails_authentication(tmp_path, monkeypatch, damage):
    """Anything that is not a whole, verified v1 file is an authentication failure.

    A file shorter than a v1 file with an empty body, or one without the v1 header, refuses
    before the key derivation. Only cut-tag-byte, whose header is intact and whose length is at
    least the minimum, derives a key; magic-byte and magic-brace keep the whole length and derive
    none.

    Mutations: drop
    `len(data) < MIN_LEN or` (reddens cut-at-salt, cut-in-salt, cut-at-body, cut-in-body and
    one-below-minimum); drop `or not data.startswith(MAGIC)` (reddens magic-byte and
    magic-brace).
    """
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    data = _damaged(damage, f.read_bytes())
    f.write_bytes(data)
    calls = _record_openssl(monkeypatch)
    derivations = 0
    real_pbkdf2 = hashlib.pbkdf2_hmac

    def pbkdf2(*args):
        nonlocal derivations
        derivations += 1
        return real_pbkdf2(*args)

    monkeypatch.setattr(pcx.hashlib, "pbkdf2_hmac", pbkdf2)
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert (exc.value.code, calls) == (_unauthenticated(f), [])
    assert derivations == (1 if damage == "cut-tag-byte" else 0)
    assert f.read_bytes() == data


def test_an_openssl_failure_after_a_good_tag_names_the_runner(tmp_path, monkeypatch):
    """Mutation: drop `_replace`'s `CalledProcessError` handler, and a traceback replaces the
    `::error::` line."""
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    ciphertext = f.read_bytes()
    _failing_openssl(monkeypatch, subprocess.CalledProcessError(1, ["openssl"]))
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert exc.value.code == _runner_failure(f)
    assert f.read_bytes() == ciphertext
    assert sorted(p.name for p in tmp_path.iterdir()) == ["stack.otplan"]


def test_a_missing_openssl_prints_an_error_not_a_traceback(tmp_path, monkeypatch):
    """Mutation: delete `_replace`'s `except OSError` clause, and FileNotFoundError escapes."""
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    _failing_openssl(monkeypatch, FileNotFoundError(2, "No such file or directory", "openssl"))
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert exc.value.code == (
        f"{_runner_failure(f)} Error: [Errno 2] No such file or directory: 'openssl'"
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == ["stack.otplan"]


def test_openssl_argv_is_exactly_this(tmp_path, monkeypatch):
    """OpenSSL's defaults equal some of these flags, so only the recorded argv pins them.

    Mutations: drop `-md sha256` from `_openssl`; `-iter 2`; move decrypt's `-d`.
    """
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        out = PLAIN if "-d" in args else bytes(b ^ 0x5A for b in kwargs["input"])
        return subprocess.CompletedProcess(args, 0, stdout=out)

    monkeypatch.setattr(pcx.subprocess, "run", fake_run)
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    pcx.decrypt(str(f))
    assert calls == [_OPENSSL_ARGV, [*_OPENSSL_ARGV[:2], "-d", *_OPENSSL_ARGV[2:]]]
    assert f.read_bytes() == PLAIN


def test_encrypt_openssl_failure_names_no_re_run(tmp_path, monkeypatch):
    """A plan cell re-plans; the message names the cause and points at troubleshooting only.

    Mutation: append the re-run sentence of decrypt's failure message.
    """
    monkeypatch.setenv("ENCRYPTION_KEY", NON_ASCII)
    _failing_openssl(monkeypatch, subprocess.CalledProcessError(1, ["openssl"]))
    f = _write(tmp_path)
    with pytest.raises(SystemExit) as exc:
        pcx.encrypt(str(f))
    assert exc.value.code == (
        f"::error::`{f}` could not be encrypted: openssl or the disk failed on the runner, so it "
        "was not uploaded. docs/troubleshooting.md section `... could not be encrypted: "
        "openssl or the disk failed on the runner` says what to do for a plan cell."
    )
    assert f.read_bytes() == PLAIN
    assert sorted(p.name for p in tmp_path.iterdir()) == ["stack.otplan"]


def test_a_temp_file_that_cannot_be_removed_is_named(tmp_path, monkeypatch, capsys):
    """A decrypt whose replace fails leaves the plaintext in `.crypt.tmp`; a failed removal must
    not go quiet.

    Mutation: swallow the `os.remove` failure in `_replace`'s `finally` without printing.
    """
    f = _encrypted(tmp_path, monkeypatch, PLAIN)

    def deny(*args):
        raise PermissionError(13, "Permission denied", args[0])

    monkeypatch.setattr(pcx.os, "replace", deny)
    monkeypatch.setattr(pcx.os, "remove", deny)
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert exc.value.code == (
        f"{_runner_failure(f)} Error: {PermissionError(13, 'Permission denied', f'{f}.crypt.tmp')}"
    )
    assert capsys.readouterr().out == (
        f"::error::could not remove the temporary file `{f}.crypt.tmp`; delete it, because after "
        "a decrypt it can hold the plaintext.\n"
    )


def test_decrypt_without_encryption_key_refuses(tmp_path, monkeypatch):
    """Mutation: delete `decrypt`'s `_require_encryption_key` call."""
    f = _encrypted(tmp_path, monkeypatch, PLAIN)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(f))
    assert exc.value.code == UNSET


def test_cli_require_without_encryption_key_refuses(monkeypatch):
    """Mutation: delete main's `require` branch, and it prints the usage error instead."""
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(SystemExit) as exc:
        pcx.main(["plan-crypt", "require"])
    assert exc.value.code == UNSET


def test_cli_require_with_an_empty_encryption_key_refuses(monkeypatch):
    """A secret that resolves empty at the caller arrives set to ''. Mutation: make
    `_require_encryption_key` test `ENV_VAR not in os.environ`."""
    monkeypatch.setenv("ENCRYPTION_KEY", "")
    with pytest.raises(SystemExit) as exc:
        pcx.main(["plan-crypt", "require"])
    assert exc.value.code == UNSET


def test_cli_require_with_encryption_key_passes(monkeypatch):
    """Mutation: `if _encryption_key():` in `_require_encryption_key`, refusing every caller."""
    monkeypatch.setenv("ENCRYPTION_KEY", NON_ASCII)
    assert pcx.main(["plan-crypt", "require"]) is None


def test_plan_cell_requires_the_encryption_key_before_init():
    """Its position is pinned in test_cell_step_order.py. Mutations: delete the step; drop its
    `ENCRYPTION_KEY` env line, and every plan refuses."""
    assert step_by("plan-cell", name="Require the encryption key") == {
        "name": "Require the encryption key",
        "shell": "bash",
        "env": {"ENCRYPTION_KEY": "${{ inputs.encryption-key }}"},
        "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/plan-crypt" require',
    }


@pytest.mark.parametrize(
    "args",
    [[], ["encrypt"], ["sealed", "x"], ["encrypt-state", "x", "k"], ["decrypt-state", "x", "k"]],
)
def test_cli_refuses_any_other_command_with_usage(args):
    """Mutation: accept `sealed` beside `encrypt` and map it to `encrypt` in main."""
    with pytest.raises(SystemExit) as exc:
        pcx.main(["plan-crypt", *args])
    assert exc.value.code == "usage: plan-crypt require | plan-crypt {encrypt|decrypt} <file>"


def _os_error(path):
    """The platform's own text for a missing file, which differs between Windows and Linux."""
    try:
        open(path, "rb").close()
    except OSError as exc:
        return str(exc)
    raise AssertionError(f"{path} exists")


def test_decrypt_a_missing_artifact_prints_an_error_not_a_traceback(tmp_path, monkeypatch):
    """Mutation: drop the `except OSError` around `decrypt`'s read."""
    monkeypatch.setenv("ENCRYPTION_KEY", NON_ASCII)
    missing = tmp_path / "absent.otplan"
    with pytest.raises(SystemExit) as exc:
        pcx.decrypt(str(missing))
    assert exc.value.code == (
        f"::error::plan artifact `{missing}` cannot be read. Nothing was applied. For a disk "
        "failure on the runner, comment the same apply command again (after an automatic "
        "apply, `shipmate apply`, which can also apply other environments' pending cells): the "
        "refusal comes before any apply step, and an apply job is "
        "never re-run. Error: "
        f"{_os_error(missing)}"
    )
