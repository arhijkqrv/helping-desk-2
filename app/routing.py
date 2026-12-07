"""Routing rules: which department gets which category, how the departments are called,
and when a request goes to a person for a manual check.

The defaults come from app/config.py. An admin changes them on the Routing page of the
desk (user story 3: "routing rules must be configurable by an administrator"). They are
stored in the database (tables routing_rules, settings and departments.label) and kept in
memory, so that routing a request needs no extra database query. A change applies to new
requests at once; requests that are already in the system stay where they are.
"""

import sqlite3

from app import config, db

DEFAULT_LABELS = {name: config.DEPARTMENT_LABELS.get(name, name) for name in config.DEPARTMENTS}

# The rules in use. load() fills them from the database.
_rules: dict = {
    "categories": dict(config.CATEGORY_TO_DEPARTMENT),
    "labels": dict(DEFAULT_LABELS),
    "triage": config.TRIAGE_DEPARTMENT,
    "threshold": None,                  # None = the value chosen during training
    "updated_by": None,
    "updated_at": None,
}


# ------------------------------------------------------------------- reading
def load(conn: sqlite3.Connection) -> None:
    """Read the rules from the database. Called when the server starts and after a change."""
    categories = {row["category"]: row["department"] for row in conn.execute("SELECT * FROM routing_rules")}
    labels = dict(DEFAULT_LABELS)
    for row in conn.execute("SELECT name, label FROM departments WHERE label IS NOT NULL AND label != ''"):
        labels[row["name"]] = row["label"]
    settings = {row["key"]: row for row in conn.execute("SELECT * FROM settings")}
    changed = [row for row in conn.execute("SELECT updated_by, updated_at FROM routing_rules "
                                           "UNION ALL SELECT updated_by, updated_at FROM settings")
               if row["updated_at"]]
    latest = max(changed, key=lambda row: row["updated_at"], default=None)
    _rules.update(
        categories=categories,
        labels=labels,
        triage=settings["triage_department"]["value"] if "triage_department" in settings else config.TRIAGE_DEPARTMENT,
        threshold=float(settings["threshold"]["value"]) if "threshold" in settings else None,
        updated_by=latest["updated_by"] if latest else None,
        updated_at=latest["updated_at"] if latest else None,
    )


def route(category: str, needs_review: bool) -> str:
    """The department that gets a request. Uncertain requests, and categories without a rule,
    go to the manual-review desk: a person decides, and no request is ever lost."""
    if needs_review:
        return _rules["triage"]
    return _rules["categories"].get(category) or _rules["triage"]


def label(department: str) -> str:
    """The name of a department as people see it."""
    return _rules["labels"].get(department, department)


def categories_of(department: str) -> list[str]:
    """The categories a department is responsible for (one, several or none)."""
    return [category for category in config.CATEGORIES if _rules["categories"].get(category) == department]


def triage_department() -> str:
    return _rules["triage"]


def threshold_override() -> float | None:
    """The confidence threshold set by an admin, or None to use the trained one."""
    return _rules["threshold"]


def view(trained_threshold: float) -> dict:
    """Everything the Routing page shows."""
    return {
        "rules": [{"category": category, "department": _rules["categories"].get(category)}
                  for category in config.CATEGORIES],
        "departments": [{"name": name, "label": label(name), "defaultLabel": DEFAULT_LABELS[name]}
                        for name in config.DEPARTMENTS],
        "triageDepartment": _rules["triage"],
        "threshold": {"override": _rules["threshold"], "trained": trained_threshold,
                      "effective": _rules["threshold"] or trained_threshold,
                      "min": config.THRESHOLD_RANGE[0], "max": config.THRESHOLD_RANGE[1]},
        "updatedBy": _rules["updated_by"],
        "updatedAt": _rules["updated_at"],
    }


# ------------------------------------------------------------------- changes
def save(conn: sqlite3.Connection, admin_name: str, *, rules: dict[str, str], labels: dict[str, str],
         triage: str, threshold: float | None) -> None:
    """Store new rules. Raises ValueError with a readable message when something is wrong."""
    missing = [category for category in config.CATEGORIES if not rules.get(category)]
    if missing:
        raise ValueError(f"Choose a department for: {', '.join(missing)}.")
    unknown = sorted({department for department in rules.values() if department not in config.DEPARTMENTS})
    if unknown or triage not in config.DEPARTMENTS:
        raise ValueError("Choose departments from the list.")
    clean = {}
    for name in config.DEPARTMENTS:
        value = " ".join((labels.get(name) or "").split())
        if not value:
            raise ValueError("Every department needs a name.")
        if len(value) > config.DEPARTMENT_LABEL_MAX:
            raise ValueError(f"A department name is too long (max {config.DEPARTMENT_LABEL_MAX} characters).")
        clean[name] = value
    if len({value.lower() for value in clean.values()}) < len(clean):
        raise ValueError("Two departments can not have the same name.")
    low, high = config.THRESHOLD_RANGE
    if threshold is not None and not low <= threshold <= high:
        raise ValueError(f"The threshold must be between {low:.0%} and {high:.0%}.")

    now = db.to_iso(db.utcnow())
    for category in config.CATEGORIES:
        conn.execute("""INSERT INTO routing_rules (category, department, updated_by, updated_at) VALUES (?, ?, ?, ?)
                        ON CONFLICT (category) DO UPDATE SET department = excluded.department,
                            updated_by = excluded.updated_by, updated_at = excluded.updated_at""",
                     (category, rules[category], admin_name, now))
    for name, value in clean.items():
        # a name that equals the default is stored as NULL: it follows the default
        conn.execute("UPDATE departments SET label = ? WHERE name = ?",
                     (None if value == DEFAULT_LABELS[name] else value, name))
    settings = {"triage_department": triage, "threshold": None if threshold is None else str(round(threshold, 2))}
    for key, value in settings.items():
        if value is None:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            conn.execute("""INSERT INTO settings (key, value, updated_by, updated_at) VALUES (?, ?, ?, ?)
                            ON CONFLICT (key) DO UPDATE SET value = excluded.value,
                                updated_by = excluded.updated_by, updated_at = excluded.updated_at""",
                         (key, value, admin_name, now))
    conn.commit()
    load(conn)
