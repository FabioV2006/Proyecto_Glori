"""Préstamo simulado en quincenas vencidas."""

import re
from decimal import Context, Decimal, DecimalException, localcontext

from .finance import (MAX_CREDIT_PERIODS, PERIOD_DAYS, STORE_LOAN_LIMIT, ZERO, billed_amounts, french_payment, installment_amounts, money,
                      period_percent, rate_text, round7)


def positive(value, label, decimals=16):
    raw = str(value)
    if not re.fullmatch(rf"[0-9]{{1,16}}(?:\.[0-9]{{1,{decimals}}})?", raw) or Decimal(raw) <= 0:
        raise ValueError(f"{label} debe ser mayor que cero (hasta 16 dígitos enteros y {decimals} decimales).")
    return Decimal(raw)


def simulate(payload):
    required = {"principal", "tea", "late_tea", "periods"}
    if not required <= payload.keys() or payload.keys() - required - {"rate_change", "months"}:
        raise ValueError("Indica monto, TEA, TEA de mora, plazo y configuración por periodo.")
    principal = positive(payload["principal"], "El monto", decimals=2)
    if principal > STORE_LOAN_LIMIT:
        raise ValueError(f"El monto supera el tope de la tienda de S/ {STORE_LOAN_LIMIT:.2f}.")
    tea = positive(payload["tea"], "La TEA", decimals=7)
    late_tea = positive(payload["late_tea"], "La TEA de mora", decimals=7)
    periods = payload["periods"]
    if not isinstance(periods, list) or not 1 <= len(periods) <= MAX_CREDIT_PERIODS:
        raise ValueError(f"Selecciona de 1 a {MAX_CREDIT_PERIODS} cuotas quincenales.")
    if "months" in payload:
        months = payload["months"]
        if type(months) is not int or 2 * months != len(periods):
            raise ValueError("El plazo anterior en meses debe coincidir con las cuotas.")
    for row in periods:
        if not isinstance(row, dict) or row.get("grace") not in ("normal", "total"):
            raise ValueError("Selecciona Sin gracia o Gracia total.")
        days = row.get("days")
        if type(days) is not int or days < 0:
            raise ValueError("Los días de demora deben ser enteros mayores o iguales a cero.")
        if row["grace"] == "total" and days:
            raise ValueError("Un periodo con gracia total no admite días de demora.")
    if periods[-1]["grace"] == "total":
        raise ValueError("La última cuota debe quedar sin gracia para cancelar el préstamo.")
    change = payload.get("rate_change")
    if change is not None:
        if (not isinstance(change, dict) or type(change.get("period")) is not int
                or not 2 <= change["period"] <= len(periods)):
            raise ValueError("El cambio de TEA debe empezar entre la segunda y la última cuota.")
        change = (change["period"] - 1, positive(change.get("tea"), "La nueva TEA", decimals=7))
    try:
        with localcontext(Context(prec=80)):
            annual = [tea] * len(periods)
            if change:
                start, new_tea = change
                annual[start:] = [new_tea] * (len(periods) - start)
            result = schedule(principal, annual, late_tea / 100, periods)
            return {**result, "price": money(principal), "period_count": len(periods),
                    "months": len(periods) // 2 if len(periods) % 2 == 0 else None,
                    "period_days": PERIOD_DAYS, "late_tea": rate_text(late_tea)}
    except DecimalException as exc:
        raise ValueError("El resultado excede la precisión admitida. Revisa las tasas y los días.") from exc


def schedule(principal, annual, late_tea, periods, period_days=PERIOD_DAYS):
    rates = {tea: period_percent(dict(kind="effective", value=tea / 100, period_days=360), period_days)
             for tea in set(annual)}
    moratory = dict(kind="effective", value=late_tea, period_days=360)
    grace_flags = [row["grace"] == "total" for row in periods]
    balance = principal
    rows = []
    interests = payments = penalties = ZERO
    for i, row in enumerate(periods):
        effective = rates[annual[i]]
        if i == 0 or annual[i] != annual[i-1]:
            fixed = french_payment(balance, effective, grace_flags[i:])
        grace = grace_flags[i]
        _, due, _, closing = installment_amounts(balance, effective, fixed, grace=grace, last=i == len(periods)-1)
        interest, payment, capital = billed_amounts(balance, closing, due, grace=grace)
        late = period_percent(moratory, row["days"]) if row["days"] else ZERO
        penalty = money(round7(payment * late / 100))
        rows.append(dict(period=i+1, day=(i+1)*period_days, opening=money(balance), interest=interest,
                         tea=rate_text(annual[i]), rate_percent=rate_text(effective), late_percent=rate_text(late),
                         payment=payment, capital=capital, closing=money(closing),
                         penalty=penalty, total=payment+penalty))
        interests += interest
        payments += payment
        penalties += penalty
        balance = closing
    return dict(rows=rows, principal=money(principal), interest=interests,
                penalty=penalties, total=payments+penalties)
