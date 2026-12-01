"""Cálculos SI642 independientes de Flask y PostgreSQL."""

from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext
from zoneinfo import ZoneInfo

ZERO = Decimal("0.00")
PERIOD_DAYS = 15
MAX_CREDIT_MONTHS = 3
STORE_LOAN_LIMIT = Decimal("2000.00")
STORE_LOAN_CURRENCY = "PEN"


def money(amount):
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def round7(value):
    with localcontext() as context:
        context.prec = max(context.prec, value.adjusted() + 10)
        return value.quantize(Decimal("0.0000001"), rounding=ROUND_HALF_UP)


def rate_text(rate):
    return format(round7(rate), "f")


def period_percent(rate, days):
    """La tasa operativa se redondea como porcentaje, igual que en la tabla."""
    with localcontext(Context(prec=55)):
        return round7((factor(rate, days) - 1) * 100)


def french_payment(balance, rate_percent, grace_flags):
    growth = 1 + rate_percent / 100
    weight = Decimal(0)
    for grace in reversed(grace_flags):
        weight = round7((weight + int(not grace)) / growth)
    return round7(balance / weight)


def installment_amounts(balance, rate_percent, fixed, *, grace, last):
    interest_due = round7(balance * rate_percent / 100)
    if grace:
        return interest_due, ZERO, ZERO, round7(balance + interest_due)
    payment = round7(balance + interest_due) if last else min(fixed, round7(balance + interest_due))
    if payment < interest_due:
        raise ValueError("La cuota calculada no cubre el interés de ese periodo. Revisa el plazo y la gracia.")
    capital = round7(payment - interest_due)
    return interest_due, payment, capital, round7(balance - capital)


def billed_amounts(opening, closing, payment, *, grace):
    """Convierte el cálculo en céntimos conciliables para cobrar la cuota."""
    if grace:
        return money(closing) - money(opening), ZERO, ZERO
    capital = money(opening) - money(closing)
    amount = max(money(payment), capital)
    return amount - capital, amount, capital


def factor(rate, days):
    value = Decimal(rate["value"])
    if not days or not value:
        return Decimal(1)
    with localcontext(Context(prec=55 + max(0, -value.adjusted()))):
        if rate["kind"] == "nominal":
            cap = Decimal(rate["capitalization_days"])
            return (1 + value * cap / 360) ** (Decimal(days) / cap)
        return (1 + value) ** (Decimal(days) / rate["period_days"])


def interest(amount, rate, days):
    with localcontext(Context(prec=55)):
        return money(round7(amount * period_percent(rate, days) / 100))


def month_day(origin, offset, day):
    year, month_index = divmod(origin.year * 12 + origin.month - 1 + offset, 12)
    month = month_index + 1
    return date(year, month, min(day, monthrange(year, month)[1]))


def cycle(sold_at, zone, cutoff_day, cutoff_time, payment_day):
    local_zone = ZoneInfo(zone)
    local_date = sold_at.astimezone(local_zone).date()

    def cutoff(offset):
        day = month_day(local_date, offset, cutoff_day)
        return datetime.combine(day, cutoff_time, local_zone).astimezone(timezone.utc)

    cutoff_at = cutoff(0)
    if sold_at > cutoff_at:
        cutoff_at = cutoff(1)
    cutoff_date = cutoff_at.astimezone(local_zone).date()
    due = month_day(cutoff_date, 0, payment_day)
    if due <= cutoff_date:
        due = month_day(cutoff_date, 1, payment_day)
    return local_date, cutoff_at, due


def due_cutoff(due, zone):
    return datetime.combine(due - timedelta(days=1), time.max, ZoneInfo(zone)).astimezone(timezone.utc)


def quote(principal, sold_at, zone, terms, mode, months):
    local_date, cutoff_at, anchor = cycle(
        sold_at, zone, terms["cutoff_day"], terms["cutoff_time"], terms["payment_day"]
    )
    days = (anchor - local_date).days
    rate = terms["compensatory"]
    rows = []
    monthly = mode == "monthly"
    fortnightly = mode == "fortnightly"
    if fortnightly:
        anchor = local_date + timedelta(days=PERIOD_DAYS)
        cutoff_at = due_cutoff(anchor, zone)
        days = PERIOD_DAYS
    grace = interest(principal, rate, days) if monthly else ZERO
    financed = principal + grace
    single_interest = interest(principal, rate, days) if mode == "single" else ZERO
    if fortnightly:
        with localcontext(Context(prec=55)):
            periods = months * 2
            effective = period_percent(rate, PERIOD_DAYS)
            fixed = french_payment(financed, effective, [False] * periods)
            balance = financed
            for n in range(1, periods + 1):
                _, payment, _, closing = installment_amounts(balance, effective, fixed, grace=False, last=n == periods)
                posted_interest, posted_payment, posted_capital = billed_amounts(balance, closing, payment, grace=False)
                rows.append(dict(sequence=n, due=anchor + timedelta(days=PERIOD_DAYS*(n-1)), opening=money(balance),
                                 interest=posted_interest, capital=posted_capital, amount=posted_payment, closing=money(closing)))
                balance = closing
    elif monthly:
        with localcontext(Context(prec=55)):
            periods = months
            period_factor = factor(rate, 30)
            effective = period_factor - 1
            fixed = money(financed / sum(period_factor ** -n for n in range(1, periods + 1)))
            balance = financed
            for n in range(1, periods + 1):
                row_interest = money(balance * effective)
                payoff = balance + row_interest
                payment = payoff if n == periods else min(fixed, payoff)
                capital = payment - row_interest
                rows.append(dict(
                    sequence=n, due=month_day(anchor, n, terms["payment_day"]), opening=balance,
                    interest=row_interest, capital=capital, amount=payment, closing=balance-capital,
                ))
                balance -= capital
    return dict(
        sold_at=sold_at, cutoff_at=cutoff_at, reference_due=anchor, capital=principal,
        financed_principal=financed, grace_days=days if monthly else 0, grace_interest=grace,
        single_interest=single_interest, interest_days=days, installments=rows,
    )
