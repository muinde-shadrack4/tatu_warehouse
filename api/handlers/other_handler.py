"""
api/handlers/other_handlers.py
Remaining handlers — tracking, orders, receipts,
employees (admin), attendance, payroll, suppliers, reports.
"""
import json
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs
from api import database as db
from api.utils import (
    ok, fail, uid, log_activity,
    sort_by_bin, sort_by_role, sort_by_date_desc, sort_by_category,
    storage_fee, enrich_all_payroll, payroll_summary, generate_receipt
)
from api.auth import hash_password
from api.config import BINS


# ── TRACKING ─────────────────────────────────────────────────

def handle_tracking(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)
    action = parts[2] if len(parts) > 2 else ''
    if action == 'bin-map': return bin_map(handler)
    if action == 'locate':  return locate(handler)
    fail(handler, 'Tracking endpoint not found', 404)


def bin_map(handler):
    # Build bin→sku hash map in O(n) single pass
    rows    = db.query("SELECT bin_location, sku FROM inventory")
    sku_map = {}
    for r in rows:
        sku_map[r['bin_location']] = r['sku']

    # O(24) = O(1) fill output
    result = {b: sku_map.get(b) for b in BINS}
    ok(handler, result)


def locate(handler):
    qs = parse_qs(urlparse(handler.path).query)
    q  = qs.get('q', [''])[0].strip()
    if not q:
        return fail(handler, 'Query required')

    item = db.query_one(
        "SELECT * FROM inventory WHERE sku=? OR name LIKE ? OR bin_location=? LIMIT 1",
        (q, f'%{q}%', q)
    )
    if not item:
        return ok(handler, None)

    item['_fee'] = storage_fee(item)
    ok(handler, item)


# ── ORDERS ───────────────────────────────────────────────────

def handle_orders(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)

    order_id = parts[2] if len(parts) > 2 else None
    action   = parts[3] if len(parts) > 3 else None

    if method == 'GET'    and not order_id:         return get_orders(handler)
    if method == 'POST'   and not order_id:         return add_order(handler)
    if method == 'PATCH'  and action == 'status':   return update_order_status(handler, order_id)
    if method == 'POST'   and action == 'receipt':  return manual_receipt(handler, order_id)
    if method == 'DELETE' and order_id:             return delete_order(handler, order_id)
    fail(handler, 'Not found', 404)


def get_orders(handler):
    qs   = parse_qs(urlparse(handler.path).query)
    t    = qs.get('type', [''])[0]
    rows = db.query("SELECT * FROM orders WHERE order_type=?", (t,)) if t and t != 'all' \
           else db.query("SELECT * FROM orders")
    for r in rows:
        r['value']        = float(r['value'])
        r['auto_receipt'] = bool(r['auto_receipt'])
    ok(handler, sort_by_date_desc(rows))


def add_order(handler):
    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    party = (body.get('party') or '').strip()
    if not party:
        return fail(handler, 'Party name required')

    oid    = uid()
    ref    = 'ORD-' + uid()[:6].upper()
    otype  = body.get('order_type', 'outbound')
    items  = (body.get('items_description') or '').strip()
    value  = float(body.get('value') or 0)
    status = body.get('status', 'pending')
    auto   = 1 if body.get('auto_receipt') in (True, 'yes', 1) else 0

    db.execute(
        """INSERT INTO orders
               (id,order_id,order_type,party,items_description,value,status,auto_receipt)
           VALUES (?,?,?,?,?,?,?,?)""",
        (oid, ref, otype, party, items, value, status, auto)
    )
    order = db.query_one("SELECT * FROM orders WHERE id=?", (oid,))
    order['value']        = float(order['value'])
    order['auto_receipt'] = bool(order['auto_receipt'])

    # Objective iv — auto receipt
    if status == 'completed' and auto:
        receipt = generate_receipt(order)
        order['receipt_id'] = receipt['id']
        log_activity(f"Receipt issued: {receipt['receipt_id']} for {party}", 'cyan')

    log_activity(f"Order logged: {ref} ({otype}) — {party}", 'accent')
    ok(handler, order, 201)


def update_order_status(handler, order_id):
    order = db.query_one("SELECT * FROM orders WHERE id=?", (order_id,))
    if not order:
        return fail(handler, 'Order not found', 404)
    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    status = body.get('status', order['status'])
    auto   = 1 if body.get('auto_receipt') in (True, 'yes', 1) else int(order['auto_receipt'])

    db.execute(
        "UPDATE orders SET status=?, auto_receipt=?, updated_at=datetime('now') WHERE id=?",
        (status, auto, order_id)
    )
    order = db.query_one("SELECT * FROM orders WHERE id=?", (order_id,))
    order['value']        = float(order['value'])
    order['auto_receipt'] = bool(order['auto_receipt'])

    # Objective iv
    if status == 'completed' and auto and not order.get('receipt_id'):
        receipt = generate_receipt(order)
        order['receipt_id'] = receipt['id']
        log_activity(f"Receipt issued: {receipt['receipt_id']} for {order['party']}", 'cyan')

    log_activity(f"Order {order['order_id']} → {status.upper()}", 'amber')
    ok(handler, order)


def manual_receipt(handler, order_id):
    order = db.query_one("SELECT * FROM orders WHERE id=?", (order_id,))
    if not order:
        return fail(handler, 'Order not found', 404)
    if order.get('receipt_id'):
        rec = db.query_one("SELECT * FROM receipts WHERE id=?", (order['receipt_id'],))
        return ok(handler, rec)
    order['value'] = float(order['value'])
    receipt = generate_receipt(order)
    log_activity(f"Receipt manually issued: {receipt['receipt_id']}", 'cyan')
    ok(handler, receipt, 201)


def delete_order(handler, order_id):
    order = db.query_one("SELECT * FROM orders WHERE id=?", (order_id,))
    if not order:
        return fail(handler, 'Order not found', 404)
    db.execute("DELETE FROM orders WHERE id=?", (order_id,))
    log_activity(f"Order deleted: {order['order_id']}", 'red')
    ok(handler, {'deleted': order_id})


# ── RECEIPTS ─────────────────────────────────────────────────

def handle_receipts(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)
    rec_id = parts[2] if len(parts) > 2 else None

    if method == 'GET' and not rec_id:
        rows = db.query("SELECT * FROM receipts ORDER BY issued_at DESC")
        for r in rows: r['amount'] = float(r['amount'])
        return ok(handler, rows)

    if method == 'GET' and rec_id:
        rec = db.query_one("SELECT * FROM receipts WHERE id=?", (rec_id,))
        if not rec: return fail(handler, 'Receipt not found', 404)
        rec['amount'] = float(rec['amount'])
        return ok(handler, rec)

    fail(handler, 'Method not allowed', 405)


# ── EMPLOYEES (admin management) ─────────────────────────────

def handle_employees(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)

    emp_id = parts[2] if len(parts) > 2 else None
    action = parts[3] if len(parts) > 3 else None

    if method == 'GET'    and not emp_id:            return get_employees(handler)
    if method == 'POST'   and not emp_id:            return add_employee(handler)
    if method == 'DELETE' and emp_id:                return delete_employee(handler, emp_id)
    if method == 'POST'   and action == 'clock-in':  return admin_clock_in(handler, emp_id)
    if method == 'POST'   and action == 'clock-out': return admin_clock_out(handler, emp_id)
    fail(handler, 'Not found', 404)


def get_employees(handler):
    emps    = db.query("SELECT * FROM employees")
    emps    = sort_by_role(emps)

    # Build hash maps O(c) + O(a) — avoid O(e×a) per-employee queries
    clocked_rows = db.query("SELECT employee_id FROM attendance WHERE clock_out IS NULL")
    clocked_set  = {r['employee_id']: True for r in clocked_rows}

    hours_rows   = db.query(
        "SELECT employee_id, COALESCE(SUM(hours),0) AS total FROM attendance WHERE clock_out IS NOT NULL GROUP BY employee_id"
    )
    hours_map    = {r['employee_id']: float(r['total']) for r in hours_rows}

    for e in emps:
        e['clocked_in']  = e['id'] in clocked_set
        e['total_hours'] = round(hours_map.get(e['id'], 0.0), 2)
        e['hourly_rate'] = float(e['hourly_rate'])
        if e['clocked_in']:
            ci = db.query_one(
                "SELECT clock_in FROM attendance WHERE employee_id=? AND clock_out IS NULL LIMIT 1",
                (e['id'],)
            )
            e['clock_in_time'] = ci['clock_in'] if ci else None

    ok(handler, emps)


def add_employee(handler):
    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    name = (body.get('name') or '').strip()
    code = (body.get('employee_code') or '').strip()
    if not name or not code:
        return fail(handler, 'Name and Employee ID required')

    if db.query_one("SELECT id FROM employees WHERE employee_code=?", (code,)):
        return fail(handler, f'Employee ID {code} already exists')

    emp_id = uid()
    db.execute(
        """INSERT INTO employees
               (id,employee_code,name,role,bay,hourly_rate,shift,phone,national_id)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            emp_id, code, name,
            body.get('role', 'Warehouse Worker'),
            (body.get('bay') or '').strip(),
            float(body.get('hourly_rate') or 250),
            body.get('shift', 'Day (06:00-14:00)'),
            (body.get('phone') or '').strip(),
            (body.get('national_id') or '').strip(),
        )
    )
    emp = db.query_one("SELECT * FROM employees WHERE id=?", (emp_id,))
    emp['clocked_in']  = False
    emp['total_hours'] = 0.0
    emp['hourly_rate'] = float(emp['hourly_rate'])

    # Auto-create login if username + password provided
    username = (body.get('username') or '').strip()
    password = (body.get('password') or '').strip()
    if username and password:
        salt, pw_hash = hash_password(password)
        db.execute(
            "INSERT INTO users (id,username,password_hash,salt,role,employee_id) VALUES (?,?,?,?,?,?)",
            (uid(), username, pw_hash, salt, 'employee', emp_id)
        )
        emp['login_created'] = True
        log_activity(f"Employee + login created: {name} ({code})", 'purple')
    else:
        emp['login_created'] = False
        log_activity(f"Employee registered: {name} ({code})", 'purple')

    ok(handler, emp, 201)


def delete_employee(handler, emp_id):
    emp = db.query_one("SELECT * FROM employees WHERE id=?", (emp_id,))
    if not emp:
        return fail(handler, 'Employee not found', 404)
    db.execute("DELETE FROM employees WHERE id=?", (emp_id,))
    db.execute("DELETE FROM users WHERE employee_id=?", (emp_id,))
    log_activity(f"Employee removed: {emp['name']}", 'red')
    ok(handler, {'deleted': emp_id})


def admin_clock_in(handler, emp_id):
    emp = db.query_one("SELECT * FROM employees WHERE id=?", (emp_id,))
    if not emp:
        return fail(handler, 'Employee not found', 404)
    if db.query_one("SELECT id FROM attendance WHERE employee_id=? AND clock_out IS NULL", (emp_id,)):
        return fail(handler, f"{emp['name']} is already clocked in")
    rid   = uid()
    now   = datetime.now(timezone.utc).isoformat()
    today = datetime.now().strftime('%Y-%m-%d')
    db.execute(
        "INSERT INTO attendance (id,employee_id,name,role,clock_in,date) VALUES (?,?,?,?,?,?)",
        (rid, emp_id, emp['name'], emp['role'], now, today)
    )
    log_activity(f"{emp['name']} clocked IN (admin)", 'green')
    ok(handler, db.query_one("SELECT * FROM attendance WHERE id=?", (rid,)))


def admin_clock_out(handler, emp_id):
    emp = db.query_one("SELECT * FROM employees WHERE id=?", (emp_id,))
    if not emp:
        return fail(handler, 'Employee not found', 404)
    sess = db.query_one("SELECT * FROM attendance WHERE employee_id=? AND clock_out IS NULL", (emp_id,))
    if not sess:
        return fail(handler, f"{emp['name']} is not clocked in")
    now   = datetime.now(timezone.utc).isoformat()
    hours = round((datetime.fromisoformat(now) - datetime.fromisoformat(sess['clock_in'])).total_seconds() / 3600, 2)
    db.execute("UPDATE attendance SET clock_out=?, hours=? WHERE id=?", (now, hours, sess['id']))
    log_activity(f"{emp['name']} clocked OUT — {hours}h (admin)", 'amber')
    ok(handler, {**sess, 'clock_out': now, 'hours': hours, 'hours_worked': hours, 'name': emp['name']})


# ── ATTENDANCE ───────────────────────────────────────────────

def handle_attendance(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)
    if method != 'GET':
        return fail(handler, 'Method not allowed', 405)
    rows = db.query("SELECT * FROM attendance ORDER BY clock_in DESC")
    for r in rows:
        r['hours']         = float(r['hours']) if r['hours'] is not None else None
        r['employee_name'] = r['name']
    ok(handler, rows)


# ── PAYROLL ──────────────────────────────────────────────────

def handle_payroll(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)

    action = parts[2] if len(parts) > 2 else ''

    if method == 'GET' and not action:
        emps     = db.query("SELECT * FROM employees")
        att_rows = db.query("SELECT employee_id, clock_in, clock_out FROM attendance WHERE clock_out IS NOT NULL")
        enriched = enrich_all_payroll(emps, att_rows)
        return ok(handler, sort_by_role(enriched))

    if method == 'POST' and action == 'process':
        emps     = db.query("SELECT * FROM employees")
        att_rows = db.query("SELECT employee_id, clock_in, clock_out FROM attendance WHERE clock_out IS NOT NULL")
        enriched = enrich_all_payroll(emps, att_rows)
        summary  = payroll_summary(enriched)
        log_activity(
            f"Payroll processed: KES {summary['total_net']:,.0f} net for {summary['employee_count']} staff",
            'green'
        )
        return ok(handler, {**summary, 'employees': enriched})

    fail(handler, 'Not found', 404)


# ── SUPPLIERS ────────────────────────────────────────────────

def handle_suppliers(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)

    sup_id = parts[2] if len(parts) > 2 else None

    if method == 'GET' and not sup_id:
        qs   = parse_qs(urlparse(handler.path).query)
        q    = qs.get('q', [''])[0].strip()
        rows = db.query(
            "SELECT * FROM suppliers WHERE company_name LIKE ? OR category LIKE ? ORDER BY company_name",
            (f'%{q}%', f'%{q}%')
        ) if q else db.query("SELECT * FROM suppliers ORDER BY company_name")
        return ok(handler, rows)

    if method == 'POST' and not sup_id:
        try:
            length = int(handler.headers.get('Content-Length', 0))
            body   = json.loads(handler.rfile.read(length))
        except Exception:
            return fail(handler, 'Invalid JSON')
        name = (body.get('company_name') or '').strip()
        if not name:
            return fail(handler, 'Company name required')
        sid = uid()
        db.execute(
            "INSERT INTO suppliers (id,company_name,contact_person,email,phone,category) VALUES (?,?,?,?,?,?)",
            (sid, name,
             (body.get('contact_person') or '').strip(),
             (body.get('email') or '').strip(),
             (body.get('phone') or '').strip(),
             (body.get('category') or 'General').strip())
        )
        sup = db.query_one("SELECT * FROM suppliers WHERE id=?", (sid,))
        log_activity(f"Supplier registered: {name}", 'accent')
        return ok(handler, sup, 201)

    if method == 'DELETE' and sup_id:
        sup = db.query_one("SELECT * FROM suppliers WHERE id=?", (sup_id,))
        if not sup: return fail(handler, 'Supplier not found', 404)
        db.execute("DELETE FROM suppliers WHERE id=?", (sup_id,))
        log_activity(f"Supplier removed: {sup['company_name']}", 'red')
        return ok(handler, {'deleted': sup_id})

    fail(handler, 'Not found', 404)


# ── REPORTS ──────────────────────────────────────────────────

def handle_reports(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)
    if method != 'GET':
        return fail(handler, 'Method not allowed', 405)

    inv_all   = db.query("SELECT * FROM inventory")
    emps      = db.query("SELECT * FROM employees")
    att_rows  = db.query("SELECT employee_id, clock_in, clock_out FROM attendance WHERE clock_out IS NOT NULL")

    # Inventory totals — O(n)
    total_units = sum(int(i['quantity']) for i in inv_all)
    out_of_stock = sum(1 for i in inv_all if int(i['quantity']) == 0)

    # Category breakdown — O(n) single pass, hash map O(k) space
    cat_map = {}
    for item in inv_all:
        cat = item['category'] or 'General'
        if cat not in cat_map:
            cat_map[cat] = {'category': cat, 'count': 0, 'units': 0, 'low_stock': 0, 'value': 0.0}
        cat_map[cat]['count']    += 1
        cat_map[cat]['units']    += int(item['quantity'])
        cat_map[cat]['value']    += float(item['unit_price']) * int(item['quantity'])
        if int(item['quantity']) <= int(item['restock_threshold']):
            cat_map[cat]['low_stock'] += 1
    categories = sort_by_category(list(cat_map.values()))

    # Orders
    completed     = db.scalar("SELECT COUNT(*) FROM orders WHERE status='completed'") or 0
    total_revenue = float(db.scalar("SELECT COALESCE(SUM(value),0) FROM orders WHERE status='completed'") or 0)

    # Workforce O(a+e)
    enriched = enrich_all_payroll(emps, att_rows)
    role_map = {}
    for p in enriched:
        r = p['role']
        if r not in role_map:
            role_map[r] = {'role': r, 'count': 0, 'total_hours': 0.0, 'total_cost': 0.0}
        role_map[r]['count']       += 1
        role_map[r]['total_hours'] += p['total_hours']
        role_map[r]['total_cost']  += p['net']

    # Storage fees O(n)
    fee_breakdown = [storage_fee(i) for i in inv_all]
    total_fees    = sum(f['fee'] for f in fee_breakdown)

    ok(handler, {
        'inventory': {
            'total_units':  total_units,
            'out_of_stock': out_of_stock,
            'by_category':  categories,
        },
        'orders': {
            'completed':     completed,
            'total_revenue': total_revenue,
        },
        'workforce': {
            'by_role': list(role_map.values()),
        },
        'storage_fees': {
            'breakdown': fee_breakdown,
            'total':     total_fees,
        },
    })