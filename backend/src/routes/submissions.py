from fastapi import APIRouter, Depends, HTTPException, Response

from src.domain.intake import InvalidCombination, SubmissionConflict
from src.repositories.submissions import read_submission, receive
from src.schemas.jobs import SubmissionCreate
from src.security.access import Actor, actor, can_write


router = APIRouter(prefix="/api/submissions", tags=["submissions"])


@router.post("", status_code=201)
def submit(body: SubmissionCreate, response: Response, current: Actor = Depends(can_write)):
    try:
        submission, replayed, schedule = receive(
            submission_id=body.submission_id, relay=body.relay, version=body.version,
            channel=body.channel, content=body.content, actor=current.email,
        )
    except SubmissionConflict as error:
        raise HTTPException(409, str(error)) from error
    except InvalidCombination as error:
        raise HTTPException(422, str(error)) from error
    if replayed:
        response.status_code = 200
    return {"submission": submission, "replayed": replayed, "schedule": schedule}


@router.get("/{submission_id}", dependencies=[Depends(actor)])
def detail(submission_id: str):
    row = read_submission(submission_id)
    if row is None:
        raise HTTPException(404, "Submission not found")
    return row
