"""Low-severity audit findings: headers, upload checks, sign-in records, configuration, logging."""

from __future__ import annotations

import base64
import hashlib
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_auth_resource_smoke import FakeHttpClient, FakeOidc
from test_hardening import two_users  # noqa: F401  (pytest fixture)
from whisperer_api.audio import WEBM_MAGIC, audio_bytes_match
from whisperer_api.main import create_app
from whisperer_api.persistence import Database, DeviceAuthorization
from whisperer_api.settings import Settings

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@pytest.fixture
def sign_in(tmp_path: Path) -> Iterator[tuple[TestClient, Any]]:
    """A remote API whose OIDC provider and readiness checks are fakes."""
    settings = Settings(
        oidc_issuer_url="https://identity.example.test",
        oidc_client_id="client",
        oidc_client_secret="secret",
        public_url="https://api.example.test",
        token_secret="0123456789abcdef0123456789abcdef",
        gateway_base_url="https://gateway.example.test",
        gateway_api_key="gateway-secret",
        database_url=f"sqlite:///{tmp_path / 'api.sqlite3'}",
    )
    app = create_app(settings)
    dependencies = app.state.dependencies
    dependencies.http_client = FakeHttpClient()
    dependencies.oidc = FakeOidc()
    with TestClient(app) as client:
        yield client, dependencies


def test_api_responses_carry_security_headers(
    two_users: tuple[TestClient, Any, dict[str, str], dict[str, str]],  # noqa: F811
) -> None:
    """C9: every response says nosniff and no-store; HSTS only over HTTPS."""
    client, _, owner, _ = two_users
    plain = client.get("/v1/notes", headers=owner)
    assert plain.headers["x-content-type-options"] == "nosniff"
    assert plain.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in plain.headers
    client.base_url = client.base_url.copy_with(scheme="https")
    secure = client.get("/v1/notes", headers=owner)
    assert secure.headers["strict-transport-security"] == "max-age=31536000"


def test_transcription_bytes_must_match_the_declared_audio_type(
    two_users: tuple[TestClient, Any, dict[str, str], dict[str, str]],  # noqa: F811
) -> None:
    """C12: an audio/* type is not enough; the bytes must look like that format."""
    client, _, owner, _ = two_users
    disguised = client.post(
        "/v1/transcriptions",
        headers=owner,
        files={"file": ("a.webm", b"MZ\x90\x00 not audio", "audio/webm")},
    )
    assert disguised.status_code == 415
    unknown = client.post(
        "/v1/transcriptions",
        headers=owner,
        files={"file": ("a.xyz", WEBM_MAGIC + b"x", "audio/x-unknown")},
    )
    assert unknown.status_code == 415
    genuine = client.post(
        "/v1/transcriptions",
        headers=owner,
        files={"file": ("a.webm", WEBM_MAGIC + b"synthetic", "audio/webm;codecs=opus")},
    )
    assert genuine.status_code == 200, genuine.text


@pytest.mark.parametrize(
    ("content_type", "data"),
    [
        ("audio/wav", b"RIFF\x24\x00\x00\x00WAVEfmt "),
        ("audio/x-wav", b"RIFF\x24\x00\x00\x00WAVEfmt "),
        ("audio/webm", b"\x1a\x45\xdf\xa3rest"),
        ("video/webm", b"\x1a\x45\xdf\xa3rest"),
        ("audio/ogg", b"OggS\x00rest"),
        ("application/ogg", b"OggS\x00rest"),
        ("audio/mpeg", b"ID3\x04rest"),
        ("audio/mpeg", b"\xff\xfb\x90\x00"),
        ("audio/mp4", b"\x00\x00\x00\x20ftypM4A "),
        ("audio/flac", b"fLaCrest"),
        ("audio/aac", b"\xff\xf1\x50\x80"),
    ],
)
def test_every_accepted_format_is_recognised(content_type: str, data: bytes) -> None:
    """Each accepted type has a signature, and a mismatched one is refused."""
    assert audio_bytes_match(data, content_type)
    assert not audio_bytes_match(b"PK\x03\x04zip", content_type)


def test_segment_duration_is_bounded(
    two_users: tuple[TestClient, Any, dict[str, str], dict[str, str]],  # noqa: F811
) -> None:
    """C6: a segment cannot claim more than six hours of audio."""
    client, _, owner, _ = two_users
    meeting_id = str(uuid4())
    client.post(
        "/v1/meetings",
        headers=owner,
        json={"id": meeting_id, "title": "t", "startedAt": "2026-11-01T00:00:00Z"},
    )
    response = client.post(
        f"/v1/meetings/{meeting_id}/segments/{uuid4()}",
        headers=owner,
        params={"durationMs": 6 * 60 * 60 * 1000 + 1},
        files={"file": ("s.webm", WEBM_MAGIC, "audio/webm")},
    )
    assert response.status_code == 422


def test_repeated_login_and_malformed_challenges_are_client_errors(
    sign_in: tuple[TestClient, Any],
) -> None:
    """C8: a second /login for an active code is 409; a malformed challenge is 422."""
    client, _ = sign_in
    params = {"device_code": str(uuid4()), "verifier_challenge": _challenge("v")}
    assert client.get("/login", params=params, follow_redirects=False).status_code == 303
    assert client.get("/login", params=params, follow_redirects=False).status_code == 409
    for challenge in ("short", "a" * 44, "+" * 43, "=" * 43):
        bad = {"device_code": str(uuid4()), "verifier_challenge": challenge}
        assert client.get("/login", params=bad, follow_redirects=False).status_code == 422


def test_expired_sign_ins_and_their_tokens_are_purged(sign_in: tuple[TestClient, Any]) -> None:
    """C7: an expired, unredeemed completion does not outlive the next sign-in."""
    client, dependencies = sign_in
    stale = str(uuid4())
    with next(dependencies.database.session()) as session:
        session.add(
            DeviceAuthorization(
                device_code=stale,
                verifier_challenge=_challenge("old"),
                expires_at=dependencies.clock.now() - timedelta(minutes=1),
                completion_access_token="old-access",
                completion_refresh_token="old-refresh",
                completed_at=dependencies.clock.now() - timedelta(minutes=5),
            )
        )
        session.commit()
    params = {"device_code": str(uuid4()), "verifier_challenge": _challenge("new")}
    assert client.get("/login", params=params, follow_redirects=False).status_code == 303
    with next(dependencies.database.session()) as session:
        assert session.get(DeviceAuthorization, stale) is None


def test_database_errors_never_carry_sql_parameters(tmp_path: Path) -> None:
    """D7: the engine hides bound values, so note or transcript text cannot reach a log."""
    database = Database(f"sqlite:///{tmp_path / 'p.sqlite3'}")
    assert database.engine.hide_parameters is True


@pytest.mark.parametrize(
    "url",
    ["ftp://gateway.example.test", "https://user:secret@gateway.example.test", "file:///etc"],
)
def test_inference_urls_must_be_plain_http_or_https(url: str) -> None:
    """C11: no other schemes and no credentials embedded in a configured inference URL."""
    for field in ("gateway_base_url", "speech_base_url", "llm_base_url"):
        with pytest.raises(ValidationError):
            Settings(**{field: url})


def test_preflight_cli_calls_loopback_directly() -> None:
    """D1: the preflight command bypasses proxies for loopback, like every other client."""
    from whisperer_api import __main__ as cli
    from whisperer_api.http_clients import LOOPBACK_DIRECT

    assert cli.preflight_client_options() == {"follow_redirects": False, "mounts": LOOPBACK_DIRECT}


def test_deleting_an_account_compacts_the_database(
    two_users: tuple[TestClient, Any, dict[str, str], dict[str, str]],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D12: deleted rows do not stay readable in SQLite free pages."""
    client, dependencies, owner, _ = two_users
    calls: list[str] = []
    monkeypatch.setattr(dependencies.database, "compact", lambda: calls.append("compact"))
    deleted = client.delete("/v1/me", headers=owner)
    assert deleted.status_code == 204
    assert calls == ["compact"]


class _FailingPolish:
    """Transcribes, then fails to polish, like a language model that is down."""

    async def transcribe(
        self, audio: bytes, filename: str, content_type: str, language: str | None
    ) -> str:
        return "spoken words"

    async def polish(self, text: str) -> str:
        raise ValueError("the language model failed")


def test_the_response_says_when_polish_was_skipped(
    two_users: tuple[TestClient, Any, dict[str, str], dict[str, str]],  # noqa: F811
) -> None:
    """A10: the raw text still comes back, and the desktop can tell the user why."""
    from whisperer_api.resources import ResourceService

    client, dependencies, owner, _ = two_users
    upload = {"file": ("a.webm", WEBM_MAGIC + b"synthetic", "audio/webm")}
    polish = {"polish": "true"}
    polished = client.post("/v1/transcriptions", headers=owner, files=upload, params=polish)
    assert polished.json()["polishSkipped"] is False
    dependencies.resources = ResourceService(dependencies.clock, _FailingPolish())
    skipped = client.post("/v1/transcriptions", headers=owner, files=upload, params=polish)
    assert skipped.status_code == 200
    assert skipped.json()["text"] == "spoken words"
    assert skipped.json()["polishSkipped"] is True
    unpolished = client.post("/v1/transcriptions", headers=owner, files=upload)
    assert unpolished.json()["polishSkipped"] is False


def test_a_meeting_finished_with_the_language_model_off_queues_no_summary(
    two_users: tuple[TestClient, Any, dict[str, str], dict[str, str]],  # noqa: F811
) -> None:
    """A16: no summary job is queued only to fail; asking for one says the model is off."""
    client, dependencies, owner, _ = two_users
    dependencies.meetings._summarizer = None
    meeting_id = str(uuid4())
    client.post(
        "/v1/meetings",
        headers=owner,
        json={"id": meeting_id, "title": "t", "startedAt": "2026-11-01T00:00:00Z"},
    )
    finished = client.post(f"/v1/meetings/{meeting_id}/finish", headers=owner)
    assert finished.status_code == 200, finished.text
    assert finished.json()["summaryStatus"] == "idle"
    assert finished.json()["error"] is None
    regenerate = client.post(f"/v1/meetings/{meeting_id}/summary/regenerate", headers=owner)
    assert regenerate.status_code == 409
    assert regenerate.json()["detail"] == "Language model is off."


def test_dictionary_tombstones_keep_no_phrase_and_old_ones_are_pruned(
    two_users: tuple[TestClient, Any, dict[str, str], dict[str, str]],  # noqa: F811
) -> None:
    """D6: a deleted phrase is remembered only as a hash, and year-old tombstones go."""
    from whisperer_api.persistence import SyncTombstone, dictionary_tombstone_key

    client, dependencies, owner, _ = two_users
    entry = client.post(
        "/v1/dictionary", headers=owner, json={"phrase": "secret project", "replacement": "X"}
    ).json()
    removed = client.delete(f"/v1/dictionary/{entry['id']}", headers=owner)
    assert removed.status_code == 204
    deletions = client.get("/v1/sync", headers=owner).json()["deletions"]
    assert [item["key"] for item in deletions] == [dictionary_tombstone_key("secret project")]
    assert "secret project" not in str(deletions)

    # An older server still sends the phrase itself; it is matched and stored hashed.
    kept = client.post(
        "/v1/dictionary", headers=owner, json={"phrase": "acme", "replacement": "ACME"}
    ).json()
    snapshot = client.get("/v1/sync", headers=owner).json()
    snapshot["dictionary"] = []
    snapshot["deletions"] = [
        {"kind": "dictionary", "key": "acme", "deletedAt": "2099-01-01T00:00:00Z"}
    ]
    response = client.post("/v1/sync", headers=owner, json=snapshot)
    assert response.status_code == 200
    listed = client.get("/v1/dictionary", headers=owner).json()["items"]
    assert all(item["id"] != kept["id"] for item in listed)

    with next(dependencies.database.session()) as session:
        keys = {row.key for row in session.query(SyncTombstone).all()}
        assert "acme" not in keys
        assert dictionary_tombstone_key("acme") in keys
        user_id = session.query(SyncTombstone).first().user_id
        session.add(
            SyncTombstone(
                user_id=user_id,
                kind="note",
                key=str(uuid4()),
                deleted_at=dependencies.clock.now() - timedelta(days=400),
            )
        )
        session.commit()
    remaining = client.get("/v1/sync", headers=owner).json()["deletions"]
    assert all(item["kind"] == "dictionary" for item in remaining)


def test_an_upgrade_hashes_phrases_kept_by_earlier_versions(tmp_path: Path) -> None:
    """D6: tombstones written before this change lose their phrase at the next start."""
    from datetime import UTC, datetime

    from whisperer_api.persistence import SyncTombstone, User, dictionary_tombstone_key

    database = Database(f"sqlite:///{tmp_path / 'u.sqlite3'}")
    database.create_schema()
    with next(database.session()) as session:
        user = User(issuer="i", subject="s", created_at=datetime.now(UTC))
        session.add(user)
        session.flush()
        session.add(
            SyncTombstone(
                user_id=user.id, kind="dictionary", key="old phrase", deleted_at=datetime.now(UTC)
            )
        )
        session.commit()
    database.create_schema()
    with next(database.session()) as session:
        assert [row.key for row in session.query(SyncTombstone).all()] == [
            dictionary_tombstone_key("old phrase")
        ]
