"""
api/handlers/employee_portal_handler.py
Employee-facing endpoints (role = 'employee').
  GET  /api/portal/me            — own profile
  POST /api/portal/clock-in      — clock in
  POST /api/portal/clock-out     — clock out
  GET  /api/portal/attendance    — own attendance history
  GET  /api/portal/payslip       — own payroll breakdown
  GET  /api/portal/status        — currently clocked in or not
"""
from datetime import datetime, timezone
from api import database as db
from api.utils import ok, fail, uid, enrich_payroll, build_hours_map


def handle(handler, method, parts, session):
    if not session:
        return fail(handler, 'Not authenticated', 401)
    # Both admin and employee can use portal endpoints
    action = parts[2] if len(parts) > 2 else ''

    if action == 'me'         and method == 'GET':  return portal_me(handler, session)
    if action == 'clock-in'   and method == 'POST': return clock_in(handler, session)
    if action == 'clock-out'  and method == 'POST': return clock_out(handler, session)
    if action == 'attendance' and method == 'GET':  return own_attendance(handler, session)
    if action == 'payslip'    and method == 'GET':  return own_payslip(handler, session)
    if action == 'status'     and method == 'GET':  return clock_status(handler, session)

    fail(handler, 'Portal endpoint not found', 404)


def _get_employee(session):
    """Resolve employee record from session."""
    emp_id = session.get('employee_id')
    if not emp_id:
        return None
    return db.query_one("SELECT * FROM employees WHERE id=?", (emp_id,))


def portal_me(handler, session):
    emp = _get_employee(session)
    if not emp:
        return fail(handler, 'Employee record not found', 404)

    # Attach clock-in status
    open_session = db.query_one(
        "SELECT * FROM attendance WHERE employee_id=? AND clock_out IS NULL LIMIT 1",
        (emp['id'],)
    )
    emp['clocked_in']   = open_session is not None
    emp['clock_in_time'] = open_session['clock_in'] if open_session else None
    emp['hourly_rate']  = float(emp['hourly_rate'])
    ok(handler, emp)


def clock_in(handler, session):
    emp = _get_employee(session)
    if not emp:
        return fail(handler, 'Employee record not found', 404)

    # Already clocked in?
    existing = db.query_one(
        "SELECT id FROM attendance WHERE employee_id=? AND clock_out IS NULL LIMIT 1",
        (emp['id'],)
    )
    if existing:
        return fail(handler, f"{emp['name']} is already clocked in")

    record_id = uid()
    now       = datetime.now(timezone.utc).isoformat()
    today     = datetime.now().strftime('%Y-%m-%d')

    db.execute(
        "INSERT INTO attendance (id, employee_id, name, role, clock_in, date) VALUES (?,?,?,?,?,?)",
        (record_id, emp['id'], emp['name'], emp['role'], now, today)
    )
    ok(handler, {
        'id': record_id, 'employee_id': emp['id'],
        'name': emp['name'], 'clock_in': now, 'date': today,
        'message': f"✓ {emp['name']} clocked IN at {_fmt_time(now)}"
    })


def clock_out(handler, session):
    emp = _get_employee(session)
    if not emp:
        return fail(handler, 'Employee record not found', 404)

    session_row = db.query_one(
        "SELECT * FROM attendance WHERE employee_id=? AND clock_out IS NULL LIMIT 1",
        (emp['id'],)
    )
    if not session_row:
        return fail(handler, f"{emp['name']} is not clocked in")

    now   = datetime.now(timezone.utc).isoformat()
    hours = round(
        (datetime.fromisoformat(now) - datetime.fromisoformat(session_row['clock_in'])).total_seconds() / 3600,
        2
    )
    db.execute(
        "UPDATE attendance SET clock_out=?, hours=? WHERE id=?",
        (now, hours, session_row['id'])
    )
    ok(handler, {
        'id': session_row['id'],
        'employee_id': emp['id'],
        'name': emp['name'],
        'clock_in': session_row['clock_in'],
        'clock_out': now,
        'hours_worked': hours,
        'message': f"✓ {emp['name']} clocked OUT — {hours:.2f}h logged"
    })


def own_attendance(handler, session):
    emp = _get_employee(session)
    if not emp:
        return fail(handler, 'Employee record not found', 404)

    rows = db.query(
        "SELECT * FROM attendance WHERE employee_id=? ORDER BY clock_in DESC",
        (emp['id'],)
    )
    for r in rows:
        r['hours'] = float(r['hours']) if r['hours'] is not None else None
    ok(handler, rows)


def own_payslip(handler, session):
    emp = _get_employee(session)
    if not emp:
        return fail(handler, 'Employee record not found', 404)

    att_rows = db.query(
        "SELECT employee_id, clock_in, clock_out FROM attendance WHERE employee_id=? AND clock_out IS NOT NULL",
        (emp['id'],)
    )
    hours_map = build_hours_map(att_rows)
    emp['hourly_rate'] = float(emp['hourly_rate'])
    payslip = enrich_payroll(emp, hours_map)
    ok(handler, payslip)


def clock_status(handler, session):
    emp = _get_employee(session)
    if not emp:
        return fail(handler, 'Employee record not found', 404)

    open_session = db.query_one(
        "SELECT * FROM attendance WHERE employee_id=? AND clock_out IS NULL LIMIT 1",
        (emp['id'],)
    )
    ok(handler, {
        'clocked_in':   open_session is not None,
        'clock_in_time': open_session['clock_in'] if open_session else None,
        'employee':     emp['name'],
        'shift':        emp.get('shift'),
    })


def _fmt_time(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso)
        return dt.strftime('%H:%M')
    except Exception:
        return iso