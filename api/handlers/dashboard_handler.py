"""
api/handlers/dashboard_handler.py
GET /api/dashboard
Admin only.
"""
from datetime import datetime, timezone
from api import database as db
from api.utils import ok, fail
from api.config import BINS


def handle(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)
    if method == 'GET':
        return get_dashboard(handler)
    fail(handler, 'Method not allowed', 405)


def get_dashboard(handler):
    total_skus       = db.scalar("SELECT COUNT(*) FROM inventory") or 0
    active_orders    = db.scalar("SELECT COUNT(*) FROM orders WHERE status IN ('pending','processing')") or 0
    total_employees  = db.scalar("SELECT COUNT(*) FROM employees") or 0
    receipts_issued  = db.scalar("SELECT COUNT(*) FROM receipts") or 0
    low_stock        = db.scalar("SELECT COUNT(*) FROM inventory WHERE quantity>0 AND quantity<=restock_threshold") or 0
    out_of_stock     = db.scalar("SELECT COUNT(*) FROM inventory WHERE quantity=0") or 0
    clocked_in       = db.scalar("SELECT COUNT(*) FROM attendance WHERE clock_out IS NULL") or 0
    occupied_bins    = db.scalar("SELECT COUNT(DISTINCT bin_location) FROM inventory") or 0
    free_bins        = max(0, 24 - occupied_bins)

    # Weekly inbound chart — O(7) buckets
    weekly = [0] * 7
    rows   = db.query(
        "SELECT created_at, value FROM orders WHERE order_type='inbound' AND created_at >= datetime('now','-7 days')"
    )
    for r in rows:
        try:
            dt  = datetime.fromisoformat(r['created_at'])
            idx = dt.weekday()  # 0=Mon
            weekly[idx] += int(r['value'] or 0)
        except Exception:
            pass

    activity = db.query(
        "SELECT message, color, timestamp FROM activity_log ORDER BY id DESC LIMIT 10"
    )
    recent_receipts = db.query(
        "SELECT * FROM receipts ORDER BY issued_at DESC LIMIT 5"
    )

    ok(handler, {
        'summary': {
            'total_skus':       total_skus,
            'active_orders':    active_orders,
            'total_employees':  total_employees,
            'receipts_issued':  receipts_issued,
            'occupied_bins':    occupied_bins,
            'free_bins':        free_bins,
            'clocked_in':       clocked_in,
            'low_stock':        low_stock,
            'out_of_stock':     out_of_stock,
        },
        'activity':         activity,
        'recent_receipts':  recent_receipts,
        'weekly_inbound':   weekly,
    })