"""
api/handlers/auth_handler.py
Endpoints:
  POST /api/auth/login          — admin or employee login
  POST /api/auth/logout         — clear session
  POST /api/auth/create-user    — admin creates employee login (admin only)
  POST /api/auth/change-password — change own password
  GET  /api/auth/me             — return current session info
"""
import json
import uuid
from api import database as db
from api.auth import (
    hash_password, verify_password,
    create_session, delete_session,
    get_token_from_request, get_session,
    make_cookie, clear_cookie
)
from api.utils import ok, fail, uid, log_activity


def handle(handler, method, parts, session):
    action = parts[2] if len(parts) > 2 else ''

    if action == 'login'  and method == 'POST': return login(handler)
    if action == 'logout' and method == 'POST': return logout(handler, session)
    if action == 'me'     and method == 'GET':  return me(handler, session)
    if action == 'create-user'       and method == 'POST': return create_user(handler, session)
    if action == 'change-password'   and method == 'POST': return change_password(handler, session)

    fail(handler, 'Auth endpoint not found', 404)


def login(handler):
    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    username = (body.get('username') or '').strip()
    password = (body.get('password') or '').strip()

    if not username or not password:
        return fail(handler, 'Username and password required')

    user = db.query_one(
        "SELECT * FROM users WHERE username=?", (username,)
    )
    if not user or not verify_password(password, user['salt'], user['password_hash']):
        return fail(handler, 'Invalid username or password', 401)

    token = create_session(user['id'], user['role'], user.get('employee_id'))
    log_activity(f"{user['role'].capitalize()} '{username}' logged in", 'green')

    ok(handler,
       {'role': user['role'], 'username': user['username'],
        'employee_id': user.get('employee_id')},
       extra_headers={'Set-Cookie': make_cookie(token)}
    )


def logout(handler, session):
    token = get_token_from_request(handler)
    if token:
        delete_session(token)
    ok(handler, {'message': 'Logged out'},
       extra_headers={'Set-Cookie': clear_cookie()})


def me(handler, session):
    if not session:
        return fail(handler, 'Not authenticated', 401)
    ok(handler, {
        'user_id':     session['user_id'],
        'role':        session['role'],
        'employee_id': session.get('employee_id'),
    })


def create_user(handler, session):
    """Admin only — create a login for an employee."""
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)

    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    username    = (body.get('username') or '').strip()
    password    = (body.get('password') or '').strip()
    employee_id = body.get('employee_id')
    role        = body.get('role', 'employee')

    if not username or not password:
        return fail(handler, 'Username and password required')

    # Check if user already exists for this employee_id — update instead
    existing_by_emp = db.query_one(
        "SELECT * FROM users WHERE employee_id=?", (employee_id,)
    ) if employee_id else None

    existing_by_name = db.query_one(
        "SELECT * FROM users WHERE username=?", (username,)
    )

    if existing_by_emp:
        # Update existing user — reset username + password
        salt, pw_hash = hash_password(password)
        db.execute(
            "UPDATE users SET username=?, password_hash=?, salt=? WHERE id=?",
            (username, pw_hash, salt, existing_by_emp['id'])
        )
        log_activity(f"Login updated for '{username}' ({role})", 'amber')
        return ok(handler, {'id': existing_by_emp['id'], 'username': username, 'role': role})

    if existing_by_name:
        return fail(handler, f"Username '{username}' already taken by another user")

    user_id       = uid()
    salt, pw_hash = hash_password(password)

    db.execute(
        """INSERT INTO users (id, username, password_hash, salt, role, employee_id)
           VALUES (?,?,?,?,?,?)""",
        (user_id, username, pw_hash, salt, role, employee_id)
    )
    log_activity(f"User account created for '{username}' ({role})", 'purple')
    ok(handler, {'id': user_id, 'username': username, 'role': role}, 201)


def change_password(handler, session):
    """Any logged-in user can change their own password."""
    if not session:
        return fail(handler, 'Not authenticated', 401)

    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    old_pw = (body.get('old_password') or '').strip()
    new_pw = (body.get('new_password') or '').strip()

    if not old_pw or not new_pw:
        return fail(handler, 'old_password and new_password required')
    if len(new_pw) < 6:
        return fail(handler, 'New password must be at least 6 characters')

    user = db.query_one("SELECT * FROM users WHERE id=?", (session['user_id'],))
    if not user or not verify_password(old_pw, user['salt'], user['password_hash']):
        return fail(handler, 'Current password is incorrect', 401)

    salt, pw_hash = hash_password(new_pw)
    db.execute(
        "UPDATE users SET password_hash=?, salt=? WHERE id=?",
        (pw_hash, salt, session['user_id'])
    )
    log_activity(f"Password changed for user '{user['username']}'", 'amber')
    ok(handler, {'message': 'Password changed successfully'})