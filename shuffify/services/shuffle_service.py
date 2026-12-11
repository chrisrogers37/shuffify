"""
Shuffle service for managing playlist shuffle operations.

Handles algorithm selection, parameter validation, and shuffle execution.
Uses Pydantic schemas for type-safe parameter validation.
"""

import logging
from typing import Any, Dict, List, NamedTuple, Optional, Union

from shuffify.shuffle_algorithms.registry import ShuffleRegistry
from shuffify.spotify.api import SpotifyAPI

logger = logging.getLogger(__name__)


class ShuffleError(Exception):
    """Base exception for shuffle operations."""

    pass


class InvalidAlgorithmError(ShuffleError):
    """Raised when an invalid algorithm is requested."""

    pass


class ParameterValidationError(ShuffleError):
    """Raised when algorithm parameters are invalid."""

    pass


class ShuffleExecutionError(ShuffleError):
    """Raised when shuffle execution fails."""

    pass


class ShuffleResult(NamedTuple):
    """A shuffled order: URIs plus the input row behind each output slot."""

    uris: List[str]
    sources: List[int]


class ShuffleService:
    """Service for managing shuffle algorithm execution."""

    @staticmethod
    def list_algorithms() -> List[Dict[str, Any]]:
        """
        Get all available shuffle algorithms.

        Returns:
            List of algorithm metadata dictionaries.
        """
        return ShuffleRegistry.list_algorithms()

    @staticmethod
    def get_algorithm(name: str) -> Any:
        """
        Get an algorithm instance by name.

        Args:
            name: The algorithm name (e.g., 'BasicShuffle').

        Returns:
            An instantiated algorithm object.

        Raises:
            InvalidAlgorithmError: If the algorithm doesn't exist.
        """
        try:
            algorithm_class = ShuffleRegistry.get_algorithm(name)
            return algorithm_class()
        except ValueError:
            valid_names = sorted(ShuffleRegistry.get_available_algorithms().keys())
            logger.error(f"Invalid algorithm requested: {name}")
            raise InvalidAlgorithmError(
                f"Invalid algorithm '{name}'. "
                f"Valid options: {', '.join(valid_names)}"
            )

    @staticmethod
    def execute(
        algorithm_name: str,
        tracks: List[Dict[str, Any]],
        params: Optional[Dict[str, Any]] = None,
        api: Optional[SpotifyAPI] = None,
        locked_positions: Optional[Dict[Union[int, str], str]] = None,
    ) -> List[str]:
        """Return only the new URI order; see execute_occurrences."""
        return ShuffleService.execute_occurrences(
            algorithm_name, tracks, params, api, locked_positions
        ).uris

    @staticmethod
    def execute_occurrences(
        algorithm_name: str,
        tracks: List[Dict[str, Any]],
        params: Optional[Dict[str, Any]] = None,
        api: Optional[SpotifyAPI] = None,
        locked_positions: Optional[Dict[Union[int, str], str]] = None,
    ) -> "ShuffleResult":
        """
        Execute a shuffle and say which input row fills every slot.

        Locked rows stay at the slot they hold; a pin is honoured only when
        that slot still holds the pinned URI, and never moves to another
        copy of it. Duplicates of one URI are separate rows, so the result
        carries ``sources`` (input index per output slot) as well as URIs.

        Raises:
            InvalidAlgorithmError: If the algorithm doesn't exist.
            ShuffleExecutionError: If shuffle execution fails.
        """
        from shuffify.shuffle_algorithms.utils import (
            assign_occurrence_sources,
            split_locked_indices,
        )

        params = params or {}

        try:
            algorithm = ShuffleService.get_algorithm(algorithm_name)

            if api:
                params["sp"] = api

            held, free = split_locked_indices(tracks, locked_positions or {})

            if held and not free:
                logger.info(
                    "All tracks locked — returning original order for %s",
                    algorithm_name,
                )
                kept = [i for i, t in enumerate(tracks) if t.get("uri")]
                return ShuffleResult([tracks[i]["uri"] for i in kept], kept)

            movable = [tracks[i] for i in free]
            if hasattr(type(algorithm), "shuffle_indices"):
                order = [free[i] for i in algorithm.shuffle_indices(movable, **params)]
                uris = [tracks[i]["uri"] for i in order]
            else:
                uris = list(algorithm.shuffle(movable, **params))
                order = None

            if held:
                total = len(tracks)
                slots = iter(uris)
                full = [held[i] if i in held else next(slots) for i in range(total)]
                if order is None:
                    sources = assign_occurrence_sources(tracks, full, held)
                else:
                    rest = iter(order)
                    sources = [i if i in held else next(rest) for i in range(total)]
                uris = full
                logger.info(
                    "Executed %s on %d tracks (%d locked)",
                    algorithm_name, total, len(held),
                )
            else:
                sources = (
                    order if order is not None
                    else assign_occurrence_sources(tracks, uris, {})
                )
                logger.info("Executed %s on %d tracks", algorithm_name, len(tracks))

            return ShuffleResult(uris, sources)

        except InvalidAlgorithmError:
            raise
        except Exception as e:
            logger.error(
                "Shuffle execution failed: %s",
                e, exc_info=True,
            )
            raise ShuffleExecutionError(
                f"Failed to execute shuffle: {e}"
            )
