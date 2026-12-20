"""kasif: explain an open-source project from deterministic signals."""
import os
from pathlib import Path

__version__ = "0.1.0"


class KasifError(Exception):
    exit_code = 1


class UsageError(KasifError):
    exit_code = 2


class Blocked(KasifError):
    exit_code = 3


class CheckFailed(KasifError):
    exit_code = 1


def data_home() -> Path:
    env = os.environ.get("KASIF_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".kasif"


def plugin_root() -> Path:
    return Path(__file__).resolve().parents[2]


def defaults_dir() -> Path:
    return plugin_root() / "defaults"
