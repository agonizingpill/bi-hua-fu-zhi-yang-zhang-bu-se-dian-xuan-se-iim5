from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, Integer, String, Table

from core.db import metadata


blind_trials = Table('blind_trials', metadata,
    Column('code', String(64), primary_key=True),
    Column('token', String(64), nullable=False),
    Column('panel', String(160), ForeignKey('proof_regions.code'), nullable=False),
    Column('revision', Integer, nullable=False),
    Column('x_mm', Integer, nullable=False),
    Column('y_mm', Integer, nullable=False),
    Column('site_key', String(160), nullable=False, unique=True),
    Column('ground_l', Float, nullable=False),
    Column('test_mae', Float, nullable=False),
    Column('colorist', String(160), nullable=False),
    Column('state', String(160), nullable=False),
    Column('winner_chip', String(16), nullable=True),
    Column('winner_study', String(160), ForeignKey('shade_studies.code'), nullable=True, unique=True),
    CheckConstraint('x_mm >= 0'),
    CheckConstraint('y_mm >= 0'),
    CheckConstraint("state IN ('待读数','待揭盲','已揭盲')"),
)
