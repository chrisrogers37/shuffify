"""
Tests for UserService.

Tests cover the Spotify sign-in (the person, their workspace and its
connection), the workspace lookup, and error handling.
"""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection, User, Workspace, db
from shuffify.services.token_service import TokenService
from shuffify.services.user_service import (
    SignInResult,
    UserService,
    UserServiceError,
)
from shuffify.spotify.credentials import credentials_for
from tests.workspaces import make_workspace


class TestUserServiceUpsert:
    """Tests for sign_in_from_spotify."""

    def test_create_new_user(self, app_ctx):
        """Should create a new user from Spotify data."""
        user_data = {
            "id": "spotify_user_1",
            "display_name": "Test User",
            "email": "test@example.com",
            "images": [
                {"url": "https://example.com/img.jpg"}
            ],
        }

        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.spotify_connection.spotify_id == "spotify_user_1"
        assert result.workspace.user.display_name == "Test User"
        assert result.workspace.user.email is None
        assert result.workspace.user.profile_image_url == (
            "https://example.com/img.jpg"
        )

    def test_update_existing_user(self, app_ctx):
        """Should update existing user on re-login."""
        user_data = {
            "id": "spotify_user_1",
            "display_name": "Original Name",
            "email": "old@example.com",
            "images": [],
        }
        UserService.sign_in_from_spotify(user_data)

        updated_data = {
            "id": "spotify_user_1",
            "display_name": "New Name",
            "email": "new@example.com",
            "images": [
                {"url": "https://example.com/new.jpg"}
            ],
        }
        result = UserService.sign_in_from_spotify(
            updated_data
        )

        assert result.workspace.user.display_name == "New Name"
        assert result.workspace.user.email is None
        assert result.workspace.user.profile_image_url == (
            "https://example.com/new.jpg"
        )

        # Verify only one user exists
        count = SpotifyConnection.query.filter_by(
            spotify_id="spotify_user_1"
        ).count()
        assert count == 1

    def test_upsert_no_images(self, app_ctx):
        """Should handle user data with no images."""
        user_data = {
            "id": "user_no_img",
            "display_name": "No Image User",
            "images": [],
        }
        result = UserService.sign_in_from_spotify(user_data)
        assert result.workspace.user.profile_image_url is None

    def test_upsert_missing_id_raises(self, app_ctx):
        """Should raise error when spotify ID is missing."""
        with pytest.raises(
            UserServiceError, match="missing 'id'"
        ):
            UserService.sign_in_from_spotify(
                {"display_name": "No ID"}
            )

    def test_upsert_empty_id_raises(self, app_ctx):
        """Should raise error when spotify ID is empty."""
        with pytest.raises(
            UserServiceError, match="missing 'id'"
        ):
            UserService.sign_in_from_spotify(
                {"id": "", "display_name": "Empty"}
            )

    def test_create_returns_upsert_result(self, app_ctx):
        """Should return SignInResult with is_new=True."""
        user_data = {
            "id": "new_user",
            "display_name": "New User",
            "email": "new@example.com",
            "images": [],
        }

        result = UserService.sign_in_from_spotify(user_data)

        assert isinstance(result, SignInResult)
        assert result.is_new is True
        assert result.workspace.spotify_connection.spotify_id == "new_user"

    def test_update_returns_upsert_result(self, app_ctx):
        """Should return SignInResult with is_new=False."""
        user_data = {
            "id": "returning_user",
            "display_name": "Returning",
            "images": [],
        }
        UserService.sign_in_from_spotify(user_data)

        result = UserService.sign_in_from_spotify(user_data)

        assert isinstance(result, SignInResult)
        assert result.is_new is False

    def test_previous_login_is_the_one_before_this(self, app_ctx):
        """The dashboard's "welcome back" needs the login before this one;
        the row's last_login_at is this one by the time it renders."""
        user_data = {"id": "returning_user", "display_name": "Returning", "images": []}
        first = UserService.sign_in_from_spotify(user_data)
        assert first.previous_login_at is None
        first_login = first.workspace.user.last_login_at

        second = UserService.sign_in_from_spotify(user_data)

        assert second.previous_login_at == first_login
        assert second.workspace.user.last_login_at >= first_login

    def test_create_sets_login_count_to_one(self, app_ctx):
        """Should set login_count to 1 on first login."""
        user_data = {
            "id": "first_login",
            "display_name": "First",
            "images": [],
        }

        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.user.login_count == 1

    def test_update_increments_login_count(self, app_ctx):
        """Should increment login_count on each login."""
        user_data = {
            "id": "multi_login",
            "display_name": "Multi",
            "images": [],
        }

        UserService.sign_in_from_spotify(user_data)
        UserService.sign_in_from_spotify(user_data)
        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.user.login_count == 3

    def test_create_sets_last_login_at(self, app_ctx):
        """Should set last_login_at on first login."""
        before = datetime.now(timezone.utc)
        user_data = {
            "id": "login_time",
            "display_name": "Timed",
            "images": [],
        }

        result = UserService.sign_in_from_spotify(user_data)
        after = datetime.now(timezone.utc)

        assert result.workspace.user.last_login_at is not None
        assert before <= result.workspace.user.last_login_at <= after

    def test_update_refreshes_last_login_at(self, app_ctx):
        """Should update last_login_at on re-login."""
        user_data = {
            "id": "refresh_time",
            "display_name": "Refreshed",
            "images": [],
        }

        first_result = UserService.sign_in_from_spotify(
            user_data
        )
        first_login = first_result.workspace.user.last_login_at

        second_result = UserService.sign_in_from_spotify(
            user_data
        )

        assert (
            second_result.workspace.user.last_login_at >= first_login
        )

    def test_create_extracts_country(self, app_ctx):
        """Should extract country from Spotify data."""
        user_data = {
            "id": "country_user",
            "display_name": "Country User",
            "images": [],
            "country": "DE",
        }

        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.spotify_connection.country == "DE"

    def test_create_extracts_product(self, app_ctx):
        """Should extract product as spotify_product."""
        user_data = {
            "id": "product_user",
            "display_name": "Product User",
            "images": [],
            "product": "premium",
        }

        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.spotify_connection.spotify_product == "premium"

    def test_create_extracts_uri(self, app_ctx):
        """Should extract uri as spotify_uri."""
        user_data = {
            "id": "uri_user",
            "display_name": "URI User",
            "images": [],
            "uri": "spotify:user:uri_user",
        }

        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.spotify_connection.spotify_uri == (
            "spotify:user:uri_user"
        )

    def test_update_refreshes_spotify_fields(self, app_ctx):
        """Should update country/product/uri on re-login."""
        user_data = {
            "id": "update_fields",
            "display_name": "Fields",
            "images": [],
            "country": "US",
            "product": "free",
            "uri": "spotify:user:update_fields",
        }
        UserService.sign_in_from_spotify(user_data)

        user_data["country"] = "GB"
        user_data["product"] = "premium"
        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.spotify_connection.country == "GB"
        assert result.workspace.spotify_connection.spotify_product == "premium"

    def test_missing_optional_fields_default_none(
        self, app_ctx
    ):
        """Should default to None when optional fields absent."""
        user_data = {
            "id": "minimal_user",
            "display_name": "Minimal",
            "images": [],
        }

        result = UserService.sign_in_from_spotify(user_data)

        assert result.workspace.spotify_connection.country is None
        assert result.workspace.spotify_connection.spotify_product is None
        assert result.workspace.spotify_connection.spotify_uri is None


class TestUserServicePreserveOnAbsent:
    """Tests for the preserve-on-absent pattern (GET /v1/me may omit country and product)."""

    def test_update_preserves_country_when_absent(
        self, app_ctx
    ):
        """When API response lacks 'country' key, existing DB value is preserved."""
        user_data = {
            "id": "preserve_country_user",
            "display_name": "Preserve Country",
            "images": [],
            "country": "US",
        }
        UserService.sign_in_from_spotify(user_data)

        # Re-login without country key
        updated_data = {
            "id": "preserve_country_user",
            "display_name": "Preserve Country",
            "images": [],
        }
        result = UserService.sign_in_from_spotify(
            updated_data
        )

        assert result.workspace.spotify_connection.country == "US"

    def test_update_preserves_product_when_absent(
        self, app_ctx
    ):
        """When API response lacks 'product' key, existing DB value is preserved."""
        user_data = {
            "id": "preserve_product_user",
            "display_name": "Preserve Product",
            "images": [],
            "product": "premium",
        }
        UserService.sign_in_from_spotify(user_data)

        # Re-login without product key
        updated_data = {
            "id": "preserve_product_user",
            "display_name": "Preserve Product",
            "images": [],
        }
        result = UserService.sign_in_from_spotify(
            updated_data
        )

        assert result.workspace.spotify_connection.spotify_product == "premium"

    def test_create_without_removed_fields(
        self, app_ctx
    ):
        """New user without email/country/product gets None for those fields."""
        user_data = {
            "id": "no_removed_fields",
            "display_name": "No Removed",
            "images": [],
            "uri": "spotify:user:no_removed_fields",
        }

        result = UserService.sign_in_from_spotify(
            user_data
        )

        assert result.workspace.user.email is None
        assert result.workspace.spotify_connection.country is None
        assert result.workspace.spotify_connection.spotify_product is None
        assert result.workspace.spotify_connection.spotify_uri == (
            "spotify:user:no_removed_fields"
        )


class TestUserServiceLookup:
    """Tests for get_workspace."""

    def test_get_workspace_found(self, app_ctx):
        """Should return user when found."""
        UserService.sign_in_from_spotify({
            "id": "user_x",
            "display_name": "User X",
            "images": [],
        })

        workspace = UserService.get_workspace("user_x")
        assert workspace is not None
        assert workspace.user.display_name == "User X"

    def test_get_workspace_not_found(self, app_ctx):
        """Should return None when not found."""
        workspace = UserService.get_workspace("nonexistent")
        assert workspace is None

    def test_get_workspace_empty(self, app_ctx):
        """Should return None for empty string."""
        workspace = UserService.get_workspace("")
        assert workspace is None

    def test_get_workspace_none(self, app_ctx):
        """Should return None for None."""
        workspace = UserService.get_workspace(None)
        assert workspace is None


class TestUserServiceSettingsAutoCreate:
    """Tests for automatic settings creation on new user."""

    def test_new_user_gets_default_settings(
        self, app_ctx
    ):
        """New user should have WorkspaceSettings auto-created."""
        from shuffify.models.db import WorkspaceSettings

        user_data = {
            "id": "auto_settings_user",
            "display_name": "Auto Settings User",
            "email": "auto@example.com",
            "images": [],
        }

        result = UserService.sign_in_from_spotify(user_data)

        settings = WorkspaceSettings.query.filter_by(
            workspace_id=result.workspace.id
        ).first()
        assert settings is not None
        assert settings.theme == "system"

    def test_a_settings_failure_logs_the_user_by_internal_id(self, app_ctx, shuffify_logs):
        from shuffify.services.user_settings_service import UserSettingsService

        with patch.object(
            UserSettingsService, "get_or_create", autospec=True, side_effect=RuntimeError("settings store down")
        ):
            result = UserService.sign_in_from_spotify(
                {"id": "settings_fail_user", "display_name": "Settings Fail User", "images": []}
            )
        assert f"Failed to create default settings for workspace {result.workspace.id}" in shuffify_logs.text
        assert "settings_fail_user" not in shuffify_logs.text
        assert "Settings Fail User" not in shuffify_logs.text

    def test_existing_user_keeps_settings(
        self, app_ctx
    ):
        """Existing user re-login should not create duplicate settings."""
        from shuffify.models.db import WorkspaceSettings

        user_data = {
            "id": "keep_settings_user",
            "display_name": "Keep User",
            "images": [],
        }

        result = UserService.sign_in_from_spotify(user_data)

        # Verify settings exist
        count_before = WorkspaceSettings.query.filter_by(
            workspace_id=result.workspace.id
        ).count()
        assert count_before == 1

        # Re-login (upsert again)
        UserService.sign_in_from_spotify(user_data)

        count_after = WorkspaceSettings.query.filter_by(
            workspace_id=result.workspace.id
        ).count()
        assert count_after == 1


class TestSignInFromSpotify:
    """A Spotify sign-in creates the person, their workspace and its connection, and finds them again."""

    @staticmethod
    def profile(account):
        return {"id": account, "display_name": account.title(), "images": []}

    def test_two_accounts_get_two_people_two_workspaces_and_two_connections(self, app_ctx):
        first = UserService.sign_in_from_spotify(self.profile("account-a"), "refresh-a")
        second = UserService.sign_in_from_spotify(self.profile("account-b"), "refresh-b")

        assert first.is_new and second.is_new
        assert first.workspace.id != second.workspace.id
        assert first.workspace.user_id != second.workspace.user_id
        assert (User.query.count(), Workspace.query.count(), SpotifyConnection.query.count()) == (2, 2, 2)
        for result, account in ((first, "account-a"), (second, "account-b")):
            connection = result.workspace.spotify_connection
            assert connection.spotify_id == account
            assert connection.client_id == credentials_for(None).client_id
            assert connection.status == ConnectionStatus.OK
            assert result.workspace.user.google_sub is None
            assert result.workspace.name == "My workspace"

    def test_signing_in_again_finds_the_same_rows_and_stores_the_rotated_token_on_the_connection(self, app_ctx):
        first = UserService.sign_in_from_spotify(self.profile("account-a"), "refresh-1")

        second = UserService.sign_in_from_spotify(self.profile("account-a"), "refresh-2")

        assert second.is_new is False
        assert second.workspace.id == first.workspace.id
        assert (User.query.count(), Workspace.query.count(), SpotifyConnection.query.count()) == (1, 1, 1)
        stored = second.workspace.spotify_connection.encrypted_refresh_token
        assert TokenService.decrypt_token(stored) == "refresh-2"
        assert second.workspace.user.login_count == 2

    def test_a_sign_in_without_a_refresh_token_keeps_the_stored_one(self, app_ctx):
        UserService.sign_in_from_spotify(self.profile("account-a"), "refresh-1")

        again = UserService.sign_in_from_spotify(self.profile("account-a"))

        stored = again.workspace.spotify_connection.encrypted_refresh_token
        assert TokenService.decrypt_token(stored) == "refresh-1"

    def test_a_first_sign_in_that_another_one_beat_finds_its_rows(self, app_ctx, monkeypatch):
        """Two first sign-ins of one account at once: the second's insert meets the first's connection."""
        winner = make_workspace("account-a", "Account-A")
        db.session.commit()
        lookup, calls = UserService.get_workspace, []

        def not_yet_committed(spotify_id, **kwargs):
            calls.append(spotify_id)
            return None if len(calls) == 1 else lookup(spotify_id, **kwargs)

        monkeypatch.setattr(UserService, "get_workspace", staticmethod(not_yet_committed))

        result = UserService.sign_in_from_spotify(self.profile("account-a"), "refresh-2")

        assert calls == ["account-a", "account-a"]
        assert result.is_new is False
        assert result.workspace.id == winner.id
        assert (User.query.count(), Workspace.query.count(), SpotifyConnection.query.count()) == (1, 1, 1)
        stored = result.workspace.spotify_connection.encrypted_refresh_token
        assert TokenService.decrypt_token(stored) == "refresh-2"
