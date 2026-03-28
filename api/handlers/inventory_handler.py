"""
api/handlers/inventory_handler.py
GET    /api/inventory[?q=]
POST   /api/inventory
PATCH  /api/inventory/<id>/stock
DELETE /api/inventory/<id>
Admin only.
"""
import json
from api import database as db
from api.utils import ok, fail, uid, log_activity, sort_by_bin, storage_fee


def handle(handler, method, parts, session):
    if not session or session['role'] != 'admin':
        return fail(handler, 'Admin access required', 403)

    item_id = parts[2] if len(parts) > 2 else None
    action  = parts[3] if len(parts) > 3 else None

    if method == 'GET'    and not item_id:        return get_all(handler)
    if method == 'POST'   and not item_id:        return add_item(handler)
    if method == 'PATCH'  and item_id == 'stock': return update_stock(handler, parts[2] if len(parts)>2 else None, parts)
    if method == 'PATCH'  and action  == 'stock': return update_stock(handler, item_id, parts)
    if method == 'DELETE' and item_id:            return delete_item(handler, item_id)

    fail(handler, 'Not found', 404)


def get_all(handler):
    from urllib.parse import urlparse, parse_qs
    qs = parse_qs(urlparse(handler.path).query)
    q  = qs.get('q', [''])[0].strip()

    if q:
        like  = f'%{q}%'
        items = db.query(
            "SELECT * FROM inventory WHERE sku LIKE ? OR name LIKE ? OR category LIKE ?",
            (like, like, like)
        )
    else:
        items = db.query("SELECT * FROM inventory")

    # Objective i — insertion sort by bin O(n²), adaptive
    items = sort_by_bin(items)

    # Objective ii — attach live storage fee O(n)
    for item in items:
        item['quantity']          = int(item['quantity'])
        item['restock_threshold'] = int(item['restock_threshold'])
        item['unit_price']        = float(item['unit_price'])
        item['_fee']              = storage_fee(item)

    ok(handler, items)


def add_item(handler):
    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    sku  = (body.get('sku') or '').strip().upper()
    name = (body.get('name') or '').strip()
    if not sku or not name:
        return fail(handler, 'SKU and name required')

    if db.query_one("SELECT id FROM inventory WHERE sku=?", (sku,)):
        return fail(handler, f'SKU {sku} already exists')

    item_id = uid()
    db.execute(
        """INSERT INTO inventory
               (id,sku,name,category,bin_location,quantity,restock_threshold,unit_price,supplier)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            item_id, sku, name,
            (body.get('category') or 'General').strip(),
            (body.get('bin_location') or 'A-01').strip(),
            int(body.get('quantity') or 0),
            int(body.get('restock_threshold') or 10),
            float(body.get('unit_price') or 0),
            (body.get('supplier') or '').strip(),
        )
    )
    item = db.query_one("SELECT * FROM inventory WHERE id=?", (item_id,))
    item['_fee'] = storage_fee(item)
    log_activity(f"New item added: {name} [{sku}] → Bin {item['bin_location']}", 'green')
    ok(handler, item, 201)


def update_stock(handler, item_id, parts):
    # PATCH /api/inventory/<id>/stock
    actual_id = parts[2] if len(parts) > 2 else item_id
    item = db.query_one("SELECT * FROM inventory WHERE id=?", (actual_id,))
    if not item:
        return fail(handler, 'Item not found', 404)
    try:
        length = int(handler.headers.get('Content-Length', 0))
        body   = json.loads(handler.rfile.read(length))
    except Exception:
        return fail(handler, 'Invalid JSON')

    qty = int(body.get('quantity', 0))
    db.execute(
        "UPDATE inventory SET quantity=?, updated_at=datetime('now') WHERE id=?",
        (qty, actual_id)
    )
    item = db.query_one("SELECT * FROM inventory WHERE id=?", (actual_id,))
    item['_fee'] = storage_fee(item)
    log_activity(f"Stock updated: {item['name']} → {qty} units", 'accent')
    ok(handler, item)


def delete_item(handler, item_id):
    item = db.query_one("SELECT * FROM inventory WHERE id=?", (item_id,))
    if not item:
        return fail(handler, 'Item not found', 404)
    db.execute("DELETE FROM inventory WHERE id=?", (item_id,))
    log_activity(f"Item removed: {item['name']} [{item['sku']}]", 'red')
    ok(handler, {'deleted': item_id})