"""
api/config.py — All settings in one place. Pure Python stdlib only.
"""
import os

BASE_DIR  = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH   = os.path.join(BASE_DIR, 'db', 'tatu_warehouse.db')
HOST      = '0.0.0.0'
PORT      = 8000

# Session token TTL in seconds (8 hours)
SESSION_TTL = 28800

# Cookie name
COOKIE_NAME = 'tw_session'

# Storage fees — KES per completed hour per zone
ZONE_RATES  = {'A': 50, 'B': 40, 'C': 30, 'D': 20}

# Payroll deductions
PAYE = 0.15
NHIF = 0.02
NSSF = 0.01

# Warehouse bins
BINS = [
    'A-01','A-02','A-03','A-04','A-05','A-06',
    'B-01','B-02','B-03','B-04','B-05','B-06',
    'C-01','C-02','C-03','C-04','C-05','C-06',
    'D-01','D-02','D-03','D-04','D-05','D-06',
]