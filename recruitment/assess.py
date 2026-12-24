"""Turns one document into ratings. Each rating is a dict with:
criterion, label, detail, quotes, verified, level"""
import re

from .ai import DATA_RULE, LEVEL, MAX_CHARS, TEXT, UserError, array, ask_json, document_on_topic, in_text, obj
from .score import SETTINGS, certificate_level, projects_level, skill_criteria, years_in_role, years_level

RULES = f"Copy every quote word for word from the document. Never guess. {DATA_RULE}"


def _wrap(text):
    return f"<document>\n{text}\n</document>"


def _all_in(quotes, text):
    return all(in_text(q, text) for q in quotes)


def _years_in_text(dates, text):
    """A date the AI made up would change the level, so every year must also be in the document."""
    return all(y in text for y in re.findall(r"\d{4}", dates))


def _when(job):
    if job["start"] or job["end"]:
        return f"{job['start'] or '?'} to {job['end'] or '?'}"
    return f"{job['years_stated']} years stated" if job["years_stated"] else "no dates"


def _competence(text, role):
    criteria = skill_criteria(role)
    skills = ask_json(
        f"You assess a candidate for the role of {role}. For each criterion, first copy the quote that proves it, then give a level. "
        f"Levels: {SETTINGS['skillRubric']}. If there is no evidence, use an empty quote and level 1. "
        f"Criteria: {'; '.join(c['id'] + ' = ' + c['label'] for c in criteria)}. {RULES}",
        _wrap(text), obj(**{c["id"]: obj(quote=TEXT, level=LEVEL) for c in criteria}),
        lambda r: all(not a["quote"].strip() or in_text(a["quote"], text) for a in (r[c["id"]] for c in criteria)))

    history = ask_json(
        f"You extract the work history of a candidate for the role of {role}. "
        'jobs: every job, with start and end as YYYY-MM, or YYYY if no month is given, or "present"; use an empty string if a date is not written. '
        f"same_role is true only if the job is the same kind of work as {role}. "
        'years_stated is the number of years only if the document states it in words, such as "3 years of experience", otherwise 0. '
        "If the document states years of experience without listing jobs, add one job for it. "
        f"projects: every web or mobile project, once each. {RULES}",
        _wrap(text), obj(
            jobs=array(title=TEXT, same_role={"type": "boolean"}, start=TEXT, end=TEXT,
                       years_stated={"type": "number", "minimum": 0, "maximum": 50}, quote=TEXT),
            projects=array(name=TEXT, quote=TEXT)),
        lambda r: _all_in([x["quote"] for x in r["jobs"] + r["projects"]], text))

    ratings = []
    for c in criteria:
        quote, level = skills[c["id"]]["quote"], skills[c["id"]]["level"]
        if quote.strip():
            ratings.append(dict(criterion=c["id"], label=c["label"], detail="", quotes=[quote], verified=in_text(quote, text), level=level))
        else:
            ratings.append(dict(criterion=c["id"], label=c["label"], detail="No evidence found", quotes=[], verified=True, level=1))

    jobs = [j for j in history["jobs"] if j["same_role"]]
    years = years_in_role(jobs)
    detail = f"{years} years as {role}"
    if jobs:
        detail += ": " + ", ".join(f"{j['title']} ({_when(j)})" for j in jobs)
    quotes = [j["quote"] for j in jobs]
    ratings.append(dict(criterion="years", label="Years of experience", detail=detail, quotes=quotes, level=years_level(years),
                        verified=_all_in(quotes, text) and all(_years_in_text(j["start"] + " " + j["end"], text) for j in jobs)))

    projects = history["projects"]
    detail = f"{len(projects)} found"
    if projects:
        detail += ": " + ", ".join(p["name"] for p in projects)
    quotes = [p["quote"] for p in projects]
    ratings.append(dict(criterion="projects", label="Similar projects", detail=detail, quotes=quotes,
                        level=projects_level(len(projects)), verified=_all_in(quotes, text)))
    return ratings


def _certificate(text, role):
    found = ask_json(
        "Extract every certificate: its name, the issuer, and the issue date as YYYY-MM, or YYYY if no month is given. "
        f"Use an empty string for a date that is not written. {RULES}",
        _wrap(text), obj(certificates=array(name=TEXT, issuer=TEXT, date=TEXT, quote=TEXT)),
        lambda r: _all_in([c["quote"] for c in r["certificates"]], text))["certificates"]
    if not found:
        raise UserError("No certificate was found in this document.")
    return [dict(criterion="certificate", label=c["name"], detail=f"{c['issuer'] or 'Unknown issuer'}, {c['date'] or 'no date'}",
                 quotes=[c["quote"]], level=certificate_level(c["issuer"], c["date"]),
                 verified=in_text(c["quote"], text) and in_text(c["issuer"], text) and _years_in_text(c["date"], text))
            for c in found]


def _interview(text, role):
    traits = SETTINGS["traits"]
    r = ask_json(
        "You rate a job candidate on the Big Five from an interview transcript. For each trait, first copy the quote from the candidate "
        "that shows it, then give a level from 1 (very low) to 5 (very high). Use only what the candidate says, never what the interviewer says. "
        f"If there is no evidence for a trait, use an empty quote and level 3. Traits: {'; '.join(t['id'] + ' = ' + t['rubric'] for t in traits)}. {RULES}",
        _wrap(text), obj(**{t["id"]: obj(quote=TEXT, level=LEVEL) for t in traits}),
        lambda r: all(in_text(r[t["id"]]["quote"], text) for t in traits))
    ratings = []
    for t in traits:
        quote = r[t["id"]]["quote"]
        # A trait without evidence stays unverified, so the PM has to look at it
        ratings.append(dict(criterion=t["id"], label=t["label"], detail="" if quote.strip() else "No evidence found",
                            quotes=[quote] if quote.strip() else [], verified=in_text(quote, text), level=r[t["id"]]["level"]))
    return ratings


TYPES = {"cv": _competence, "linkedin": _competence, "portfolio": _competence, "certificate": _certificate, "interview": _interview}


def assess(kind, text, role):
    if not text.strip():
        raise UserError("No text found. If this is a scanned PDF, upload a screenshot of it instead.")
    if len(text) > MAX_CHARS:
        raise UserError("This document is too long for the AI. Split it into smaller files.")
    # TODO: anonymize `text` here before it goes to the AI
    if not document_on_topic(text):
        raise UserError("This does not look like a candidate document, so the AI did not assess it.")
    return TYPES[kind](text, role)
