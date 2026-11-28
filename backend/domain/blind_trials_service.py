from random import SystemRandom

from sqlalchemy import select

from core.queueing import result
from core.records import get, insert, need, scan, update
from domain.proof_regions_model import proof_regions
from domain.shade_studies_model import shade_studies
from domain.patch_slots_model import patch_slots
from domain.blind_trials_model import blind_trials
from domain.blind_chips_model import blind_chips

CHIP_LABELS = ('甲', '乙')
random = SystemRandom()


def _chips(conn, trial_code, lock=False):
    query = select(blind_chips).where(blind_chips.c.trial == trial_code)
    if lock:
        query = query.with_for_update()
    return [dict(row) for row in conn.execute(query.order_by(blind_chips.c.rank_order)).mappings()]


def _point_busy(conn, site_key):
    if conn.execute(select(patch_slots.c.code).where(patch_slots.c.site_key == site_key)).first():
        return True
    if conn.execute(select(blind_trials.c.code).where(
            blind_trials.c.site_key == site_key,
            blind_trials.c.state != '已揭盲')).first():
        return True
    return False


def open_blind_trial(conn, user, data):
    run = result(user, data.token)
    inputs, metric = run['input'], run['result']
    panel = get(conn, proof_regions, inputs['panel'], lock=True)
    need(panel['revision'] == inputs['revision'], '样张保护边界已修订，请重新计算')
    candidates = sorted(metric['candidates'], key=lambda item: (item['upper'], item['mean']))
    need(len(candidates) >= 2, '候选配比不足两档，无法开盲试')
    site_key = f"{inputs['panel']}:{inputs['x_mm']}:{inputs['y_mm']}"
    need(not _point_busy(conn, site_key), '该点已被先登记的领位或盲试占用')

    labels = list(CHIP_LABELS)
    random.shuffle(labels)
    trial = insert(conn, blind_trials, code=data.code, token=data.token,
        panel=inputs['panel'], revision=inputs['revision'],
        x_mm=inputs['x_mm'], y_mm=inputs['y_mm'], site_key=site_key,
        ground_l=inputs['ground_l'], test_mae=metric['test_mae'],
        colorist=data.colorist, state='待读数', winner_chip=None, winner_study=None)
    for rank_order, item in enumerate(candidates[:2]):
        mean = float(item['mean'])
        upper = float(item['upper'])
        # 候选只给出 mean 与 upper，按对称区间反推 lower，并截到非负
        conn.execute(blind_chips.insert().values(
            trial=data.code, chip_no=labels[rank_order], rank_order=rank_order,
            fraction=float(item['fraction']), pred_mean=mean,
            pred_lower=round(max(0.0, 2 * mean - upper), 5), pred_upper=upper,
            observed_de=None, receipt=None))
    return trial


def seal_reading(conn, user, data):
    trial = get(conn, blind_trials, data.trial, lock=True)
    need(trial['state'] in {'待读数', '待揭盲'}, '盲试已揭盲，读数封存关闭')
    need(data.receipt.startswith('PROOF-') and 0 <= data.observed_de <= 100,
        '缺少合规的点测回执与色差')
    chips = _chips(conn, data.trial, lock=True)
    chip = next((row for row in chips if row['chip_no'] == data.chip_no), None)
    need(chip is not None, '试片编号不属于该盲试单')
    need(chip['observed_de'] is None, '该试片读数已封存，重试不重复登记')
    conn.execute(blind_chips.update().where(blind_chips.c.id == chip['id']).values(
        observed_de=data.observed_de, receipt=data.receipt))
    chips = _chips(conn, data.trial)
    if all(row['observed_de'] is not None for row in chips):
        update(conn, blind_trials, data.trial, state='待揭盲')
    return get(conn, blind_trials, data.trial)


def unblind_trial(conn, user, data):
    trial = get(conn, blind_trials, data.trial, lock=True)
    need(trial['state'] == '待揭盲', '两块试片读数封存齐全后方可揭盲')
    chips = _chips(conn, data.trial, lock=True)
    winner = min(chips, key=lambda row: (row['observed_de'], row['rank_order']))
    study = insert(conn, shade_studies, code=data.study, token=trial['token'],
        panel=trial['panel'], revision=trial['revision'],
        x_mm=trial['x_mm'], y_mm=trial['y_mm'], ground_l=trial['ground_l'],
        fraction=winner['fraction'], mean_de=winner['pred_mean'],
        lower_de=winner['pred_lower'], upper_de=winner['pred_upper'],
        test_mae=trial['test_mae'])
    return update(conn, blind_trials, data.trial, state='已揭盲',
        winner_chip=winner['chip_no'], winner_study=study['code'])


def list_trials(conn):
    rows = scan(conn, blind_trials)
    for trial in rows:
        trial['chips'] = _view_chips(conn, trial)
    return rows


def get_trial(conn, code):
    return get(conn, blind_trials, code)


def _view_chips(conn, trial):
    sealed_away = trial['state'] == '已揭盲'
    output = []
    for chip in _chips(conn, trial['code']):
        if sealed_away:
            output.append(chip)
        else:
            output.append({'trial': chip['trial'], 'chip_no': chip['chip_no'],
                'rank_order': chip['rank_order'], 'observed_de': chip['observed_de'],
                'receipt': chip['receipt'],
                'fraction': None, 'pred_mean': None, 'pred_lower': None, 'pred_upper': None})
    return output
