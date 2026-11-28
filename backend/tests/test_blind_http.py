import os
import tempfile

_DB = os.path.join(tempfile.gettempdir(), 'blind_http_test.sqlite')
os.environ.setdefault('DATABASE_URL', f'sqlite:///{_DB}')
os.environ.setdefault('REDIS_URL', 'redis://localhost:6379/0')
os.environ.setdefault('JWT_SECRET', 'test-secret')
os.environ.setdefault('SEED_DEMO', 'false')
if os.path.exists(_DB):
    os.remove(_DB)

import pytest
from fastapi.testclient import TestClient

from core.app import app
from core.db import engine, metadata, transaction
from core import queueing
from domain.proof_regions_model import proof_regions
from domain import blind_trials_service as blind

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
def client(monkeypatch):
    metadata.create_all(engine)
    monkeypatch.setattr(queueing, 'broker', StubBroker())
    monkeypatch.setattr(blind, 'result', lambda user, token: READY_RUN)
    monkeypatch.setattr(blind.random, 'shuffle', lambda labels: None)
    with transaction() as conn:
        conn.execute(proof_regions.insert().values(**PANEL))
    with TestClient(app) as c:
        yield c
    metadata.drop_all(engine)


def _token(client, role):
    resp = client.post('/auth/login', json={'email': f'{role}@demo.test',
                                            'password': 'DemoC0de!2026'})
    assert resp.status_code == 200
    return resp.json()['token']


def _auth(client, role):
    return {'Authorization': 'Bearer ' + _token(client, role)}


def test_full_http_blind_workflow_and_masking(client):
    head = _auth(client, 'operator')

    # 开单
    resp = client.post('/blind_trials/open-trial',
                       json={'code': 'BLIND-1', 'token': 'tok-1', 'colorist': '季桥'}, headers=head)
    assert resp.status_code == 200, resp.text
    assert resp.json()['state'] == '待读数'

    # 匿名被拒
    assert client.get('/blind_trials').status_code == 401

    # 列表中配比/预测在封存前隐藏
    listed = client.get('/blind_trials', headers=head).json()[0]
    assert all(c['fraction'] is None and c['pred_upper'] is None for c in listed['chips'])

    # 封存两块读数
    for chip_no, de in (('甲', 1.7), ('乙', 1.44)):
        r = client.post('/blind_trials/seal-reading',
                        json={'trial': 'BLIND-1', 'chip_no': chip_no,
                              'receipt': 'PROOF-' + chip_no, 'observed_de': de}, headers=head)
        assert r.status_code == 200, r.text

    # 重试同片不重复登记
    dup = client.post('/blind_trials/seal-reading',
                      json={'trial': 'BLIND-1', 'chip_no': '甲',
                            'receipt': 'PROOF-X', 'observed_de': 9.9}, headers=head)
    assert dup.status_code == 409 and '不重复登记' in dup.json()['detail']

    # 揭盲需复核员
    forbidden = client.post('/blind_trials/unblind',
                            json={'trial': 'BLIND-1', 'study': 'COLOR-WIN'}, headers=head)
    assert forbidden.status_code == 403

    reviewer = _auth(client, 'reviewer')
    done = client.post('/blind_trials/unblind',
                       json={'trial': 'BLIND-1', 'study': 'COLOR-WIN'}, headers=reviewer)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body['winner_chip'] == '乙' and body['winner_study'] == 'COLOR-WIN'

    # 揭盲后配比/预测揭示
    revealed = client.get('/blind_trials', headers=reviewer).json()[0]
    assert all(c['fraction'] is not None for c in revealed['chips'])

    # 胜方签认已落账，且非胜方领位被拒
    with transaction() as conn:
        from domain.shade_studies_model import shade_studies
        conn.execute(shade_studies.insert().values(
            code='COLOR-OTHER', panel='PANEL-T', revision=1, x_mm=30, y_mm=25, ground_l=58,
            fraction=0.55, mean_de=1.5, lower_de=1.4, upper_de=1.6, test_mae=0.1, token='other'))
    other = client.post('/patch_slots/reserve-patch',
                        json={'code': 'SLOT-BAD', 'study': 'COLOR-OTHER',
                              'x_mm': 30, 'y_mm': 25, 'reader': '周潼'}, headers=head)
    assert other.status_code == 409 and '胜方签认' in other.json()['detail']

    win = client.post('/patch_slots/reserve-patch',
                      json={'code': 'SLOT-WIN', 'study': 'COLOR-WIN',
                            'x_mm': 30, 'y_mm': 25, 'reader': '周潼'}, headers=head)
    assert win.status_code == 200, win.text
