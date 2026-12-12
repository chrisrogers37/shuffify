"""Starter pause controls shared by routes and workers."""

from flask import current_app, has_app_context

STARTER_POLICY_VERSION = 1


def starter_enabled():
    """Whether this process can admit starter work."""
    return has_app_context() and current_app.config.get("ROUTINE_STARTER_ENABLED", False)


def starter_offer_enabled():
    return starter_offer_blocker() is None


def starter_offer_blocker():
    if not starter_enabled():
        return "starter_paused"
    if not current_app.config.get("SCHEDULER_ENABLED", True):
        return "scheduler_paused"
    return None


def starter_unavailable():
    return {
        "success": False,
        "error_code": "starter_unavailable",
        "message": "Scheduled shuffle setup is temporarily unavailable.",
    }, 409
