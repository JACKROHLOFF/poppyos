"""Compatibility shim: Hold-⌘Q now lives in aurora.hud.LiveHud."""

from .hud import CMDQ_COUNTDOWN_US as COUNTDOWN_US, CMDQ_LINGER_MS as LINGER_MS, LiveHud as QuitHold, css

__all__ = ["COUNTDOWN_US", "LINGER_MS", "QuitHold", "css"]
