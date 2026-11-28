from fastapi import APIRouter, Depends

from core.auth import actor, allow
from core.audit import record
from core.db import transaction
from domain import blind_trials_service as service
from domain.blind_trials_schemas import OpenBlindTrial, SealBlindReading, UnblindTrial

router = APIRouter()


@router.get('/blind_trials')
def list_blind_trials(user=Depends(actor)):
    with transaction() as conn:
        return service.list_trials(conn)


@router.post('/blind_trials/open-trial')
def open_blind_trial(data: OpenBlindTrial, user=Depends(actor)):
    allow(user, ('operator', 'reviewer'))
    with transaction() as conn:
        output = service.open_blind_trial(conn, user, data)
        record(conn, user, 'blind_trials.open_trial')
        return output


@router.post('/blind_trials/seal-reading')
def seal_reading(data: SealBlindReading, user=Depends(actor)):
    allow(user, ('operator', 'reviewer'))
    with transaction() as conn:
        output = service.seal_reading(conn, user, data)
        record(conn, user, 'blind_trials.seal_reading')
        return output


@router.post('/blind_trials/unblind')
def unblind_trial(data: UnblindTrial, user=Depends(actor)):
    allow(user, ('reviewer',))
    with transaction() as conn:
        output = service.unblind_trial(conn, user, data)
        record(conn, user, 'blind_trials.unblind')
        return output
