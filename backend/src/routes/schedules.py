from fastapi import APIRouter, Depends, HTTPException, Query

from src.repositories.submissions import current_schedule, list_schedules, read_schedule
from src.security.access import actor


router = APIRouter(prefix="/api/relays/{relay}/schedules", tags=["schedules"])


@router.get("", dependencies=[Depends(actor)])
def index(relay: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return {"items": list_schedules(relay, limit, offset), "limit": limit, "offset": offset}


@router.get("/current", dependencies=[Depends(actor)])
def current(relay: str):
    schedule = current_schedule(relay)
    if schedule is None:
        raise HTTPException(404, "该接力点还没有合成完整班表")
    return schedule


@router.get("/{version}", dependencies=[Depends(actor)])
def detail(relay: str, version: int):
    schedule = read_schedule(relay, version)
    if schedule is None:
        raise HTTPException(404, "Schedule not found")
    return schedule
