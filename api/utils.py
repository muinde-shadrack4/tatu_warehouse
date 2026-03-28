"""
api/utils.py
Shared helpers — response builders, DSA algorithms, business logic.
Pure Python stdlib only.
"""
import json
import uuid
import math
from datetime import datetime, timezone
from api.config import ZONE_RATES, PAYE, NHIF, NSSF
from api import database as db


# ── Response helpers ─────────────────────────────────────────

def ok(handler, data=None, code=200, extra_headers=None):
    body = json.dumps({'success': True, 'data': data}).encode()
    _send(handler, code, body, extra_headers)


def fail(handler, message, code=400):
    body = json.dumps({'success': False, 'error': message}).encode()
    _send(handler, code, body)


def _send(handler, code, body, extra_headers=None):
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Access-Control-Allow-Origin', '*')
    handler.send_header('Access-Control-Allow-Credentials', 'true')
    if extra_headers:
        for k, v in extra_headers.items():
            handler.send_header(k, v)
    handler.end_headers()
    handler.wfile.write(body)


# ── UUID ─────────────────────────────────────────────────────

def uid():
    return str(uuid.uuid4())


# ── Activity log ─────────────────────────────────────────────

def log_activity(message, color='accent'):
    """Insert activity and keep only latest 50 (ring buffer). O(1) insert."""
    db.execute(
        "INSERT INTO activity_log (message, color) VALUES (?,?)",
        (message, color)
    )
    # Prune to 50 — O(n) but n ≤ 50
    db.execute(
        """DELETE FROM activity_log WHERE id NOT IN (
               SELECT id FROM activity_log ORDER BY id DESC LIMIT 50
           )"""
    )


# ── OBJECTIVE i — INSERTION SORT ─────────────────────────────
#
# WHY insertion sort?
#   Stable, adaptive, O(n) best case (already sorted list).
#   For small warehouse datasets (n < 200) it beats quicksort's overhead.
#   Space: O(1) auxiliary (sorts in-place on a copy).
#
# Time : O(n²) worst/avg | O(n) best
# Space: O(n) for copy   | O(1) auxiliary

def insertion_sort(arr, key_fn, desc=False):
    arr = arr[:]                        # O(n) copy — never mutate input
    n = len(arr)
    for i in range(1, n):
        cur = arr[i]
        j   = i - 1
        while j >= 0 and (
            key_fn(arr[j]) < key_fn(cur) if desc
            else key_fn(arr[j]) > key_fn(cur)
        ):
            arr[j + 1] = arr[j]
            j -= 1
        arr[j + 1] = cur
    return arr


def sort_by_bin(items):
    return insertion_sort(items, lambda i: i.get('bin_location', 'Z-99'))


def sort_by_role(emps):
    return insertion_sort(emps, lambda e: (e.get('role','')) + (e.get('name','')))


def sort_by_date_desc(rows):
    return insertion_sort(rows, lambda r: r.get('created_at',''), desc=True)


def sort_by_category(cats):
    return insertion_sort(cats, lambda c: c.get('category',''))


# ── OBJECTIVE ii — STORAGE FEE ───────────────────────────────
#
# Parking-meter billing: fee = floor(elapsed_hours) × zone_rate
# A partial hour accumulates but is NOT charged until complete.
#
# Time : O(1) per item | O(n) for breakdown list
# Space: O(1) per item | O(n) for output list

def storage_fee(item):
    bin_loc   = item.get('bin_location', 'D-01') or 'D-01'
    zone      = bin_loc[0].upper() if bin_loc else 'D'
    rate      = ZONE_RATES.get(zone, 20)
    created   = item.get('created_at', '')
    try:
        start = datetime.fromisoformat(created)
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
    except Exception:
        start = datetime.now(timezone.utc)

    elapsed   = max(0, (datetime.now(timezone.utc) - start).total_seconds())
    raw_hours = elapsed / 3600
    completed = math.floor(raw_hours)
    fraction  = raw_hours - completed
    next_min  = round((1 - fraction) * 60)
    h, m      = int(elapsed // 3600), int((elapsed % 3600) // 60)

    return {
        'sku':       item.get('sku', ''),
        'name':      item.get('name', ''),
        'bin':       bin_loc,
        'zone':      zone,
        'rate':      rate,
        'duration':  f"{h}h {m}m",
        'completed': completed,
        'next_in':   next_min,
        'fee':       completed * rate,
    }


# ── OBJECTIVE iii — PAYROLL ──────────────────────────────────
#
# Naive: O(e × a) — for each employee scan all attendance rows.
# Optimised: build employee_id → hours hash map in O(a), then
#            enrich each employee in O(1) → total O(a + e).
#
# Time : O(a + e)  | Space: O(e) for the hash map

def build_hours_map(attendance_rows):
    """
    Single O(a) pass → {employee_id: total_hours}.
    Avoids per-employee DB queries.
    """
    hours_map = {}
    for r in attendance_rows:
        if not r.get('clock_out'):
            continue
        try:
            ci = datetime.fromisoformat(r['clock_in'])
            co = datetime.fromisoformat(r['clock_out'])
            secs = max(0, (co - ci).total_seconds())
        except Exception:
            secs = 0
        eid = r['employee_id']
        hours_map[eid] = hours_map.get(eid, 0.0) + secs / 3600
    return hours_map


def enrich_payroll(emp, hours_map):
    """O(1) — uses pre-built hash map lookup."""
    hours = round(hours_map.get(emp['id'], 0.0), 2)
    rate  = float(emp.get('hourly_rate', 250))
    gross = round(hours * rate, 2)
    paye  = round(gross * PAYE, 2)
    nhif  = round(gross * NHIF, 2)
    nssf  = round(gross * NSSF, 2)
    net   = round(gross - paye - nhif - nssf, 2)
    return {**emp,
        'total_hours': hours,
        'gross': gross, 'paye': paye,
        'nhif': nhif,   'nssf': nssf,
        'net':  net,
        'period': datetime.now().strftime('%B %Y'),
    }


def enrich_all_payroll(employees, attendance_rows):
    """O(a + e) full payroll enrichment."""
    hours_map = build_hours_map(attendance_rows)   # O(a)
    return [enrich_payroll(e, hours_map) for e in employees]  # O(e)


def payroll_summary(enriched):
    """O(e) single pass."""
    gross = deductions = net = 0.0
    for e in enriched:
        gross      += e['gross']
        deductions += e['paye'] + e['nhif'] + e['nssf']
        net        += e['net']
    return {
        'employee_count':   len(enriched),
        'total_gross':      round(gross, 2),
        'total_deductions': round(deductions, 2),
        'total_net':        round(net, 2),
    }


# ── OBJECTIVE iv — RECEIPT GENERATOR ─────────────────────────
#
# Auto-fires when order status → completed (if auto_receipt=True).
# Time : O(1) — two DB writes
# Space: O(1)

def generate_receipt(order):
    rec_id  = uid()
    rec_no  = 'REC-' + uid()[:6].upper()
    amount  = float(order.get('value', 0))
    now     = datetime.now(timezone.utc).isoformat()
    ord_ref = order.get('order_id', '')
    party   = order.get('party', '')
    items   = order.get('items_description', '')
    otype   = order.get('order_type', 'outbound')
    uuid_   = order['id']

    db.execute(
        """INSERT INTO receipts
               (id, receipt_id, order_id, party, items_description, amount, order_type, issued_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (rec_id, rec_no, ord_ref, party, items, amount, otype, now)
    )
    db.execute(
        "UPDATE orders SET receipt_id=? WHERE id=?",
        (rec_id, uuid_)
    )
    return {
        'id': rec_id, 'receipt_id': rec_no,
        'order_id': ord_ref, 'party': party,
        'items_description': items, 'amount': amount,
        'order_type': otype, 'issued_at': now,
    }