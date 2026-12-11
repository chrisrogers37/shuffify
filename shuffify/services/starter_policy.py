"""Rollout controls shared by starter routes and workers."""

from flask import current_app, has_app_context

STARTER_POLICY_VERSION = 1


def starter_enabled():
    """The compatible API and all workers must opt in before admitting starter work."""
    return has_app_context() and current_app.config.get("ROUTINE_STARTER_ENABLED", False)


def starter_offer_enabled():
    return starter_enabled() and current_app.config.get("SCHEDULER_ENABLED", True)


def starter_unavailable():
    return {
        "success": False,
        "error_code": "starter_unavailable",
        "message": "Scheduled shuffle setup is temporarily unavailable.",
    }, 409
