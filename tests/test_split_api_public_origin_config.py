"""Split production API configuration requires its browser-facing origin."""

import runpy

import pytest
from cryptography.fernet import Fernet

import config
from config import validate_required_env_vars


def set_production_credentials(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "fixture-secret-key")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg2://fixture@localhost/shuffify"
    )
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("EDGE_ORIGIN_SECRET", "fixture-edge-origin-value-for-tests")
    monkeypatch.delenv("PUBLIC_ORIGIN", raising=False)


def test_production_split_api_requires_public_origin(monkeypatch):
    set_production_credentials(monkeypatch)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "api")

    with pytest.raises(ValueError, match="PUBLIC_ORIGIN"):
        validate_required_env_vars("production")


def test_production_split_api_accepts_owner_supplied_public_origin(monkeypatch):
    set_production_credentials(monkeypatch)
    set_google_sign_in(monkeypatch)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "api")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://shuffify-v2.vercel.app")

    validate_required_env_vars("production")


@pytest.mark.parametrize("role", ["worker", "", None])
def test_non_api_production_roles_do_not_require_browser_origin(monkeypatch, role):
    set_production_credentials(monkeypatch)
    if role is None:
        monkeypatch.delenv("SHUFFIFY_PROCESS_ROLE", raising=False)
    else:
        monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", role)

    validate_required_env_vars("production")


def test_development_api_does_not_require_public_origin(monkeypatch):
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "api")
    monkeypatch.delenv("PUBLIC_ORIGIN", raising=False)

    validate_required_env_vars("development")


@pytest.mark.parametrize("role", ["api", "worker"])
def test_production_split_services_require_owner_database_url(monkeypatch, role):
    set_production_credentials(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", role)
    if role == "api":
        monkeypatch.setenv("PUBLIC_ORIGIN", "https://shuffify-v2.vercel.app")

    with pytest.raises(ValueError, match="DATABASE_URL"):
        validate_required_env_vars("production")


@pytest.mark.parametrize("role", ["api", "worker"])
def test_production_split_services_require_token_encryption_key(monkeypatch, role):
    set_production_credentials(monkeypatch)
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", role)
    if role == "api":
        monkeypatch.setenv("PUBLIC_ORIGIN", "https://raccoon.fm")

    with pytest.raises(ValueError, match="TOKEN_ENCRYPTION_KEY"):
        validate_required_env_vars("production")


def test_production_migration_does_not_require_token_encryption_key(monkeypatch):
    set_production_credentials(monkeypatch)
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "migration")

    validate_required_env_vars("production")


GOOGLE_SIGN_IN = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI")


@pytest.mark.parametrize("setting, expected", [
    (None, set()),
    (",  ,", set()),
    (" subject-A , subject-b,subject-A ,,", {"subject-A", "subject-b"}),
])
def test_production_google_invitation_list_parses_exact_subjects(monkeypatch, setting, expected):
    if setting is None:
        monkeypatch.delenv("GOOGLE_SIGNUP_SUBJECTS", raising=False)
    else:
        monkeypatch.setenv("GOOGLE_SIGNUP_SUBJECTS", setting)
    production = runpy.run_path(config.__file__)["ProdConfig"]
    assert production.GOOGLE_SIGNUP_SUBJECTS == expected


def set_google_sign_in(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "fixture-google-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "fixture-google-secret")
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI", "https://shuffify.app/auth/google/callback"
    )


@pytest.mark.parametrize("name", GOOGLE_SIGN_IN)
def test_production_api_requires_the_google_sign_in_settings(monkeypatch, name):
    set_production_credentials(monkeypatch)
    set_google_sign_in(monkeypatch)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "api")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://shuffify.app")
    monkeypatch.delenv(name)

    with pytest.raises(ValueError, match=name):
        validate_required_env_vars("production")


def test_the_production_worker_needs_no_google_sign_in_settings(monkeypatch):
    set_production_credentials(monkeypatch)
    for name in GOOGLE_SIGN_IN:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "worker")

    validate_required_env_vars("production")


def test_the_production_api_requires_the_value_shared_with_the_site_edge(monkeypatch):
    set_production_credentials(monkeypatch)
    set_google_sign_in(monkeypatch)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "api")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://shuffify.app")
    monkeypatch.delenv("EDGE_ORIGIN_SECRET")

    with pytest.raises(ValueError, match="EDGE_ORIGIN_SECRET"):
        validate_required_env_vars("production")


def test_the_production_worker_needs_no_value_shared_with_the_site_edge(monkeypatch):
    set_production_credentials(monkeypatch)
    monkeypatch.delenv("EDGE_ORIGIN_SECRET")
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "worker")
    monkeypatch.setenv("EDGE_ORIGIN_SECRET_NEXT", "unused-worker-value")

    validate_required_env_vars("production")


@pytest.mark.parametrize("name", ["EDGE_ORIGIN_SECRET", "EDGE_ORIGIN_SECRET_NEXT"])
@pytest.mark.parametrize(
    "value",
    [
        "A" * 31,
        "fixture-edge-origin-value-for-tests ",
        "fixture-edge-origin-value-for-tests\n",
        "fixture+edge/origin=value+for/tests",
        "fixture-edge-origin-value-for-t\u00e9sts",
    ],
    ids=["31-characters", "trailing-space", "trailing-newline", "standard-base64", "non-ascii"],
)
def test_the_production_api_refuses_an_edge_value_that_is_short_or_outside_its_alphabet(monkeypatch, name, value):
    set_production_credentials(monkeypatch)
    set_google_sign_in(monkeypatch)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "api")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://shuffify.app")
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match=f"{name} must be at least 32 characters") as rejected:
        validate_required_env_vars("production")
    assert value not in str(rejected.value)


def test_the_production_api_accepts_edge_values_of_the_documented_shape(monkeypatch):
    set_production_credentials(monkeypatch)
    set_google_sign_in(monkeypatch)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", "api")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://shuffify.app")
    monkeypatch.setenv("EDGE_ORIGIN_SECRET", "fixture_edge-origin-value_with-both-separators")
    monkeypatch.setenv("EDGE_ORIGIN_SECRET_NEXT", "A" * 32)

    validate_required_env_vars("production")


@pytest.mark.parametrize("role", ["api", "worker"])
def test_production_refuses_a_public_origin_that_is_not_https(monkeypatch, role):
    set_production_credentials(monkeypatch)
    set_google_sign_in(monkeypatch)
    monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", role)
    monkeypatch.setenv("PUBLIC_ORIGIN", "http://127.0.0.1:8000")

    with pytest.raises(ValueError, match="PUBLIC_ORIGIN must be an HTTPS origin"):
        validate_required_env_vars("production")


def test_production_refuses_the_google_override_for_every_role(monkeypatch):
    set_production_credentials(monkeypatch)
    set_google_sign_in(monkeypatch)
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://shuffify.app")
    monkeypatch.setenv("GOOGLE_BASE_URL", "http://127.0.0.1:8901")
    for role in ("api", "worker", "migration"):
        monkeypatch.setenv("SHUFFIFY_PROCESS_ROLE", role)
        with pytest.raises(ValueError, match="GOOGLE_BASE_URL"):
            validate_required_env_vars("production")
