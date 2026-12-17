from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app.db import get_db
from app.errors import DomainError
from app.models import History, PurchaseRequest, now
from app.schemas import (
    ActionRequest, ActionsOut, CreateRequest, ErrorOut, HealthOut,
    HistoryOut, RequestList, RequestOut, Status,
)
from app.states import STATES

app = FastAPI(title="Purchase approval", version="1.0")
PATH = "/api/v1/purchase-requests"
DB = Annotated[Session, Depends(get_db)]
Role = Annotated[str, Header(alias="X-Role", min_length=1, max_length=30)]
Actor = Annotated[str, Header(alias="X-Actor", min_length=1, max_length=100)]
ERRORS = {code: {"model": ErrorOut} for code in (403, 404, 409, 422, 503)}


def error(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "detail": detail})


@app.exception_handler(DomainError)
def domain_error(request: Request, exc: DomainError):
    return error(exc.status, exc.code, exc.detail)


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, exc: RequestValidationError):
    detail = "; ".join(f"{e['loc']}: {e['msg']}" for e in exc.errors())
    return error(422, "validation_error", detail)


@app.exception_handler(HTTPException)
def http_error(request: Request, exc: HTTPException):
    return error(exc.status_code, "http_error", str(exc.detail))


@app.exception_handler(SQLAlchemyError)
def db_error(request: Request, exc: SQLAlchemyError):
    return error(503, "database_error", "Database operation failed")


@app.exception_handler(Exception)
def unexpected_error(request: Request, exc: Exception):
    return error(500, "internal_error", "Unexpected server error")


def find_item(db: Session, item_id: UUID, lock: bool = False) -> PurchaseRequest:
    query = select(PurchaseRequest).where(PurchaseRequest.id == item_id)
    if lock:
        query = query.with_for_update()
    item = db.scalar(query)
    if item is None:
        raise DomainError(404, "not_found", "Purchase request not found")
    return item


def log(db: Session, item: PurchaseRequest, action: str, previous: str | None,
        role: str, actor: str, comment: str | None = None):
    db.add(
        History(
            request_id=item.id,
            action=action,
            from_status=previous,
            to_status=item.status,
            actor_role=role,
            actor=actor,
            comment=comment,
        )
    )


@app.post(PATH, response_model=RequestOut, status_code=201, responses=ERRORS)
def create(body: CreateRequest, db: DB, role: Role, actor: Actor):
    if role != "initiator":
        raise DomainError(403, "forbidden", "Only initiator can create")
    with db.begin():
        item = PurchaseRequest(
            number=f"PR-{uuid4().hex[:16].upper()}",
            status="draft",
            **body.model_dump(),
        )
        db.add(item)
        db.flush()
        log(db, item, "create", None, role, actor)
    return item


@app.get(PATH, response_model=RequestList, responses=ERRORS)
def list_items(
    db: DB,
    status: Annotated[list[Status] | None, Query()] = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    department: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    conditions = []
    if status:
        conditions.append(PurchaseRequest.status.in_(status))
    if created_from:
        conditions.append(PurchaseRequest.created_at >= created_from)
    if created_to:
        conditions.append(PurchaseRequest.created_at <= created_to)
    if department:
        conditions.append(PurchaseRequest.department == department)

    total = db.scalar(select(func.count()).select_from(PurchaseRequest).where(*conditions)) or 0
    rows = db.scalars(
        select(PurchaseRequest)
        .where(*conditions)
        .order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {"items": rows, "total": total}


@app.get(PATH + "/{item_id}", response_model=RequestOut, responses=ERRORS)
def get_item(item_id: UUID, db: DB):
    return find_item(db, item_id)


@app.get(PATH + "/{item_id}/actions", response_model=ActionsOut, responses=ERRORS)
def actions(item_id: UUID, db: DB, role: Role):
    item = find_item(db, item_id)
    return {"actions": STATES[item.status]().available(role)}


@app.post(PATH + "/{item_id}/actions/{action}", response_model=RequestOut, responses=ERRORS)
def perform(item_id: UUID, action: str, body: ActionRequest, db: DB, role: Role, actor: Actor):
    with db.begin():
        item = find_item(db, item_id, lock=True)
        previous = item.status
        data = body.model_dump(exclude_unset=True, exclude={"comment"})
        STATES[previous]().execute(item, action, role, data)
        item.updated_at = now()
        log(db, item, action, previous, role, actor, body.comment)
    return item


@app.get(PATH + "/{item_id}/history", response_model=list[HistoryOut], responses=ERRORS)
def history(item_id: UUID, db: DB):
    find_item(db, item_id)
    return db.scalars(
        select(History).where(History.request_id == item_id).order_by(History.id)
    ).all()


@app.get("/health", response_model=HealthOut, responses={503: {"model": ErrorOut}})
def health(db: DB):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "db": "ok"}
