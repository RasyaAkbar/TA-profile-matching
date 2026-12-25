"""The pages. Slow AI work runs in the background, and the page refreshes itself until it is done."""
import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, redirect, render_template, request, url_for

from . import db
from .ai import DATA_RULE, MAX_CHARS, TEXT, UserError, ask_json, in_text, obj, question_on_topic
from .assess import TYPES, assess
from .files import ALLOWED, is_recording, to_text
from .score import SETTINGS, place, zone

recruitment = Blueprint("recruitment", __name__, url_prefix="/recruitment", template_folder="templates")
recruitment.record_once(lambda setup: db.start())
worker = ThreadPoolExecutor(max_workers=1)  # one AI job at a time, so the graphics card is not overloaded
log = logging.getLogger(__name__)

TYPE_NAMES = {"cv": "CV", "linkedin": "LinkedIn", "portfolio": "Portfolio", "certificate": "Certificate", "interview": "Interview"}
REFUSAL = "I can only discuss the candidates in the documents you added. Try asking about their skills, experience, certificates, or interview."


def code(candidate_id):
    return f"C{candidate_id:02d}"


def now():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def problem(message, back):
    """Tells the user what went wrong, with a link back."""
    return render_template("recruitment/problem.html", message=message, back=back), 400


def background(job, on_error):
    """Runs job() in the background. on_error(message) saves what went wrong."""
    def wrapped():
        try:
            job()
        except UserError as e:
            on_error(str(e))
        except Exception:
            log.exception("Background job failed")
            on_error("Something went wrong. Try again.")
    worker.submit(wrapped)


# ---------- Reading the saved data ----------
def get_document(document_id):
    d = db.row("SELECT * FROM documents WHERE id = ?", document_id) or abort(404)
    d["ratings"] = db.rows("SELECT * FROM ratings WHERE document_id = ? ORDER BY id", document_id)
    for r in d["ratings"]:
        r["quotes"] = json.loads(r["quotes"])
        r["flagged"] = not r["verified"] and not r["reviewed"]
    d["flagged"] = sum(r["flagged"] for r in d["ratings"])
    d["type_name"] = TYPE_NAMES[d["type"]]
    return d


def get_candidate(candidate_id):
    c = db.row("SELECT * FROM candidates WHERE id = ?", candidate_id) or abort(404)
    c["code"] = code(c["id"])
    c["documents"] = [get_document(d["id"]) for d in db.rows("SELECT id FROM documents WHERE candidate_id = ? ORDER BY id", candidate_id)]
    done = [d for d in c["documents"] if d["status"] == "done"]
    ratings = [r for d in done for r in d["ratings"]]
    flagged = sum(d["flagged"] for d in done)

    c["blocked"] = ("Add at least one document of any type first." if not done
                    else f"Check the flagged levels first ({flagged} left)." if flagged else None)
    c["point"] = None if c["blocked"] else place(c["role"], ratings)
    c["levels"] = json.dumps([[r["id"], r["level"]] for r in ratings])
    c["summary_outdated"] = bool(c["summary"]) and c["summary_levels"] != c["levels"]
    c["summary_quotes"] = json.loads(c["summary_quotes"] or "[]")
    c["text"] = "\n".join(d["text"] for d in done)
    return c


def all_candidates():
    return [get_candidate(c["id"]) for c in db.rows("SELECT id FROM candidates ORDER BY id")]


def context(c):
    """The documents as the AI sees them. File names are left out, because they can contain a real name."""
    parts = []
    for d in c["documents"]:
        if d["status"] == "done":
            levels = "\n".join(f"{r['label']}: level {r['level']} of 5. {r['detail']}" for r in d["ratings"])
            parts.append(f'<document type="{d["type_name"]}">\n{d["text"]}\n<levels>\n{levels}\n</levels>\n</document>')
    return "\n".join(parts)


def checked(quotes, text):
    return json.dumps([{"text": q, "verified": in_text(q, text)} for q in quotes])


# ---------- Start and candidates ----------
@recruitment.get("/")
def start():
    return render_template("recruitment/start.html")


@recruitment.get("/candidates")
def index():
    return render_template("recruitment/index.html", candidates=all_candidates(), roles=SETTINGS["roles"])


@recruitment.post("/candidates")
def create_candidate():
    role = request.form.get("role")
    if role not in SETTINGS["roles"] or not request.form.get("consent"):
        return problem("Choose a role and confirm the written consent of the candidate.", url_for(".index"))
    new = db.run("INSERT INTO candidates (role, consent_at) VALUES (?, ?)", role, now())
    return redirect(url_for(".candidate", candidate_id=new))


@recruitment.get("/candidates/<int:candidate_id>")
def candidate(candidate_id):
    c = get_candidate(candidate_id)
    working = c["status"] == "working" or any(d["status"] == "working" for d in c["documents"])
    return render_template("recruitment/candidate.html", c=c, types=TYPE_NAMES, accept=",".join(sorted(ALLOWED)), refresh=working)


@recruitment.post("/candidates/<int:candidate_id>/delete")
def delete_candidate(candidate_id):
    db.run("DELETE FROM candidates WHERE id = ?", candidate_id)
    return redirect(url_for(".index"))


# ---------- Documents ----------
@recruitment.post("/candidates/<int:candidate_id>/documents")
def add_document(candidate_id):
    c = get_candidate(candidate_id)
    back = url_for(".candidate", candidate_id=candidate_id)
    file, kind = request.files.get("file"), request.form.get("type")
    if not file or not file.filename or kind not in TYPES:
        return problem("Choose a file and a document type.", back)
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED:
        return problem(f"{ext or 'These'} files are not supported.", back)
    recording = is_recording(file.filename)
    if recording and kind != "interview":
        return problem("A recording can only be an interview.", back)

    path = db.UPLOADS / (uuid.uuid4().hex + ext)
    file.save(path)
    document_id = db.run("INSERT INTO documents (candidate_id, name, type, status) VALUES (?, ?, ?, 'working')", candidate_id, file.filename, kind)

    def job():
        try:
            text = to_text(path)
        finally:
            path.unlink(missing_ok=True)  # NFR-04: the recording is deleted after transcription
        if recording:  # a person checks the transcript before the AI rates it
            db.run("UPDATE documents SET text = ?, status = 'transcript' WHERE id = ?", text, document_id)
        else:
            db.save_ratings(document_id, text, assess(kind, text, c["role"]))

    background(job, lambda message: db.run("UPDATE documents SET status = 'error', error = ? WHERE id = ?", message, document_id))
    return redirect(back)


@recruitment.get("/documents/<int:document_id>")
def document(document_id):
    d = get_document(document_id)
    return render_template("recruitment/document.html", d=d, code=code(d["candidate_id"]), refresh=d["status"] == "working")


@recruitment.post("/documents/<int:document_id>/assess")
def assess_transcript(document_id):
    d = get_document(document_id)
    text = request.form.get("text", "")
    if d["status"] == "transcript":
        role = db.row("SELECT role FROM candidates WHERE id = ?", d["candidate_id"])["role"]
        db.run("UPDATE documents SET text = ?, status = 'working', error = NULL WHERE id = ?", text, document_id)
        # If it fails, the corrected transcript is kept so it can be tried again
        background(lambda: db.save_ratings(document_id, text, assess(d["type"], text, role)),
                   lambda message: db.run("UPDATE documents SET status = 'transcript', error = ? WHERE id = ?", message, document_id))
    return redirect(url_for(".document", document_id=document_id))


@recruitment.post("/documents/<int:document_id>/delete")
def delete_document(document_id):
    d = get_document(document_id)
    db.run("DELETE FROM documents WHERE id = ?", document_id)
    return redirect(url_for(".candidate", candidate_id=d["candidate_id"]))


# ---------- PM correction and change log (FR-07) ----------
@recruitment.post("/ratings/<int:rating_id>")
def correct(rating_id):
    r = db.row("SELECT r.*, d.type, d.candidate_id FROM ratings r JOIN documents d ON d.id = r.document_id WHERE r.id = ?", rating_id) or abort(404)
    level = request.form.get("level", type=int)
    if level not in (1, 2, 3, 4, 5):
        abort(400)
    with db.connect() as con:
        con.execute("UPDATE ratings SET level = ?, reviewed = 1 WHERE id = ?", (level, rating_id))
        # Keeping a level is logged too, as a change from n to n
        con.execute("INSERT INTO changes (at, candidate, document, label, ai_level, old_level, new_level, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (now(), code(r["candidate_id"]), TYPE_NAMES[r["type"]], r["label"], r["ai_level"], r["level"], level,
                     request.form.get("reason", "").strip()[:300]))
    return redirect(url_for(".document", document_id=r["document_id"]))


@recruitment.get("/log")
def change_log():
    levels = db.rows("SELECT ai_level, level FROM ratings")
    agreement = {
        "total": len(levels),
        "same": sum(r["ai_level"] == r["level"] for r in levels),
        "within_one": sum(abs(r["ai_level"] - r["level"]) <= 1 for r in levels),
    }
    return render_template("recruitment/log.html", changes=db.rows("SELECT * FROM changes ORDER BY id DESC"), agreement=agreement)


# ---------- Summary and matrix (FR-08) ----------
@recruitment.post("/candidates/<int:candidate_id>/summary")
def summarize(candidate_id):
    """The AI writes the summary. The position in the matrix comes from SAW, not from the AI."""
    c = get_candidate(candidate_id)
    back = url_for(".candidate", candidate_id=candidate_id)
    if c["blocked"] or c["status"] == "working":
        return problem(c["blocked"] or "The summary is already being written.", back)
    db.run("UPDATE candidates SET status = 'working', error = NULL WHERE id = ?", candidate_id)

    def job():
        docs = context(c)
        if len(docs) > MAX_CHARS:
            raise UserError("There is too much text to summarize. Remove a document and try again.")
        estimated = c["point"]["estimated"]
        about = "main strengths, main gaps, and how willing the candidate seems to be"
        if estimated:
            about = (f"only what the documents show. There is no data about the {' and '.join(estimated)} of the candidate: "
                     "say that this was not assessed and do not guess it")
        # The zone rests on a neutral level when an axis is estimated, so the AI should not treat it as a fact
        position = f'The candidate is in the zone "{c["point"]["zone"]}" for' if not estimated else "The candidate applies for"
        r = ask_json(
            f"You summarize one job candidate for a project manager, in {SETTINGS['summaryLanguage']}. Write 3 to 4 short sentences: {about}. "
            "The levels were checked by the project manager, so do not contradict them. "
            "Do not name the candidate and do not decide whether to hire. Never mention gender, age, religion, or ethnicity. "
            f"Give 2 to 4 quotes copied word for word from the documents. {DATA_RULE}",
            f"{position} the role of {c['role']}.\n{docs}",
            obj(summary={"type": "string", "minLength": 1}, quotes={"type": "array", "items": TEXT}),
            lambda r: all(in_text(q, c["text"]) for q in r["quotes"]))
        db.run("UPDATE candidates SET summary = ?, summary_quotes = ?, summary_levels = ?, status = 'idle' WHERE id = ?",
               r["summary"], checked(r["quotes"], c["text"]), c["levels"], candidate_id)

    background(job, lambda message: db.run("UPDATE candidates SET status = 'error', error = ? WHERE id = ?", message, candidate_id))
    return redirect(back)


@recruitment.get("/matrix")
def matrix():
    weight = min(100, max(0, request.args.get("weight", 50, type=int)))  # weight of competence in %, the rest is willingness
    placed = [c for c in all_candidates() if c["summary"] and c["point"]]
    for c in placed:
        c["total"] = round((c["point"]["competence"] * weight + c["point"]["willingness"] * (100 - weight)) / 100, 2)  # Equation II-5
    placed.sort(key=lambda c: -c["total"])
    grid = [{"y": y, "cells": [{"zone": zone(x, y), "candidates": [c for c in placed if (c["point"]["x"], c["point"]["y"]) == (x, y)]}
                               for x in range(1, 6)]} for y in range(5, 0, -1)]
    return render_template("recruitment/matrix.html", grid=grid, placed=placed, weight=weight)


# ---------- Chat ----------
@recruitment.get("/candidates/<int:candidate_id>/chat")
def chat(candidate_id):
    messages = db.rows("SELECT * FROM messages WHERE candidate_id = ? ORDER BY id", candidate_id)
    for m in messages:
        m["quotes"] = json.loads(m["quotes"])
    return render_template("recruitment/chat.html", c=get_candidate(candidate_id), messages=messages,
                           refresh=any(m["status"] == "working" for m in messages))


@recruitment.post("/candidates/<int:candidate_id>/chat")
def ask_question(candidate_id):
    c = get_candidate(candidate_id)
    question = request.form.get("question", "").strip()[:1000]
    if not question or not c["text"]:
        return problem("Add and read a document first, then type a question.", url_for(".chat", candidate_id=candidate_id))
    recent = db.rows("SELECT question, answer FROM messages WHERE candidate_id = ? AND status = 'done' ORDER BY id DESC LIMIT 3", candidate_id)[::-1]
    message_id = db.run("INSERT INTO messages (candidate_id, question, status) VALUES (?, ?, 'working')", candidate_id, question)
    others = "\n".join(f"{o['code']} ({o['role']}): competence {o['point']['competence']}, willingness {o['point']['willingness']}, "
                       f"{o['point']['zone']}. "
                       f"{'Not assessed, neutral level used: ' + ', '.join(o['point']['estimated']) + '. ' if o['point']['estimated'] else ''}{o['summary']}" for o in all_candidates() if o["id"] != candidate_id and o["summary"] and o["point"])

    def finish(status, answer, quotes="[]"):
        db.run("UPDATE messages SET status = ?, answer = ?, quotes = ? WHERE id = ?", status, answer, quotes, message_id)

    def job():
        docs = context(c)
        if len(docs) + len(others) + sum(len(m["question"] + m["answer"]) for m in recent) > MAX_CHARS:
            raise UserError("There is too much text for the chat. Remove a document and ask again.")
        if not question_on_topic(question, recent[-1]["question"] if recent else None):
            return finish("refused", REFUSAL)
        r = ask_json(
            f"You help a project manager discuss job candidates. The open candidate is {c['code']}, for the role of {c['role']}. "
            "Use only the information below. If it does not contain the answer, say so and give no quotes. Be brief and answer in the language of the question. "
            f"Support claims about {c['code']} with quotes copied word for word from the documents. Never judge by gender, age, religion, or ethnicity. "
            f"The project manager makes the final choice and sets the levels, not you. {DATA_RULE}\n{docs}\n"
            f"<other_candidates>\n{others or 'none'}\n</other_candidates>",
            question, obj(answer={"type": "string", "minLength": 1}, quotes={"type": "array", "items": TEXT}),
            lambda r: all(in_text(q, c["text"]) for q in r["quotes"]),
            [m for old in recent for m in ({"role": "user", "content": old["question"]}, {"role": "assistant", "content": old["answer"]})])
        finish("done", r["answer"], checked(r["quotes"], c["text"]))

    background(job, lambda message: finish("error", message))
    return redirect(url_for(".chat", candidate_id=candidate_id))
