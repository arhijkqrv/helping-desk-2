"""The work of the desk: request queue, conversations, ready answers, FAQ editor,
analytics and the AI model page. Sign-in and accounts are in app/routes_accounts.py."""

import json
import sqlite3

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

from app import accounts, analytics, attachments, config, db, desk_queue, faq, i18n, routing, services, translate
from app.accounts import require_admin, require_staff
from app.ai import classifier, llm, pipeline, quality
from app.schemas import AssignIn, ClassifyIn, FaqIn, RequestPatch, RoutingIn, StaffMessageIn, TemplateIn
from app.security import rate_limit

router = APIRouter(prefix="/api")


# -------------------------------------------------------------------- requests
def load_request(conn: sqlite3.Connection, request_id: int, staff: dict) -> sqlite3.Row:
    """Staff can only touch the requests of their own department; an admin can touch all."""
    row = services.get_request(conn, request_id)
    if row is None or not (staff["isAdmin"] or row["department"] == staff["department"]):
        raise HTTPException(status_code=404, detail="Request not found.")
    return row


@router.get("/department/requests")
def list_requests(status: str = "all", order: str = "newest", priority: str = "", owner: str = "",
                  department: str = "", q: str = "", page: int = Query(1, ge=1),
                  staff: dict = Depends(require_staff),
                  conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """One page of the queue with its filters (app/desk_queue.py). Without parameters: every
    request of the department, newest first."""
    return desk_queue.build(conn, staff, status=status, order=order, priority=priority, owner=owner,
                            department=department, search=q, page=page)


@router.get("/department/requests/{request_id}/events")
def request_events(request_id: int, request: Request, staff: dict = Depends(require_staff),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> list[dict]:
    """The history of a request, in the language of the page."""
    load_request(conn, request_id, staff)
    language = i18n.language_of(request)
    events = conn.execute(
        "SELECT kind, actor, message, public, created_at FROM request_events WHERE request_id = ? ORDER BY created_at, id",
        (request_id,)).fetchall()
    return [{"kind": e["kind"], "actor": i18n.translate(e["actor"], language),
             "message": i18n.translate(e["message"], language),
             "public": bool(e["public"]), "at": e["created_at"]} for e in events]


@router.patch("/department/requests/{request_id}")
def update_request(request_id: int, payload: RequestPatch, background: BackgroundTasks,
                   staff: dict = Depends(require_staff),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Change status, priority or department. Corrections are kept as feedback for retraining."""
    row = load_request(conn, request_id, staff)
    try:
        updated, notices = services.update_request(
            conn, row, staff["name"], status=payload.status,
            priority=payload.priority, department=payload.department, staff_id=staff["id"])
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    if notices:
        background.add_task(services.notify_after_update, request_id, notices)
    return {"success": True,
            "request": services.staff_view(updated, db.utcnow(), names=services.staff_names(conn))}


@router.post("/department/requests/{request_id}/assign")
def assign_request(request_id: int, payload: AssignIn, background: BackgroundTasks,
                   staff: dict = Depends(require_staff),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Give the request to a colleague, take it yourself or (staffId null) set it free."""
    row = load_request(conn, request_id, staff)
    assignee = None
    if payload.staffId is not None:
        assignee = accounts.get(conn, payload.staffId)
        if assignee is None or not accounts.can_sign_in(assignee):
            raise HTTPException(status_code=400, detail="This account does not exist or is switched off.")
    try:
        updated, notices = services.assign_request(conn, row, staff["name"], assignee, by_id=staff["id"])
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    if notices:
        background.add_task(services.notify_after_update, request_id, notices)
    return {"success": True,
            "request": services.staff_view(updated, db.utcnow(), names=services.staff_names(conn))}


# ---------------------------------------------------------------- conversation
@router.get("/department/requests/{request_id}/messages")
def request_messages(request_id: int, request: Request, staff: dict = Depends(require_staff),
                     conn: sqlite3.Connection = Depends(db.get_db)) -> list[dict]:
    """The whole conversation, including internal notes."""
    row = load_request(conn, request_id, staff)
    return services.list_messages(conn, row, for_student=False, language=i18n.language_of(request))


@router.post("/department/requests/{request_id}/messages", dependencies=[Depends(rate_limit("reply"))])
def reply(request_id: int, payload: StaffMessageIn, background: BackgroundTasks, request: Request,
          staff: dict = Depends(require_staff),
          conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Answer the student or leave an internal note; optionally change the status."""
    row = load_request(conn, request_id, staff)
    try:
        updated, notices = services.staff_reply(
            conn, row, staff["name"], payload.body, internal=payload.internal, then=payload.then,
            staff_id=staff["id"])
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    if notices:
        background.add_task(services.notify_after_update, request_id, notices)
    return {"success": True, "messages": services.list_messages(conn, updated, for_student=False,
                                                                language=i18n.language_of(request))}


@router.post("/department/requests/{request_id}/files", dependencies=[Depends(rate_limit("reply"))])
def staff_file(request_id: int, background: BackgroundTasks, request: Request, internal: bool = False,
               then: str | None = None, quiet: bool = False,
               upload: tuple[str, bytes] = Depends(attachments.read_upload),
               staff: dict = Depends(require_staff), conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Attach a file to the answer (or to an internal note). `then` and `quiet` work as for a
    text answer: the status after sending; quiet=1 = no extra email for the same answer."""
    row = load_request(conn, request_id, staff)
    try:
        updated, notices = services.attach_file(conn, row, "staff", *upload, staff_name=staff["name"],
                                                staff_id=staff["id"], internal=internal, then=then)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    if notices and not quiet:
        background.add_task(services.notify_after_update, request_id, notices)
    return {"success": True, "messages": services.list_messages(conn, updated, for_student=False,
                                                                language=i18n.language_of(request))}


@router.get("/department/requests/{request_id}/files/{message_id}")
def staff_file_download(request_id: int, message_id: int, staff: dict = Depends(require_staff),
                        conn: sqlite3.Connection = Depends(db.get_db)):
    """A file of the conversation, for the staff who can see the request."""
    row = load_request(conn, request_id, staff)
    return attachments.download(conn, row["id"], message_id, for_student=False)


# ---------------------------------------------------------------- ready answers
def template_view(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "title": row["title"], "language": row["language"], "body": row["body"],
            "department": row["department"], "common": row["department"] is None}


@router.get("/templates")
def list_templates(staff: dict = Depends(require_staff),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> list[dict]:
    """Templates for everybody plus the department's own. An admin sees all of them."""
    if staff["isAdmin"]:
        rows = conn.execute("SELECT * FROM reply_templates ORDER BY language, title").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM reply_templates WHERE department IS NULL OR department = ? ORDER BY language, title",
            (staff["department"],)).fetchall()
    return [template_view(row) for row in rows]


@router.post("/templates")
def create_template(payload: TemplateIn, staff: dict = Depends(require_staff),
                    conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Staff add templates for their department; an admin adds templates for everybody."""
    department = None if staff["isAdmin"] else staff["department"]
    if payload.common and not staff["isAdmin"]:
        raise HTTPException(status_code=403, detail="Only the admin can add templates for all departments.")
    cursor = conn.execute(
        "INSERT INTO reply_templates (department, language, title, body, created_at) VALUES (?, ?, ?, ?, ?)",
        (department, payload.language, payload.title, payload.body, db.to_iso(db.utcnow())))
    conn.commit()
    row = conn.execute("SELECT * FROM reply_templates WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return template_view(row)


def load_template(conn: sqlite3.Connection, template_id: int, staff: dict) -> sqlite3.Row:
    """A department changes its own templates; the admin changes every template."""
    row = conn.execute("SELECT * FROM reply_templates WHERE id = ?", (template_id,)).fetchone()
    if row is None or not (staff["isAdmin"] or row["department"] == staff["department"]):
        raise HTTPException(status_code=404, detail="Template not found.")
    return row


@router.put("/templates/{template_id}")
def update_template(template_id: int, payload: TemplateIn, staff: dict = Depends(require_staff),
                    conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Fix a typo without deleting the template: the title, language and text change, the
    department it belongs to stays."""
    load_template(conn, template_id, staff)
    conn.execute("UPDATE reply_templates SET title = ?, language = ?, body = ? WHERE id = ?",
                 (payload.title, payload.language, payload.body, template_id))
    conn.commit()
    return template_view(load_template(conn, template_id, staff))


@router.delete("/templates/{template_id}")
def delete_template(template_id: int, staff: dict = Depends(require_staff),
                    conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    load_template(conn, template_id, staff)
    conn.execute("DELETE FROM reply_templates WHERE id = ?", (template_id,))
    conn.commit()
    return {"success": True}


# ------------------------------------------------------------------------- FAQ
def load_article(conn: sqlite3.Connection, article_id: int, staff: dict) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM faq_articles WHERE id = ?", (article_id,)).fetchone()
    if row is None or not faq.can_manage(staff, row["category"]):
        raise HTTPException(status_code=404, detail="Answer not found.")
    return row


@router.get("/faq/manage")
def manage_faq(staff: dict = Depends(require_staff),
               conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The answers this account looks after, with their statistics (also the hidden ones)."""
    rows = conn.execute("SELECT * FROM faq_articles ORDER BY category, language, id").fetchall()
    categories = [category for category in config.CATEGORIES if faq.can_manage(staff, category)]
    return {
        "articles": [faq.article_view(row, for_staff=True) for row in rows if row["category"] in categories],
        "categories": categories,
        "languages": config.LANGUAGES,
        "translation": translate.available(),     # the "Translate" button of the editor
    }


@router.post("/faq")
def create_faq(payload: FaqIn, staff: dict = Depends(require_staff),
               conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    if not faq.can_manage(staff, payload.category):
        raise HTTPException(status_code=403, detail="You can only add answers for your own department.")
    row = faq.create(conn, staff["name"], **payload.model_dump())
    return faq.article_view(row, for_staff=True)


@router.put("/faq/{article_id}")
def update_faq(article_id: int, payload: FaqIn, staff: dict = Depends(require_staff),
               conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    load_article(conn, article_id, staff)
    if not faq.can_manage(staff, payload.category):
        raise HTTPException(status_code=403, detail="You can only keep answers in your own department.")
    return faq.article_view(faq.update(conn, article_id, **payload.model_dump()), for_staff=True)


@router.delete("/faq/{article_id}")
def delete_faq(article_id: int, staff: dict = Depends(require_staff),
               conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    load_article(conn, article_id, staff)
    faq.delete(conn, article_id)
    return {"success": True}


@router.post("/faq/{article_id}/translate")
def translate_faq(article_id: int, staff: dict = Depends(require_staff),
                  conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Machine translation of an answer into the languages it does not have yet (app/translate.py).
    A translation gets the "Published" mark of the answer it was made from: a published answer
    gets published translations, a hidden one hidden translations."""
    row = load_article(conn, article_id, staff)
    if row["translated_from"] is not None:
        raise HTTPException(status_code=400,
                            detail="This answer is a machine translation. Translate the original answer instead.")
    if not translate.available():
        raise HTTPException(status_code=503,
                            detail="Machine translation is not installed on this computer. See the README.")
    have = faq.languages_with(conn, row)
    created = []
    for language in config.LANGUAGES:
        if language in have:
            continue
        try:
            question = translate.translate(row["question"], row["language"], language)
            answer = translate.translate(row["answer"], row["language"], language)
        except translate.TranslationError:
            raise HTTPException(status_code=500,
                                detail="Machine translation failed. Try again or translate by hand.") from None
        created.append(faq.create(
            conn, staff["name"], category=row["category"], language=language,
            question=question[:config.FAQ_QUESTION_MAX], answer=answer[:config.FAQ_ANSWER_MAX],
            published=bool(row["published"]), translated_from=row["id"]))
    return {"created": [faq.article_view(new, for_staff=True) for new in created]}


# ------------------------------------------------------------------- analytics
@router.get("/analytics")
def get_analytics(days: int = Query(30, ge=1, le=365), department: str | None = None,
                  staff: dict = Depends(require_staff),
                  conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Staff see the numbers of their department; an admin sees everything or one department."""
    scope = (department or None) if staff["isAdmin"] else staff["department"]
    return analytics.build(conn, days, scope)


@router.get("/notifications")
def list_notifications(staff: dict = Depends(require_admin),
                       conn: sqlite3.Connection = Depends(db.get_db)) -> list[dict]:
    rows = conn.execute(
        "SELECT request_id, recipient, subject, status, error, created_at FROM notifications "
        "ORDER BY id DESC LIMIT 30").fetchall()
    return [{"requestId": r["request_id"], "recipient": r["recipient"], "subject": r["subject"],
             "status": r["status"], "error": r["error"], "at": r["created_at"]} for r in rows]


# ------------------------------------------------------------ routing (admin)
@router.get("/routing")
def get_routing(admin: dict = Depends(require_admin)) -> dict:
    return routing.view(classifier.meta()["threshold"])


@router.put("/routing")
def update_routing(payload: RoutingIn, admin: dict = Depends(require_admin),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """User story 3: an admin decides which department gets which category, how the
    departments are called and when a request goes to a person first."""
    try:
        routing.save(conn, admin["name"], rules=payload.rules, labels=payload.labels,
                     triage=payload.triageDepartment, threshold=payload.threshold)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    return routing.view(classifier.meta()["threshold"])


# -------------------------------------------------------------------- AI model
@router.get("/model")
def model_info(request: Request, staff: dict = Depends(require_staff)) -> dict:
    """Model card: how the model was trained and how good it is. The workflows and the
    automations are described in the language of the page."""
    metrics = json.loads(config.METRICS_PATH.read_text(encoding="utf-8")) \
        if config.METRICS_PATH.exists() else None
    language = i18n.language_of(request)
    workflows = {key: {"label": i18n.translate(flow["label"], language),
                       "description": i18n.translate(flow["description"], language),
                       "actions": [i18n.translate(action, language) for action in flow["actions"]]}
                 for key, flow in config.WORKFLOWS.items()}
    automations = [{"when": i18n.translate(rule["when"], language), "then": i18n.translate(rule["then"], language)}
                   for rule in config.AUTOMATIONS]
    return {
        "meta": classifier.meta(),
        "threshold": classifier.threshold(),
        "llmEnabled": llm.enabled(),
        "llmModel": config.OPENAI_MODEL if llm.enabled() else None,
        "categories": config.CATEGORIES,
        "priorities": config.PRIORITIES,
        "slaHours": config.SLA_HOURS,
        "workHours": [config.whole(hour) for hour in config.WORK_HOURS],
        "workflows": workflows,
        "automations": automations,
        "metrics": metrics,
        "textCheck": quality.report(),
    }


@router.post("/model/classify", dependencies=[Depends(rate_limit("classify"))])
def classify(payload: ClassifyIn, staff: dict = Depends(require_staff)) -> dict:
    """Try the model on any text without creating a request."""
    result = pipeline.triage(payload.text).as_dict()
    result["unclear"] = quality.looks_unclear(payload.text)    # a student would be asked to rewrite it
    # as on a request card: a text that is not real words has no language
    result["languageLabel"] = ("Language not recognised" if result["unclear"]
                               else config.LANGUAGES.get(result["language"], result["language"]))
    result["departmentLabel"] = routing.label(result["department"])
    result["workflowLabel"] = config.WORKFLOWS[result["workflow"]]["label"]
    result["threshold"] = classifier.threshold()
    return result
