"""Authored notices exchanged through the session after the sign-in and connect redirects.

Each flow has its own text for a code: Google sign-in's texts never mention
Spotify. A callback stores the code with its flow; the notice the session API
returns carries the bare code.
"""

GOOGLE_SIGN_IN = "google"
SPOTIFY_CONNECT = "spotify"

_SPOTIFY_MESSAGES = {
    "access_denied": "Spotify access was not granted, so you have not been logged in.",
    "oauth_failed": "Spotify sign-in did not complete. Please try again.",
    "missing_code": "No authorization code received from Spotify. Please try again.",
    "invalid_state": "Authentication failed due to a security check. Please try again.",
    "authentication_failed": "Error connecting to Spotify. Please try again.",
    "login_failed": "An error occurred during login. Please try again.",
}

AUTH_NOTICE_MESSAGES = {
    GOOGLE_SIGN_IN: {
        "access_denied": "Google sign-in was cancelled, so you haven't been signed in.",
        "invalid_state": "That sign-in attempt expired. Start again.",
        "missing_code": "Google didn't finish signing you in. Try again.",
        "oauth_failed": "Google sign-in did not complete. Try again.",
        "authentication_failed": "We couldn't sign you in. Try again.",
        "consent_required": "You must agree to the Terms of Service and Privacy Policy to use Raccoon.",
        "login_failed": _SPOTIFY_MESSAGES["login_failed"],
    },
    SPOTIFY_CONNECT: _SPOTIFY_MESSAGES,
}

# Every code either flow stores, the closed list the web accepts.
AUTH_NOTICE_CODES = frozenset(
    code for messages in AUTH_NOTICE_MESSAGES.values() for code in messages
)


def stored_notice(code, flow):
    """What a callback stores in the session for a notice, or None for an unknown code or flow."""
    if flow not in AUTH_NOTICE_MESSAGES or code not in AUTH_NOTICE_MESSAGES[flow]:
        return None
    return {"code": code, "flow": flow}


def auth_notice(stored):
    """Resolve a stored notice without accepting arbitrary session or query text."""
    if not isinstance(stored, dict):
        return None
    code, flow = stored.get("code"), stored.get("flow")
    # Strings only: anything else in the session is not a notice, and could not be a key.
    if not (isinstance(code, str) and isinstance(flow, str)):
        return None
    message = AUTH_NOTICE_MESSAGES.get(flow, {}).get(code)
    if message is None:
        return None
    return {"code": code, "message": message, "category": "error"}
