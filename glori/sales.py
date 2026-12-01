from datetime import datetime, timezone
from decimal import DecimalException

from flask import Blueprint, abort, current_app, g, jsonify
from psycopg.types.json import Jsonb

from . import access, data
from .catalog import credit_periods, insert, integer
from .db import connection
from .finance import PERIOD_DAYS, STORE_LOAN_CURRENCY, STORE_LOAN_LIMIT, ZERO, period_percent, quote, rate_text

bp = Blueprint("sales", __name__, url_prefix="/api")


def client_for_shop(db, client_id, *, lock=False):
    query = """SELECT c.*,u.active,s.timezone FROM clients c
               JOIN users u ON u.id=c.user_id JOIN shops s ON s.id=c.shop_id
               WHERE c.shop_id=%s AND c.id=%s"""
    if lock:
        query += " FOR UPDATE OF c,u"
    row = db.execute(query, (g.user["shop_id"], client_id)).fetchone()
    if not row:
        abort(404, "Cliente no encontrado.")
    return row


def instant(raw=None):
    if raw in (None, ""):
        clock = current_app.config.get("CLOCK")
        return clock() if clock else datetime.now(timezone.utc)
    if not (current_app.testing or current_app.config.get("DEMO_DATES")):
        abort(400, "La fecha de registro se toma del servidor.")
    try:
        value = datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        abort(400, "Fecha y hora inválidas.")
    if value.utcoffset() is None:
        abort(400, "La fecha requiere un desplazamiento horario.")
    return value.astimezone(timezone.utc)


def available(db, client):
    used = db.execute(
        """SELECT COALESCE(sum(principal_pending),0) AS used
           FROM sales WHERE shop_id=%s AND client_id=%s AND currency=%s""",
        (client["shop_id"], client["id"], client["currency"]),
    ).fetchone()["used"]
    return client["credit_limit"] - used


def shop_credit(db, shop_id):
    outstanding = db.execute(
        """SELECT COALESCE(sum(principal_pending),0) AS capital
           FROM sales WHERE shop_id=%s AND currency=%s AND principal_pending>0""",
        (shop_id, STORE_LOAN_CURRENCY),
    ).fetchone()["capital"]
    return dict(loan_limit=STORE_LOAN_LIMIT, loan_available=max(ZERO, STORE_LOAN_LIMIT - outstanding))


def format_sale(plan):
    dates = {key: plan[key].isoformat() for key in ("sold_at", "cutoff_at", "reference_due")}
    return {**plan, **dates, "installments": [
        {**item, "due": item["due"].isoformat()} for item in plan["installments"]
    ]}


def prepare(db, payload, *, lock):
    client = client_for_shop(db, integer(payload, "client_id", 1, 2**53-1), lock=lock)
    if not client["active"]:
        abort(409, "El cliente está inactivo.")
    if client["currency"] != STORE_LOAN_CURRENCY:
        abort(409, "El tope de préstamos de la tienda está en soles. Selecciona un cliente con moneda PEN.")
    mode = payload.get("mode", "fortnightly")
    if mode != "fortnightly":
        abort(400, "Las ventas nuevas se financian únicamente con cuotas cada 15 días.")
    periods = credit_periods(payload, "period_count", "months", client["max_periods"])
    sold_at = instant(payload.get("sold_at"))
    requested_lines = payload.get("lines")
    if not isinstance(requested_lines, list) or not 1 <= len(requested_lines) <= 100:
        abort(400, "Agrega de 1 a 100 líneas de venta.")
    quantities = {}
    for line in requested_lines:
        if not isinstance(line, dict):
            abort(400, "Línea inválida.")
        product_id = integer(line, "product_id", 1, 2**53-1)
        if product_id in quantities:
            abort(400, "Agrupa la cantidad de los ítems repetidos.")
        quantities[product_id] = integer(line, "quantity", 1, 10000)
    query = "SELECT * FROM products WHERE shop_id=%s AND id=ANY(%s) AND active ORDER BY id"
    if lock:
        query += " FOR SHARE"
    products = db.execute(query, (client["shop_id"], list(quantities))).fetchall()
    if len(products) != len(quantities):
        abort(409, "Hay ítems inactivos o ajenos al catálogo de la tienda.")
    lines = []
    for item in products:
        if not item["monthly_allowed"]:
            abort(409, f"{item['name']} no admite el crédito en cuotas.")
        if item["currency"] != client["currency"]:
            abort(409, f"{item['name']} está cotizado en otra moneda.")
        lines.append(dict(
            product_id=item["id"], product_name=item["name"], description=item["description"],
            unit=item["unit"], quantity=quantities[item["id"]], price=item["credit_price"],
        ))
    principal = sum(row["price"] * row["quantity"] for row in lines)
    credit = available(db, client)
    if principal > credit:
        abort(409, f"La venta de {client['currency']} {principal:.2f} supera el crédito disponible de {client['currency']} {credit:.2f}.")
    if lock:
        # Serializa confirmaciones de distintos clientes de una misma tienda.
        shop = db.execute("SELECT active FROM shops WHERE id=%s FOR NO KEY UPDATE", (client["shop_id"],)).fetchone()
        if not shop["active"]:
            abort(409, "La tienda está inactiva.")
    capacity = shop_credit(db, client["shop_id"])
    if principal > capacity["loan_available"]:
        abort(409, f"La tienda solo tiene S/ {capacity['loan_available']:.2f} disponibles para prestar "
                   f"de su tope de S/ {capacity['loan_limit']:.2f}.")
    try:
        plan = quote(principal, sold_at, client["timezone"], client, mode, periods)
    except (DecimalException, ValueError):
        abort(400, "No se pudo calcular el cronograma. Revisa el plazo y la tasa del cliente.")
    scope = (client["shop_id"], client["id"], plan["cutoff_at"])
    if db.execute(
        """SELECT 1 FROM statements WHERE shop_id=%s AND client_id=%s AND cutoff_at=%s
           AND due=%s AND currency=%s""", (*scope, plan["reference_due"], client["currency"]),
    ).fetchone():
        abort(409, "Ya se emitió el estado de cuenta de ese ciclo.")
    return client, mode, periods, lines, plan, credit, capacity


def quote_key(plan, client, mode, lines):
    return {
        "reference_due": plan["reference_due"].isoformat(),
        "cutoff_at": plan["cutoff_at"].isoformat(),
        "capital": str(plan["capital"]), "financed_principal": str(plan["financed_principal"]),
        "single_interest": str(plan["single_interest"]),
        "payments": [str(row["amount"]) for row in plan["installments"]],
        "mode": mode, "currency": client["currency"], "compensatory": client["compensatory"],
        "moratory": client["moratory"],
        "lines": [[line["product_id"], line["quantity"], str(line["price"])] for line in lines],
    }


@bp.post("/sales/preview")
@access("shop")
def preview():
    client, mode, _, lines, plan, credit, capacity = prepare(connection(), data(), lock=False)
    return jsonify({
        **format_sale(plan), "lines": lines, "credit_available": credit, "currency": client["currency"],
        "mode": mode, **capacity, **rate_details(client["compensatory"], PERIOD_DAYS),
        "expected": quote_key(plan, client, mode, lines),
    })


@bp.post("/sales")
@access("shop")
def confirm():
    db = connection()
    payload = data()
    client, mode, periods, lines, plan, credit, capacity = prepare(db, payload, lock=True)
    if payload.get("expected") != quote_key(plan, client, mode, lines):
        abort(409, "La cotización cambió. Revisa la nueva vista previa antes de confirmar.")
    sale = store_sale(db, client, mode, periods, lines, plan)
    capacity["loan_available"] -= plan["financed_principal"]
    db.commit()
    return jsonify({
        **format_sale(plan), "id": sale["id"], "mode": mode, "lines": lines,
        "currency": client["currency"], "credit_available": credit - plan["financed_principal"],
        **capacity, **rate_details(client["compensatory"], PERIOD_DAYS),
    }), 201


def store_sale(db, client, mode, term, lines, plan):
    terms = {key: client[key] for key in (
        "cutoff_day", "payment_day", "compensatory", "moratory", "timezone", "max_periods",
    )}
    terms["cutoff_time"] = client["cutoff_time"].isoformat()
    if mode == "fortnightly":
        terms.update(calculation_version=2, **rate_details(client["compensatory"], PERIOD_DAYS))
    shop_id = client["shop_id"]
    sale = insert(db, "sales", {
        **{key: value for key, value in plan.items() if key != "installments"},
        "shop_id": shop_id, "client_id": client["id"], "currency": client["currency"],
        "mode": mode, "months": term if mode != "fortnightly" else None,
        "period_count": term if mode == "fortnightly" else None, "terms": Jsonb(terms),
        "principal_pending": plan["financed_principal"],
    })
    for item in lines:
        insert(db, "sale_lines", {**item, "shop_id": shop_id, "sale_id": sale["id"]})
    for item in plan["installments"]:
        insert(db, "installments", {**item, "shop_id": shop_id, "sale_id": sale["id"]})
    return sale


def rate_details(rate, days):
    return dict(tea=rate_text(period_percent(rate, 360)), period_days=days,
                period_rate=rate_text(period_percent(rate, days)))


@bp.get("/clients/<int:client_id>/schedules")
@access("shop")
def schedules(client_id):
    db = connection()
    client = client_for_shop(db, client_id)
    rows = db.execute(
        """SELECT id,sold_at,cutoff_at,reference_due,currency,capital,financed_principal,
                  principal_pending,grace_days,grace_interest,terms,mode,months,period_count
           FROM sales WHERE shop_id=%s AND client_id=%s AND mode IN ('monthly','fortnightly')
           ORDER BY sold_at DESC,id DESC""", (client["shop_id"], client_id),
    ).fetchall()
    for sale in rows:
        terms = sale.pop("terms")
        days = PERIOD_DAYS if sale["mode"] == "fortnightly" else 30
        sale.update(rate_details(terms["compensatory"], days))
        if terms.get("calculation_version") == 2:
            sale.update({field: terms[field] for field in ("tea", "period_rate")})
        sale["installments"] = db.execute(
            """SELECT i.sequence,i.due,i.opening,i.interest,i.capital,i.amount,i.closing,
                      pa.payment_id IS NOT NULL AS paid
               FROM installments i LEFT JOIN payment_allocations pa ON pa.installment_id=i.id
               WHERE i.shop_id=%s AND i.sale_id=%s ORDER BY i.sequence""",
            (client["shop_id"], sale["id"]),
        ).fetchall()
    return jsonify([format_sale(row) for row in rows])
