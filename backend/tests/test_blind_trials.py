import os

os.environ.setdefault('DATABASE_URL', 'sqlite://')
os.environ.setdefault('REDIS_URL', 'redis://localhost:6379/0')
os.environ.setdefault('JWT_SECRET', 'test-secret')
os.environ.setdefault('SEED_DEMO', 'false')

import pytest
from sqlalchemy import select

from core.db import engine, metadata, transaction
from core import queueing
from domain.proof_regions_model import proof_regions
from domain.dry_swatches_model import dry_swatches
from domain.shade_studies_model import shade_studies
from domain.patch_slots_model import patch_slots
from domain.blind_trials_model import blind_trials
from domain.blind_chips_model import blind_chips
from domain import blind_trials_service as blind
from domain import patch_slots_service as slots
from domain.blind_trials_schemas import OpenBlindTrial, SealBlindReading, UnblindTrial
from domain.patch_slots_schemas import ReservePatch
from core.records import HTTPException

OPERATOR = {'sub': 'operator@demo.test', 'role': 'operator'}
REVIEWER = {'sub': 'reviewer@demo.test', 'role': 'reviewer'}

PANEL = {'code': 'PANEL-T', 'label': '测试样张', 'pigment_family': 'FAM', 'width_mm': 120,
         'height_mm': 90, 'frame_inset': 8, 'hold_x1': 50, 'hold_y1': 40,
         'hold_x2': 70, 'hold_y2': 60, 'revision': 1}

READY_RUN = {
    'input': {'panel': 'PANEL-T', 'revision': 1, 'x_mm': 30, 'y_mm': 25, 'ground_l': 58.0},
    'result': {'fraction': 0.5, 'mean_de': 1.4, 'lower_de': 1.3, 'upper_de': 1.5, 'test_mae': 0.1,
               'candidates': [
                   {'fraction': 0.5, 'mean': 1.4, 'upper': 1.5},
                   {'fraction': 0.6, 'mean': 1.5, 'upper': 1.64},
                   {'fraction': 0.4, 'mean': 1.6, 'upper': 1.75},
                   {'fraction': 0.7, 'mean': 1.9, 'upper': 2.05},
               ]},
}


class StubBroker:
    def __init__(self):
        self.store = {}

    def set(self, key, value, ex=None):
        self.store[key] = value

    def get(self, key):
        return self.store.get(key)


@pytest.fixture()
def db(monkeypatch):
    metadata.create_all(engine)
    monkeypatch.setattr(queueing, 'broker', StubBroker())
    with transaction() as conn:
        conn.execute(proof_regions.insert().values(**PANEL))
        conn.execute(dry_swatches.insert().values(
            code='SW-1', family='FAM', fraction=0.5, ground_l=58, delta_e=1.4,
            sample_ref='COLOR-1', dry_hours=28, witnessed=True))
    yield
    metadata.drop_all(engine)


def _ready(monkeypatch, run=READY_RUN):
    monkeypatch.setattr(blind, 'result', lambda user, token: run)
    monkeypatch.setattr(slots, 'submit', lambda *a, **k: None)


def _open(monkeypatch, code='BLIND-1'):
    _ready(monkeypatch)
    monkeypatch.setattr(blind.random, 'shuffle', lambda labels: None)
    with transaction() as conn:
        blind.open_blind_trial(conn, OPERATOR,
                               OpenBlindTrial(code=code, token='tok-1', colorist='季桥'))
    return code


def test_open_picks_two_lowest_upper_and_masks_predictions(monkeypatch, db):
    code = _open(monkeypatch)
    with transaction() as conn:
        trial = blind.list_trials(conn)[0]
        assert trial['state'] == '待读数'
        assert {c['chip_no'] for c in trial['chips']} == {'甲', '乙'}
        # 封存前点测员看不到配比与预测
        assert all(c['fraction'] is None and c['pred_upper'] is None for c in trial['chips'])
        chips = blind._chips(conn, code)
        uppers = sorted(c['pred_upper'] for c in chips)
        assert uppers == [1.5, 1.64]  # 上限最低的两档
        assert all(0 <= c['pred_lower'] <= c['pred_mean'] <= c['pred_upper'] for c in chips)


def test_open_requires_two_candidates(monkeypatch, db):
    run = dict(READY_RUN)
    run = {'input': READY_RUN['input'],
           'result': {**READY_RUN['result'], 'candidates': READY_RUN['result']['candidates'][:1]}}
    _ready(monkeypatch, run)
    with pytest.raises(HTTPException) as exc:
        with transaction() as conn:
            blind.open_blind_trial(conn, OPERATOR,
                                   OpenBlindTrial(code='BLIND-X', token='t', colorist='季桥'))
    assert exc.value.status_code == 409


def test_open_rejects_when_revision_moved(monkeypatch, db):
    _ready(monkeypatch)
    with transaction() as conn:
        conn.execute(proof_regions.update().where(proof_regions.c.code == 'PANEL-T').values(revision=2))
    with pytest.raises(HTTPException) as exc:
        with transaction() as conn:
            blind.open_blind_trial(conn, OPERATOR,
                                   OpenBlindTrial(code='BLIND-X', token='t', colorist='季桥'))
    assert '边界' in exc.value.detail


def test_first_sealed_reading_wins_retries_not_registered(monkeypatch, db):
    code = _open(monkeypatch)
    payload = SealBlindReading(trial=code, chip_no='甲', receipt='PROOF-1', observed_de=1.44)
    with transaction() as conn:
        blind.seal_reading(conn, OPERATOR, payload)
    with pytest.raises(HTTPException) as exc:
        with transaction() as conn:
            blind.seal_reading(conn, OPERATOR,
                               SealBlindReading(trial=code, chip_no='甲',
                                                receipt='PROOF-2', observed_de=9.9))
    assert '不重复登记' in exc.value.detail
    with transaction() as conn:
        chip = conn.execute(select(blind_chips).where(blind_chips.c.chip_no == '甲')).mappings().one()
        assert chip['observed_de'] == 1.44 and chip['receipt'] == 'PROOF-1'
        trial = blind.get_trial(conn, code)
        assert trial['state'] == '待读数'


def test_state_advances_only_after_both_sealed(monkeypatch, db):
    code = _open(monkeypatch)
    with transaction() as conn:
        blind.seal_reading(conn, OPERATOR,
                           SealBlindReading(trial=code, chip_no='甲', receipt='PROOF-1', observed_de=1.4))
    with transaction() as conn:
        assert blind.get_trial(conn, code)['state'] == '待读数'
        blind.seal_reading(conn, OPERATOR,
                           SealBlindReading(trial=code, chip_no='乙', receipt='PROOF-2', observed_de=1.7))
    with transaction() as conn:
        assert blind.get_trial(conn, code)['state'] == '待揭盲'


def test_unblind_picks_lower_observed_and_reveals(monkeypatch, db):
    code = _open(monkeypatch)
    with transaction() as conn:
        for chip_no, de in (('甲', 1.7), ('乙', 1.44)):
            blind.seal_reading(conn, OPERATOR,
                               SealBlindReading(trial=code, chip_no=chip_no,
                                                receipt='PROOF-' + chip_no, observed_de=de))
        blind.unblind_trial(conn, REVIEWER, UnblindTrial(trial=code, study='COLOR-WIN'))
        trial = blind.list_trials(conn)[0]
        assert trial['state'] == '已揭盲'
        assert trial['winner_chip'] == '乙'  # 实测色差 1.44 < 1.7
        assert trial['winner_study'] == 'COLOR-WIN'
        # 揭盲后配比与预测全部揭示
        assert all(c['fraction'] is not None for c in trial['chips'])
        study = conn.execute(select(shade_studies).where(shade_studies.c.code == 'COLOR-WIN')).mappings().one()
        winner = next(c for c in trial['chips'] if c['chip_no'] == '乙')
        assert study['fraction'] == winner['fraction']
        assert (study['x_mm'], study['y_mm']) == (30, 25)


def test_unblind_tie_breaks_by_open_order(monkeypatch, db):
    code = _open(monkeypatch)
    with transaction() as conn:
        for chip_no in ('甲', '乙'):
            blind.seal_reading(conn, OPERATOR,
                               SealBlindReading(trial=code, chip_no=chip_no,
                                                receipt='PROOF-' + chip_no, observed_de=1.5))
        blind.unblind_trial(conn, REVIEWER, UnblindTrial(trial=code, study='COLOR-TIE'))
        trial = blind.get_trial(conn, code)
        assert trial['winner_chip'] == '甲'  # 同分按开单排序（rank_order 小者）


def test_unblind_blocked_before_both_sealed(monkeypatch, db):
    code = _open(monkeypatch)
    with transaction() as conn:
        blind.seal_reading(conn, OPERATOR,
                           SealBlindReading(trial=code, chip_no='甲', receipt='PROOF-1', observed_de=1.4))
    with pytest.raises(HTTPException) as exc:
        with transaction() as conn:
            blind.unblind_trial(conn, REVIEWER, UnblindTrial(trial=code, study='COLOR-X'))
    assert '封存' in exc.value.detail


def test_normal_reservation_loses_point_while_trial_active(monkeypatch, db):
    code = _open(monkeypatch)
    # 先造一份与同点坐标的签认簿
    with transaction() as conn:
        conn.execute(shade_studies.insert().values(
            code='COLOR-OTHER', panel='PANEL-T', revision=1, x_mm=30, y_mm=25, ground_l=58,
            fraction=0.55, mean_de=1.5, lower_de=1.4, upper_de=1.6, test_mae=0.1, token='other'))
    with pytest.raises(HTTPException) as exc:
        with transaction() as conn:
            slots.reserve_patch(conn, OPERATOR,
                                ReservePatch(code='SLOT-1', study='COLOR-OTHER',
                                             x_mm=30, y_mm=25, reader='周潼'))
    assert '盲试' in exc.value.detail


def test_reservation_after_unblind_requires_winner_study(monkeypatch, db):
    code = _open(monkeypatch)
    with transaction() as conn:
        for chip_no, de in (('甲', 1.7), ('乙', 1.44)):
            blind.seal_reading(conn, OPERATOR,
                               SealBlindReading(trial=code, chip_no=chip_no,
                                                receipt='PROOF-' + chip_no, observed_de=de))
        blind.unblind_trial(conn, REVIEWER, UnblindTrial(trial=code, study='COLOR-WIN'))
        conn.execute(shade_studies.insert().values(
            code='COLOR-OTHER', panel='PANEL-T', revision=1, x_mm=30, y_mm=25, ground_l=58,
            fraction=0.55, mean_de=1.5, lower_de=1.4, upper_de=1.6, test_mae=0.1, token='other'))
    # 非胜方签认被拒
    with pytest.raises(HTTPException) as exc:
        with transaction() as conn:
            slots.reserve_patch(conn, OPERATOR,
                                ReservePatch(code='SLOT-1', study='COLOR-OTHER',
                                             x_mm=30, y_mm=25, reader='周潼'))
    assert '胜方签认' in exc.value.detail
    # 凭胜方签认可领位
    with transaction() as conn:
        out = slots.reserve_patch(conn, OPERATOR,
                                  ReservePatch(code='SLOT-2', study='COLOR-WIN',
                                               x_mm=30, y_mm=25, reader='周潼'))
        assert out['site_key'] == 'PANEL-T:30:25'


def test_open_blocked_when_slot_registered_first(monkeypatch, db):
    _ready(monkeypatch)
    with transaction() as conn:
        conn.execute(shade_studies.insert().values(
            code='COLOR-FIRST', panel='PANEL-T', revision=1, x_mm=30, y_mm=25, ground_l=58,
            fraction=0.5, mean_de=1.4, lower_de=1.3, upper_de=1.5, test_mae=0.1, token='first'))
        slots.reserve_patch(conn, OPERATOR,
                            ReservePatch(code='SLOT-FIRST', study='COLOR-FIRST',
                                         x_mm=30, y_mm=25, reader='周潼'))
    with pytest.raises(HTTPException) as exc:
        with transaction() as conn:
            blind.open_blind_trial(conn, OPERATOR,
                                   OpenBlindTrial(code='BLIND-LATE', token='tok', colorist='季桥'))
    assert '占用' in exc.value.detail


def test_two_trials_cannot_share_point(monkeypatch, db):
    _open(monkeypatch, code='BLIND-A')
    with pytest.raises(HTTPException) as exc:
        _open(monkeypatch, code='BLIND-B')
    assert '占用' in exc.value.detail
