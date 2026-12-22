"""Configuration, defaults and small shared file helpers."""
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from . import UsageError, data_home

DEFAULTS_DIR = Path(__file__).resolve().parent.parent.parent / "defaults"

LANGUAGES = ("en", "tr")
DEPTHS = ("card", "report", "deep")
INT_RANGES = {
    "max_analysts": (1, 8),
    "clone_timeout_s": (10, 3600),
    "max_repo_mb": (1, 5000),
    "codemap_max_files": (10, 5000),
}
BOOL_KEYS = ("github_api",)
PAGE_LANGUAGES = ("auto",) + LANGUAGES
SITE_NAME_RE = re.compile(r"^(?:[\w][\w .·&-]{0,39})?$")
KEYS = ("language", "page_language", "site_name", "default_depth") + tuple(INT_RANGES) + BOOL_KEYS

FALLBACK = {
    "language": "en", "page_language": "auto", "site_name": "", "default_depth": "report", "max_analysts": 4,
    "clone_timeout_s": 300, "max_repo_mb": 500, "codemap_max_files": 400,
    "github_api": True,
}


def write_text_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json_atomic(path, obj):
    write_text_atomic(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as exc:
        raise UsageError(f"invalid JSON in {Path(path).name}: {exc}") from exc


def home_path(home=None):
    return Path(home) if home else Path(data_home())


def defaults_config():
    data = read_json(DEFAULTS_DIR / "config.json", None)
    return dict(FALLBACK, **(data or {}))


def _valid(key, val):
    """Return the normalised value if `val` is valid for `key`, else raise ValueError."""
    if key == "language":
        if val in LANGUAGES:
            return val
    elif key == "page_language":
        if val in PAGE_LANGUAGES:
            return val
    elif key == "site_name":
        if isinstance(val, str) and SITE_NAME_RE.match(val):
            return val
    elif key == "default_depth":
        if val in DEPTHS:
            return val
    elif key in INT_RANGES:
        lo, hi = INT_RANGES[key]
        if isinstance(val, int) and not isinstance(val, bool) and lo <= val <= hi:
            return val
    elif key in BOOL_KEYS:
        if isinstance(val, bool):
            return val
    raise ValueError(key)


def load(home=None, warnings=None):
    """Defaults overlaid with the user's config; invalid user values fall back with a warning."""
    cfg = defaults_config()
    warn = warnings if warnings is not None else []
    try:
        user = read_json(home_path(home) / "config.json", None)
    except UsageError as exc:
        warn.append(f"config.json ignored: {exc}")
        user = None
    if user is not None and not isinstance(user, dict):
        warn.append("config.json ignored: not a JSON object")
    elif isinstance(user, dict):
        for k, v in user.items():
            if k not in KEYS:
                continue
            try:
                cfg[k] = _valid(k, v)
            except ValueError:
                warn.append(f"config.json: invalid value for '{k}' ({v!r}); using default {cfg[k]!r}")
    return cfg


def page_language(cfg):
    """Language of the HTML page: page_language, or the report language when it is 'auto'."""
    lang = cfg.get("page_language", "auto")
    return cfg["language"] if lang == "auto" else lang


def parse_value(key, raw):
    if key not in KEYS:
        raise UsageError(f"unknown config key '{key}' (valid: {', '.join(KEYS)})")
    if key == "language":
        if raw not in LANGUAGES:
            raise UsageError(f"language must be one of {', '.join(LANGUAGES)}")
        return raw
    if key == "page_language":
        if raw not in PAGE_LANGUAGES:
            raise UsageError(f"page_language must be one of {', '.join(PAGE_LANGUAGES)}")
        return raw
    if key == "site_name":
        if not SITE_NAME_RE.match(str(raw).strip()):
            raise UsageError("site_name must be at most 40 letters, digits, spaces or . · & - (empty: the default name)")
        return str(raw).strip()
    if key == "default_depth":
        if raw not in DEPTHS:
            raise UsageError(f"default_depth must be one of {', '.join(DEPTHS)}")
        return raw
    if key in INT_RANGES:
        lo, hi = INT_RANGES[key]
        try:
            val = int(str(raw).strip())
        except ValueError:
            raise UsageError(f"{key} must be an integer in {lo}..{hi}") from None
        if not lo <= val <= hi:
            raise UsageError(f"{key} must be an integer in {lo}..{hi}")
        return val
    low = str(raw).strip().lower()
    if low in ("true", "1", "yes", "on"):
        return True
    if low in ("false", "0", "no", "off"):
        return False
    raise UsageError(f"{key} must be true or false")


def get(key=None, home=None):
    warn = []
    cfg = load(home, warn)
    if key is None:
        out = dict(cfg)
    elif key not in cfg:
        raise UsageError(f"unknown config key '{key}' (valid: {', '.join(KEYS)})")
    else:
        out = {key: cfg[key]}
    if warn:
        out["warnings"] = warn
    return out


def set_value(key, raw, home=None):
    val = parse_value(key, raw)
    h = home_path(home)
    user = read_json(h / "config.json", None)
    user = dict(user) if isinstance(user, dict) else {}
    user[key] = val
    write_json_atomic(h / "config.json", user)
    return {key: val}


def init(home=None):
    h = home_path(home)
    created = []
    for sub in ("", "repos", "reports", "lab"):
        (h / sub).mkdir(parents=True, exist_ok=True)
    # Detection rules and concepts always load from the plugin; an optional
    # signals.json / concepts.json in the data home is merged by id (user wins).
    src, dst = DEFAULTS_DIR / "config.json", h / "config.json"
    if src.is_file() and not dst.exists():
        shutil.copyfile(src, dst)
        created.append("config.json")
    return {"home": str(h), "created": created}
