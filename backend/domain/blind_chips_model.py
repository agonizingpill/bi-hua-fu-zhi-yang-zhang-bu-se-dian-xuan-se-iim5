from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, Integer, String, Table, UniqueConstraint

from core.db import metadata


blind_chips = Table('blind_chips', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('trial', String(64), ForeignKey('blind_trials.code'), nullable=False),
    Column('chip_no', String(16), nullable=False),
    Column('rank_order', Integer, nullable=False),
    Column('fraction', Float, nullable=False),
    Column('pred_mean', Float, nullable=False),
    Column('pred_lower', Float, nullable=False),
    Column('pred_upper', Float, nullable=False),
    Column('observed_de', Float, nullable=True),
    Column('receipt', String(160), nullable=True, unique=True),
    CheckConstraint('fraction BETWEEN 0 AND 1'),
    CheckConstraint('0 <= pred_lower AND pred_lower <= pred_mean AND pred_upper >= pred_mean'),
    CheckConstraint('rank_order >= 0'),
    UniqueConstraint('trial', 'chip_no', name='uq_blind_chip_no'),
)
