"""Knowledge profile with Leitner review boxes."""
import re
from datetime import date, timedelta

from . import UsageError
from .config import DEFAULTS_DIR, home_path, read_json, write_json_atomic

LEVELS = ("unknown", "heard", "can_explain", "used")
INTERVALS = {1: 1, 2: 3, 3: 7, 4: 14, 5: 30}
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_ID = 60
MAX_EVIDENCE = 400
MAX_BACKGROUND = 600


def valid_id(concept_id):
    return bool(concept_id) and len(concept_id) <= MAX_ID and bool(ID_RE.match(concept_id))


def check_id(concept_id):
    if not valid_id(concept_id):
        raise UsageError("concept id must be kebab-case (a-z, 0-9, '-'), at most 60 chars")
    return concept_id


def load_concepts(home=None):
    base = read_json(DEFAULTS_DIR / "concepts.json", {}) or {}
    merged = dict(base) if isinstance(base, dict) else {}
    try:
        user = read_json(home_path(home) / "concepts.json", None)
    except UsageError:
        user = None
    if isinstance(user, dict):
        merged.update({k: v for k, v in user.items() if isinstance(v, dict)})
    return merged


def load(home=None):
    data = read_json(home_path(home) / "profile.json", None)
    if not isinstance(data, dict) or not isinstance(data.get("concepts"), dict):
        return {"concepts": {}}
    return data


def save(data, home=None):
    write_json_atomic(home_path(home) / "profile.json", data)


def level_of(profile, concept_id):
    return profile.get("concepts", {}).get(concept_id, {}).get("level", "unknown")


def below_can_explain(level):
    return LEVELS.index(level) < LEVELS.index("can_explain")


def _today(today):
    return today or date.today().isoformat()


def _due(today, box):
    return (date.fromisoformat(today) + timedelta(days=INTERVALS[box])).isoformat()


def get(concept_id=None, home=None):
    profile = load(home)
    if concept_id is None:
        return profile
    check_id(concept_id)
    entry = profile["concepts"].get(concept_id)
    return {"concepts": {concept_id: entry or {"level": "unknown"}}}


def set_level(concept_id, level, *, evidence=None, new=False, wrong=False,
              today=None, home=None):
    check_id(concept_id)
    if level not in LEVELS:
        raise UsageError(f"level must be one of {', '.join(LEVELS)}")
    if (not new and concept_id not in load_concepts(home)
            and concept_id not in load(home)["concepts"]):
        raise UsageError(f"unknown concept '{concept_id}' (use --new for a new kebab-case id)")
    evidence = (evidence or "").strip()[:MAX_EVIDENCE]
    if level == "can_explain" and not wrong and not evidence:
        raise UsageError("can_explain requires --evidence (what the user explained correctly)")
    today = _today(today)
    profile = load(home)
    entry = profile["concepts"].get(concept_id)
    current = entry["level"] if entry else "unknown"
    cur_i, new_i = LEVELS.index(current), LEVELS.index(level)

    if wrong:
        if new_i > cur_i:
            raise UsageError(f"--wrong cannot raise the level (current: {current})")
        box = 1
        due = _due(today, 1)
    elif new_i > cur_i:
        box = 1 if not entry else min(5, int(entry.get("box", 1)) + 1)
        due = _due(today, box)
    elif new_i < cur_i:
        box, due = 1, _due(today, 1)
    elif entry:
        box, due = int(entry.get("box", 1)), entry.get("due") or _due(today, int(entry.get("box", 1)))
    else:
        box, due = 1, _due(today, 1)

    ev_list = list(entry.get("evidence", [])) if entry else []
    if evidence:
        ev_list.append(evidence)
    profile["concepts"][concept_id] = {
        "level": level, "updated": today, "evidence": ev_list, "box": box, "due": due}
    save(profile, home)
    return {"concept": concept_id, **profile["concepts"][concept_id]}


def review(concept_id, *, correct, evidence=None, today=None, home=None):
    """Spaced-review result for a concept already in the profile; the level never changes."""
    check_id(concept_id)
    profile = load(home)
    entry = profile["concepts"].get(concept_id)
    if not entry:
        raise UsageError(f"'{concept_id}' is not in the profile yet (use profile set first)")
    today = _today(today)
    box = min(5, int(entry.get("box", 1)) + 1) if correct else 1
    ev_list = list(entry.get("evidence", []))
    evidence = (evidence or "").strip()[:MAX_EVIDENCE]
    if evidence:
        ev_list.append(evidence)
    profile["concepts"][concept_id] = {
        "level": entry.get("level", "unknown"), "updated": today, "evidence": ev_list,
        "box": box, "due": _due(today, box)}
    save(profile, home)
    return {"concept": concept_id, "result": "correct" if correct else "wrong",
            **profile["concepts"][concept_id]}


def background(text=None, clear=False, home=None):
    """The user's background (one short paragraph) used for analogies; set, clear or read it."""
    profile = load(home)
    if clear:
        profile.pop("background", None)
        save(profile, home)
    elif text is not None:
        text = " ".join(text.split())
        if not text:
            raise UsageError("background text is empty")
        if len(text) > MAX_BACKGROUND:
            raise UsageError(f"background is longer than {MAX_BACKGROUND} characters")
        profile["background"] = text
        save(profile, home)
    return {"background": profile.get("background", "")}


def due_list(today=None, home=None):
    today = _today(today)
    items = []
    for cid, e in load(home).get("concepts", {}).items():
        if e.get("due") and e["due"] <= today:
            items.append({"concept": cid, "level": e.get("level"), "box": e.get("box"),
                          "due": e["due"]})
    items.sort(key=lambda i: (i["due"], i["concept"]))
    return {"today": today, "due": items}
