"""Tesla cost tracking for a personal Tesla (charging + car expenses).

Three protected write endpoints, used by iPhone Shortcuts, each with a
delete-the-latest counterpart for undoing a mistake, plus the read queries
behind the dashboard. The reads are plain functions rather than routes: the only
thing that wants them is the server-rendered dashboard, which calls
get_dashboard() directly (see app/main.py). They were HTTP endpoints while the
page fetched its own data — nothing did after that, so the routes went.

This is the only router left, so it sits beside main.py instead of in a
package of its own.

All monetary values are stored as integers and kWh as floats. The id column
(SERIAL) provides stable ordering for the recent-record queries.
"""

import math
from calendar import monthrange
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import verify_shortcut_api_key
from app.utils import (
    create_record,
    delete_latest_record,
    fetch_recent,
    get_today,
    serialize_row,
)

# Every route here is a write, so the key check sits on the router: a new
# endpoint is protected without having to remember to ask for it.
router = APIRouter(dependencies=[Depends(verify_shortcut_api_key)])
# No NUL bytes: Postgres text can't hold one, so it would fail there as a 500.
RecordLabel = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]*$",
    ),
]
# The largest values the columns hold (bigint amounts, integer reading_km, see
# schema.sql). Anything above is refused here as a 422, instead of failing in
# Postgres as a 500.
Amount = Annotated[int, Field(ge=0, le=2**63 - 1)]
ReadingKm = Annotated[int, Field(ge=0, le=2**31 - 1)]


class ChargingRecordCreate(BaseModel):
    """Payload for creating a charging record (Tesla Supercharger, etc.)."""
    charge_date: date
    provider: RecordLabel
    amount: Amount
    kwh: float = Field(ge=0, allow_inf_nan=False)


class CarExpenseCreate(BaseModel):
    """Payload for recording a car-related expense (insurance, maintenance, etc.)."""
    date: date
    item: RecordLabel
    amount: Amount


class OdometerReadingCreate(BaseModel):
    """Payload for logging a total-odometer reading (the number shown on the car screen)."""
    reading_km: ReadingKm
    # get_today (not date.today) so the default respects APP_TIMEZONE, matching
    # every other date computation in the app (server clock runs on UTC).
    reading_date: date = Field(default_factory=get_today)


# What the study on the dashboard compares electricity with: a mid-size petrol
# car. Assumptions, not measurements; the page prints both next to the result.
PETROL_KM_PER_LITRE = 14
PETROL_PRICE = 32.7  # NT$ per litre, CPC 95 unleaded
PETROL_PRICE_DATE = "2026-12"
# A provider needs this many sessions before the text names it as the
# cheapest or the dearest; one odd session shouldn't decide that.
MIN_SESSIONS = 3
# The insurance runs for a year from this day (month, day), and is paid on it or
# in the weeks before. So the premium paid in 2026 covers 2026-12-28 onwards.
POLICY_START = (12, 28)

# The columns an undo echoes back; the charging ones are also the dashboard table's.
CHARGING_COLUMNS = "charge_date, provider, amount, kwh"
EXPENSE_COLUMNS = "date, item, amount"
ODOMETER_COLUMNS = "reading_km, reading_date"


def _ratio(amount: float, divisor: float | None, empty=None):
    """amount / divisor to two decimals, or `empty` with nothing to divide by."""
    return round(amount / divisor, 2) if divisor else empty


def get_latest_odometer(db: Session) -> int:
    """Return the most recent odometer reading, or 0 if none have been logged yet."""
    reading = db.execute(text("""
        SELECT reading_km
        FROM odometer_readings
        ORDER BY reading_date DESC, id DESC
        LIMIT 1
    """)).scalar()
    return int(reading) if reading is not None else 0


def get_stats(db: Session):
    """Return high-level Tesla cost statistics.

    Includes lifetime totals, average price per kWh, and cost per km based on
    the latest odometer reading. All queries are simple aggregates over the
    entire history (personal use, tables stay small).
    """
    totals_query = text("""
        SELECT
            (SELECT COALESCE(SUM(amount), 0) FROM car_expenses) AS car_expense_total,
            COALESCE(SUM(amount), 0) AS charging_cost,
            COALESCE(SUM(kwh), 0) AS energy_kwh
        FROM charging_records
    """)

    totals = db.execute(totals_query).mappings().one()

    car_expense_total = float(totals["car_expense_total"])
    charging_cost = float(totals["charging_cost"])
    energy_kwh = float(totals["energy_kwh"])

    total_cost = car_expense_total + charging_cost
    odometer_km = get_latest_odometer(db)

    return {
        "total_cost": total_cost,
        "charging_cost": charging_cost,
        "non_charging_cost": car_expense_total,
        "avg_price_per_kwh": _ratio(charging_cost, energy_kwh, empty=0),
        "odometer_km": odometer_km,
        "cost_per_km": _ratio(total_cost, odometer_km, empty=0),
        "charging_cost_per_km": _ratio(charging_cost, odometer_km, empty=0),
        "non_charging_cost_per_km": _ratio(car_expense_total, odometer_km, empty=0),
    }


def get_data_coverage(db: Session):
    """Return collection start dates and the most recent recorded activity."""
    row = db.execute(text("""
        SELECT
            (SELECT MIN(charge_date) FROM charging_records) AS charging_start_date,
            (SELECT MIN(date) FROM car_expenses) AS expenses_start_date,
            GREATEST(
                (SELECT MAX(charge_date) FROM charging_records),
                (SELECT MAX(date) FROM car_expenses),
                (SELECT MAX(reading_date) FROM odometer_readings)
            ) AS last_updated
    """)).mappings().one()
    return serialize_row(row)


def period_windows(today: date) -> tuple[tuple[str, date, date], ...]:
    """The date windows get_period_summary() reports on, as (key, start, end).

    previous_month is only there for the month-over-month comparison: it ends
    on the same day of the month as today (clamped to the month's length), so
    month-to-date is compared with the same number of elapsed days.
    """
    this_month = today.replace(day=1)
    previous_month = (this_month - timedelta(days=1)).replace(day=1)
    previous_comparable_end = previous_month.replace(
        day=min(today.day, monthrange(previous_month.year, previous_month.month)[1])
    )
    return (
        ("current_month", this_month, today),
        ("previous_month", previous_month, previous_comparable_end),
        ("trailing_90_days", today - timedelta(days=89), today),
        # A full year holds every annual charge (insurance, license tax) exactly
        # once, which shorter windows can't promise.
        ("trailing_365_days", today - timedelta(days=364), today),
    )


def odometer_span(
    readings: list[tuple[date, int]], start: date, end: date
) -> tuple[date, date, int] | None:
    """Return (from_date, to_date, km) for the readings that bracket a window.

    readings are (reading_date, reading_km), oldest first. The span runs from
    the last reading before the window to the last reading within it, and is
    None when either is missing or the car did not move between them.
    """
    before = [reading for reading in readings if reading[0] < start]
    upto = [reading for reading in readings if reading[0] <= end]
    if not before or not upto:
        return None
    (from_date, from_km), (to_date, to_km) = before[-1], upto[-1]
    km = to_km - from_km
    return (from_date, to_date, km) if km > 0 else None


def get_period_summary(db: Session):
    """Summarize every period the dashboard can switch between, keyed by name.

    All three are rendered into the page at once and the switch only toggles
    which one is visible, so there is no ?period to choose from. The prior
    month is also queried, but only to derive the current month's
    cost_per_km_change_pct — that row is dropped before returning.

    total_cost covers the calendar window. The per-km figures do not: distance
    is only known between two odometer readings, so they divide the costs
    recorded between those readings (after the first, up to and including the
    second) by the distance between them. Dividing calendar-window costs by
    that distance would mix two different spans whenever a reading does not
    fall exactly on the window's edge. They are null when no span is available.
    """
    today = get_today()
    readings = [
        (row.reading_date, int(row.reading_km))
        for row in db.execute(text("""
            SELECT reading_date, reading_km
            FROM odometer_readings
            ORDER BY reading_date, id
        """))
    ]
    query = text("""
        SELECT
            (SELECT COALESCE(SUM(amount), 0) FROM charging_records
             WHERE charge_date BETWEEN :start_date AND :end_date) AS charging_cost,
            (SELECT COALESCE(SUM(amount), 0) FROM car_expenses
             WHERE date BETWEEN :start_date AND :end_date) AS non_charging_cost,
            (SELECT COALESCE(SUM(amount), 0) FROM charging_records
             WHERE charge_date > :span_from AND charge_date <= :span_to) AS span_charging_cost,
            (SELECT COALESCE(SUM(kwh), 0) FROM charging_records
             WHERE charge_date > :span_from AND charge_date <= :span_to) AS span_energy_kwh,
            (SELECT COALESCE(SUM(amount), 0) FROM car_expenses
             WHERE date > :span_from AND date <= :span_to) AS span_non_charging_cost
    """)
    result = {}
    # Unrounded total cost per km, kept aside for the month-over-month change.
    cost_per_km = {}
    for key, start, end in period_windows(today):
        span_from, span_to, km = odometer_span(readings, start, end) or (None, None, None)
        row = db.execute(query, {
            "start_date": start, "end_date": end,
            "span_from": span_from, "span_to": span_to,
        }).mappings().one()
        span_charging_cost = float(row["span_charging_cost"])
        span_total_cost = span_charging_cost + float(row["span_non_charging_cost"])
        cost_per_km[key] = span_total_cost / km if km else None
        result[key] = {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            # Only the month is still filling up; the trailing windows are
            # always their full length.
            "is_partial": key == "current_month",
            "total_cost": float(row["charging_cost"]) + float(row["non_charging_cost"]),
            "km_driven": km,
            "measured_from": span_from.isoformat() if km else None,
            "measured_to": span_to.isoformat() if km else None,
            "energy_cost_per_km": _ratio(span_charging_cost, km),
            "total_cost_per_km": _ratio(span_total_cost, km),
            "kwh_per_100km": (
                round(float(row["span_energy_kwh"]) / km * 100, 1) if km else None
            ),
        }
    # Only the comparison survives; the template never reads the prior month.
    result.pop("previous_month")
    current, previous = cost_per_km["current_month"], cost_per_km["previous_month"]
    result["current_month"]["cost_per_km_change_pct"] = (
        round((current / previous - 1) * 100, 1)
        if current is not None and previous
        else None
    )
    return result


def month_starts(today: date, count: int = 12) -> list[date]:
    """The first day of each of the last `count` months, oldest first, ending
    with the month `today` is in."""
    months = [today.replace(day=1)]
    while len(months) < count:
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    return months[::-1]


def axis_ticks(max_value: float) -> list[int]:
    """Round y-axis ticks from 0 up to the first one at or above max_value.

    Steps are 1, 2 or 5 times a power of ten, chosen to give about four
    intervals. Just [0] when there is nothing to plot.
    """
    if max_value <= 0:
        return [0]
    rough = max_value / 4
    magnitude = 10 ** math.floor(math.log10(rough)) if rough >= 1 else 1
    step = next(m * magnitude for m in (1, 2, 5, 10) if m * magnitude >= rough)
    top = math.ceil(max_value / step) * step
    return list(range(0, top + step, step))


def compact_number(value: int) -> str:
    """An axis label: 500, 1K, 2.5K. Whole thousands from 1,000 up."""
    return f"{value / 1000:g}K" if value >= 1000 else str(value)


def get_monthly_costs(db: Session):
    """Charging and other costs for each of the last twelve calendar months.

    Feeds the column chart on the dashboard. A month with no records is still
    returned, as zeros, so the chart keeps one column per month.

    The chart has two views with a y-axis each: `axis` fits the monthly
    totals, `charging_axis` only the charging costs, so that one large expense
    doesn't flatten every other month. An axis's `max` is its top tick; it is
    0 when there is nothing to plot, which the template takes as "don't draw".
    """
    months = month_starts(get_today())
    rows = db.execute(text("""
        SELECT to_char(charge_date, 'YYYY-MM') AS month,
               'charging_cost' AS kind, SUM(amount) AS amount
        FROM charging_records
        WHERE charge_date >= :start_date
        GROUP BY 1
        UNION ALL
        SELECT to_char(date, 'YYYY-MM'), 'non_charging_cost', SUM(amount)
        FROM car_expenses
        WHERE date >= :start_date
        GROUP BY 1
    """), {"start_date": months[0]})

    costs = {
        month.strftime("%Y-%m"): {"charging_cost": 0.0, "non_charging_cost": 0.0}
        for month in months
    }
    for row in rows:
        # A record dated after this month has no column; leave it out.
        if row.month in costs:
            costs[row.month][row.kind] = float(row.amount)

    result = []
    for month in months:
        cost = costs[month.strftime("%Y-%m")]
        result.append({
            "month": month.strftime("%Y-%m"),
            "label": f"{month.month}月",
            "name": f"{month.year} 年 {month.month} 月",
            "year": month.year,
            **cost,
            "total": cost["charging_cost"] + cost["non_charging_cost"],
        })

    def axis(key: str) -> dict:
        ticks = axis_ticks(max(month[key] for month in result))
        return {
            "ticks": [{"value": tick, "label": compact_number(tick)} for tick in ticks],
            "max": ticks[-1],
        }

    return {
        "months": result,
        "axis": axis("total"),
        "charging_axis": axis("charging_cost"),
    }


def get_charging_by_provider(db: Session):
    """Return the average price per kWh of each provider (Supercharger, etc.).

    amount is what was really paid, after any credit or promotion, and kwh is
    always the full charge, so the average shows which provider ends up
    cheapest with its offers included. NULLIF protects against division by zero.
    """
    query = text("""
        SELECT
            provider,
            COALESCE(SUM(amount) / NULLIF(SUM(kwh), 0), 0) AS avg_price_per_kwh,
            COUNT(*) AS sessions
        FROM charging_records
        GROUP BY provider
        ORDER BY avg_price_per_kwh, provider
    """)
    rows = db.execute(query).mappings().all()

    # serialize_row already rounds floats/Decimals to 2 decimals for JSON
    return [serialize_row(row) for row in rows]


def get_recent_charging_records(db: Session):
    """Return the 10 most recent charging records (newest first)."""
    return fetch_recent(db, "charging_records", CHARGING_COLUMNS, order_col="charge_date")


def get_expenses_by_item(db: Session):
    """Return the all-time total of each kind of car expense, largest first."""
    rows = db.execute(text("""
        SELECT item, SUM(amount) AS amount
        FROM car_expenses
        GROUP BY item
        ORDER BY SUM(amount) DESC, item
    """)).mappings().all()
    return [serialize_row(row) for row in rows]


def get_insurance_by_year(db: Session):
    """Return the insurance paid in each calendar year, oldest first."""
    rows = db.execute(text("""
        SELECT EXTRACT(YEAR FROM date)::int AS year, SUM(amount) AS amount
        FROM car_expenses
        WHERE item = 'Insurance'
        GROUP BY 1
        ORDER BY 1
    """)).mappings().all()
    return [serialize_row(row) for row in rows]


def _insurance_study(years: list[dict], total: float, charging_cost: float) -> dict | None:
    """The insurance section's figures, by policy year; None until there are two."""
    years = [row for row in years if row["amount"]]
    if len(years) < 2 or not total:
        return None
    amounts = [row["amount"] for row in years]
    paid = sum(amounts)
    return {
        "years": [
            {
                "number": number,
                "amount": row["amount"],
                "starts": date(row["year"], *POLICY_START).isoformat(),
                "ends": (
                    date(row["year"] + 1, *POLICY_START) - timedelta(days=1)
                ).isoformat(),
                "width": round(row["amount"] / max(amounts) * 100, 1),
            }
            for number, row in enumerate(years, start=1)
        ],
        "total": paid,
        "share": round(paid / total * 100),
        "times_charging": round(paid / charging_cost, 1) if charging_cost else None,
        # The text only says "every year" when that is what happened.
        "falling": all(b < a for a, b in zip(amounts, amounts[1:], strict=False)),
        "change_pct": round((amounts[-1] / amounts[0] - 1) * 100),
    }


def build_study(
    stats: dict,
    monthly_costs: dict,
    providers: list[dict],
    expenses: list[dict],
    insurance: list[dict],
):
    """The figures quoted in the text of the study, from the queries' results.

    Computed on every render, so the sentences follow the records. A part is
    None (or empty) when there is not enough data for it, and the template
    leaves that part out.
    """
    total = stats["total_cost"]
    breakdown = [
        {"item": item, "amount": amount, "share": round(amount / total * 100, 1)}
        for item, amount in [
            (None, stats["charging_cost"]),  # None: charging, not an expense item
            *((row["item"], row["amount"]) for row in expenses),
        ]
        if amount
    ]
    breakdown.sort(key=lambda row: row["amount"], reverse=True)

    year_total = sum(month["total"] for month in monthly_costs["months"])
    top_months = sorted(monthly_costs["months"], key=lambda m: m["total"], reverse=True)[:2]
    peak = {
        "months": sorted(top_months, key=lambda m: m["month"]),
        "share": round(sum(m["total"] for m in top_months) / year_total * 100),
    } if year_total else None

    petrol = None
    if stats["odometer_km"] and stats["charging_cost"]:
        petrol_cost = stats["odometer_km"] / PETROL_KM_PER_LITRE * PETROL_PRICE
        petrol = {
            "km_per_litre": PETROL_KM_PER_LITRE,
            "price": PETROL_PRICE,
            "price_date": PETROL_PRICE_DATE,
            "cost_per_km": round(PETROL_PRICE / PETROL_KM_PER_LITRE, 2),
            # Positive when electricity was cheaper. To the nearest hundred:
            # the assumptions are no more exact than that.
            "saving": round(petrol_cost - stats["charging_cost"], -2),
        }

    priced = sorted(
        (p for p in providers if p["avg_price_per_kwh"] and p["sessions"] >= MIN_SESSIONS),
        key=lambda p: p["avg_price_per_kwh"],
    )
    price_gap = None
    if len(priced) > 1:
        low, high = priced[0], priced[-1]
        price_gap = {
            "low": low, "high": high,
            "pct": round((high["avg_price_per_kwh"] / low["avg_price_per_kwh"] - 1) * 100),
        }

    return {
        "charging_share": round(stats["charging_cost"] / total * 100) if total else None,
        "breakdown": breakdown,
        "peak": peak,
        "petrol": petrol,
        "price_gap": price_gap,
        "insurance": _insurance_study(insurance, total, stats["charging_cost"]),
    }


def get_dashboard(db: Session):
    """Return all dashboard data in thirteen queries.

    The page used to fetch this over HTTP, one request per widget before that.
    Now app/main.py calls it directly while rendering, so the whole dashboard
    costs one session and no round trip. Every caller passes its own session —
    there is no Depends here, because this is no longer a route.

    Keys are named after the queries that fill them; the template reads them
    straight out of its context.
    """
    stats = get_stats(db)
    monthly_costs = get_monthly_costs(db)
    providers = get_charging_by_provider(db)
    return {
        "study": build_study(
            stats, monthly_costs, providers,
            get_expenses_by_item(db), get_insurance_by_year(db),
        ),
        "stats": stats,
        "data_coverage": get_data_coverage(db),
        "period_summary": get_period_summary(db),
        "monthly_costs": monthly_costs,
        "charging_providers": providers,
        "recent_charging": get_recent_charging_records(db),
    }


@router.post("/charging-records")
def create_charging_record(payload: ChargingRecordCreate, db: Session = Depends(get_db)):
    """Insert a new charging record (protected by x-api-key).

    Used by iPhone Shortcuts or other trusted clients to log a charge session.
    """
    return create_record(db, "charging_records", payload, "Charging record created")


@router.post("/car-expenses")
def create_car_expense(payload: CarExpenseCreate, db: Session = Depends(get_db)):
    """Insert a new car expense record (protected by x-api-key).

    Used by Shortcuts etc. to log one-off car costs (tires, insurance, etc.).
    """
    return create_record(db, "car_expenses", payload, "Car expense created")


@router.post("/odometer")
def create_odometer_reading(payload: OdometerReadingCreate, db: Session = Depends(get_db)):
    """Log a total-odometer reading (protected by x-api-key).

    reading_km is the cumulative number shown on the Tesla screen; the
    dashboard's cost-per-km automatically follows the latest reading. An
    odometer only counts up, so a reading that is lower than an earlier one or
    higher than a later one is a typo and is refused — one bad reading would
    otherwise skew every per-km figure on the dashboard.
    """
    bounds = db.execute(text("""
        SELECT
            (SELECT MAX(reading_km) FROM odometer_readings
             WHERE reading_date <= :reading_date) AS floor_km,
            (SELECT MIN(reading_km) FROM odometer_readings
             WHERE reading_date > :reading_date) AS ceiling_km
    """), {"reading_date": payload.reading_date}).mappings().one()
    if bounds["floor_km"] is not None and payload.reading_km < bounds["floor_km"]:
        raise HTTPException(
            status_code=422,
            detail=f"reading_km is below an earlier reading ({bounds['floor_km']} km)",
        )
    if bounds["ceiling_km"] is not None and payload.reading_km > bounds["ceiling_km"]:
        raise HTTPException(
            status_code=422,
            detail=f"reading_km is above a later reading ({bounds['ceiling_km']} km)",
        )
    return create_record(db, "odometer_readings", payload, "Odometer reading created")


@router.delete("/charging-records/latest")
def delete_latest_charging_record(db: Session = Depends(get_db)):
    """Delete the most recently logged charging record (protected by x-api-key)."""
    return delete_latest_record(
        db, "charging_records", CHARGING_COLUMNS, "Charging record deleted"
    )


@router.delete("/car-expenses/latest")
def delete_latest_car_expense(db: Session = Depends(get_db)):
    """Delete the most recently logged car expense (protected by x-api-key)."""
    return delete_latest_record(db, "car_expenses", EXPENSE_COLUMNS, "Car expense deleted")


@router.delete("/odometer/latest")
def delete_latest_odometer_reading(db: Session = Depends(get_db)):
    """Delete the most recently logged odometer reading (protected by x-api-key)."""
    return delete_latest_record(
        db, "odometer_readings", ODOMETER_COLUMNS, "Odometer reading deleted"
    )
