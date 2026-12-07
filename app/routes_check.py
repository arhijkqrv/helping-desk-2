"""The System check page for the defense (Sprint 7): step-by-step examples (app/examples.py) and
the automatic end-to-end check with training defects (app/system_check.py).

Only an admin opens it, and only while DEMO_MODE is on: on a published site these addresses
answer "Not found"."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request

from app import config, db, examples, i18n, system_check
from app.accounts import require_admin
from app.schemas import NextStepIn, SystemCheckIn


def demo_only() -> None:
    if not config.DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not found.")


router = APIRouter(prefix="/api/check", dependencies=[Depends(demo_only)])


def existing(key: str) -> str:
    if key not in examples.EXAMPLES:
        raise HTTPException(status_code=404, detail="Not found.")
    return key


@router.get("")
def overview(request: Request, admin: dict = Depends(require_admin),
             conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Everything the page shows when it opens."""
    language = i18n.language_of(request)
    return {"examples": [examples.view(conn, key, language) for key in examples.EXAMPLES],
            "requests": len(system_check.CASES),
            "defects": list(system_check.DEFECTS),
            "realDefects": system_check.real_defects()}


@router.post("/examples/{key}/next")
def next_step(key: str, payload: NextStepIn, request: Request, admin: dict = Depends(require_admin),
              conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Make the next step of an example and return what both sides see now."""
    try:
        examples.next_step(conn, existing(key), payload.behind, admin)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    return examples.view(conn, key, i18n.language_of(request))


@router.post("/examples/{key}/start-again")
def start_again(key: str, request: Request, admin: dict = Depends(require_admin),
                conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    examples.start_again(conn, existing(key))
    return examples.view(conn, key, i18n.language_of(request))


@router.post("/run")
def run(payload: SystemCheckIn, admin: dict = Depends(require_admin)) -> dict:
    """Run the end-to-end check in a temporary database, with a training defect or without."""
    if payload.defect is not None and payload.defect not in system_check.DEFECTS:
        raise HTTPException(status_code=404, detail="Not found.")
    return system_check.run(payload.defect)
