"""Fixed rules and SAW. No AI in this file, so the same input always gives the same result."""
import json
import math
import re
from datetime import date
from pathlib import Path

SETTINGS = json.loads((Path(__file__).parent / "settings.json").read_text(encoding="utf-8"))


def half_up(n):
    """2.5 becomes 3. Python's own round() would give 2."""
    return math.floor(n + 0.5)


def _parse(text):
    """'2021-03' -> (2021, 3). '2021' -> (2021, None). Anything else -> None."""
    m = re.search(r"(\d{4})(?:-(\d{1,2}))?", text)
    return (int(m[1]), int(m[2]) if m[2] else None) if m else None


def years_in_role(jobs, today=None):
    """Adds up dated jobs without counting overlaps twice. A stated number
    ("three years of experience") is only used when no job has dates."""
    today = today or date.today()
    spans = []
    for job in jobs:
        start, end = _parse(job["start"]), _parse(job["end"])
        if re.search(r"present|now|sekarang|current", job["end"], re.I):
            end = (today.year, today.month)
        if not start or not end:
            continue
        first = start[0] * 12 + (start[1] or 1) - 1
        last = end[0] * 12 + (end[1] or 0)  # the end month is included
        if last > first:
            spans.append((first, last))
    if not spans:
        return max([0, *(j["years_stated"] for j in jobs)])
    total, reached = 0, -1
    for first, last in sorted(spans):
        total += max(0, last - max(first, reached))
        reached = max(reached, last)
    return round(total / 12, 1)


def years_level(y):
    return 1 if y < 1 else 2 if y < 2 else 3 if y < 3 else 4 if y < 5 else 5


def projects_level(n):
    return 1 if n < 1 else 2 if n < 2 else 3 if n < 3 else 4 if n < 5 else 5


def certificate_level(issuer, issued, today=None):
    """L = max(1, Q x A): Q from the issuer list, A = 1 up to three years, then 3/t."""
    today = today or date.today()

    def listed(q):
        return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", issuer, re.I) for name in SETTINGS["issuerLevels"][q])

    q = 5 if listed("5") else 3 if listed("3") else 1
    d = _parse(issued)
    if not d:
        return 1  # the age cannot be checked
    t = (today.year * 12 + today.month - (d[0] * 12 + (d[1] or 1))) / 12
    full = SETTINGS["certificateFullYears"]
    return max(1, half_up(q if t <= full else q * full / t))


def skill_criteria(role):
    return SETTINGS["roles"][role] + SETTINGS["extraCriteria"]


def competence_criteria(role):
    skills = [{"id": c["id"], "importance": SETTINGS["teamLacksImportance"] if c.get("teamLacks") else c["importance"]}
              for c in skill_criteria(role)]
    return skills + [
        {"id": "years", "importance": SETTINGS["yearsImportance"]},
        {"id": "projects", "importance": SETTINGS["projectsImportance"]},
        {"id": "certificate", "importance": SETTINGS["certificateImportance"]},
    ]


def _axis(criteria, ratings, default=1):
    """Equations II-1 to II-4. The best level across documents counts. A criterion without a rating gets the default level."""
    total = sum(c["importance"] for c in criteria)
    v = 0
    for c in criteria:
        level = max((r["level"] for r in ratings if r["criterion"] == c["id"]), default=default)
        v += (c["importance"] / total) * (level / 5)
    return round(v * 5, 2)


def place(role, ratings):
    """Position of one candidate in the 5x5 matrix. Every document type is optional: what was never assessed
    gets a neutral level, and `estimated` lists the axes where that happened. A certificate alone does not
    assess the skills, so competence is then still estimated."""
    rated, neutral = {r["criterion"] for r in ratings}, SETTINGS["missingDataLevel"]
    estimated = []
    if not rated & {c["id"] for c in competence_criteria(role) if c["id"] != "certificate"}:
        estimated.append("competence")
    if not rated & {t["id"] for t in SETTINGS["traits"]}:
        estimated.append("willingness")
    competence = _axis(competence_criteria(role), ratings, neutral if "competence" in estimated else 1)
    willingness = _axis(SETTINGS["traits"], ratings, neutral if "willingness" in estimated else 1)
    x, y = half_up(competence), half_up(willingness)
    return {"competence": competence, "willingness": willingness, "x": x, "y": y, "zone": zone(x, y), "estimated": estimated}


def zone(x, y):
    if x >= 4:
        return "Ready" if y >= 4 else "Able but less willing"
    return "Willing but less able" if y >= 4 else "Not ready"
