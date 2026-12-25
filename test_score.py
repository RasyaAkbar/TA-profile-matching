"""Checks the fixed rules and SAW. Needs no AI. Run: python test_score.py"""
from datetime import date

from recruitment.score import SETTINGS, certificate_level, half_up, place, projects_level, skill_criteria, years_in_role, years_level

TODAY = date(2026, 12, 22)


def job(start, end, years_stated=0):
    return {"start": start, "end": end, "years_stated": years_stated}


def years(*jobs):
    return years_in_role(jobs, TODAY)


assert years(job("2021-01", "2021-12")) == 1
assert years(job("2021", "2023")) == 2
assert years(job("2025-01", "present")) == 2
assert years(job("2020-01", "2021-12"), job("2021-01", "2022-12")) == 3  # overlap counts once
assert years(job("", "", 3)) == 3
assert years(job("2021-01", "2021-12"), job("", "", 9)) == 1  # dates win over a stated number
assert years(job("2024-01", "")) == 0  # a missing end date is not guessed
assert years() == 0
assert [years_level(y) for y in (0, 0.9, 1, 2, 3, 4.9, 5)] == [1, 1, 2, 3, 4, 4, 5]
assert [projects_level(n) for n in range(6)] == [1, 2, 3, 4, 4, 5]
assert certificate_level("Amazon Web Services", "2025-01", TODAY) == 5
assert certificate_level("AWS", "2020-12", TODAY) == 3  # 5 x 3/6 = 2.5, rounded to 3
assert certificate_level("Coursera", "2025", TODAY) == 3
assert certificate_level("Laws Academy", "2025", TODAY) == 1  # AWS inside another word does not count
assert half_up(2.5) == 3

for role in SETTINGS["roles"]:
    ids = [c["id"] for c in skill_criteria(role)] + ["years", "projects", "certificate"] + [t["id"] for t in SETTINGS["traits"]]
    for level, zone in ((5, "Ready"), (3, "Not ready")):
        p = place(role, [{"criterion": i, "level": level} for i in ids])
        assert p == {"competence": level, "willingness": level, "x": level, "y": level, "zone": zone, "estimated": []}

# By hand: (5x0.41 + 4x0.38 + 4x0.38 + 3x0.36 + 3x0.27) / 1.80 = 6.98 / 1.80 = 3.88
w = {"conscientiousness": 5, "extraversion": 4, "openness": 4, "emotional_stability": 3, "agreeableness": 3}
assert place("QA tester", [{"criterion": k, "level": v} for k, v in w.items()])["willingness"] == 3.88
# Every document type is optional: an axis without data is neutral and marked, not low
cv = [{"criterion": c["id"], "level": 5} for c in skill_criteria("QA tester")] + [{"criterion": i, "level": 5} for i in ("years", "projects")]
p = place("QA tester", cv)
assert (p["willingness"], p["estimated"]) == (3, ["willingness"]) and p["competence"] > 4
p = place("QA tester", [{"criterion": k, "level": v} for k, v in w.items()])
assert (p["competence"], p["estimated"]) == (3, ["competence"])
p = place("QA tester", [{"criterion": "certificate", "level": 5}])
assert p["estimated"] == ["competence", "willingness"] and 3 < p["competence"] < 4
print("PASS  Scoring rules and SAW")
