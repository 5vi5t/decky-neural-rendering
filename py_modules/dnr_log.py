"""Structured backend logging via decky.logger with safe standalone fallback."""
from __future__ import annotations

import logging
from typing import Any

_FALLBACK = logging.getLogger('decky-neural-rendering')
_FALLBACK.addHandler(logging.NullHandler())
_FALLBACK.propagate = False


def get_logger() -> Any:
    try:
        import decky
        logger = getattr(decky, 'logger', None)
        if logger is not None:
            return logger
    except Exception:
        pass
    return _FALLBACK


def info(message: str, *args: Any) -> None:
    try:
        get_logger().info(message, *args)
    except Exception:
        pass


def warning(message: str, *args: Any) -> None:
    try:
        get_logger().warning(message, *args)
    except Exception:
        pass


def error(message: str, *args: Any) -> None:
    try:
        get_logger().error(message, *args)
    except Exception:
        pass
