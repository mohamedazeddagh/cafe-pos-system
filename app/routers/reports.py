from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_cashier
from ..models import Destination, MenuItem, Order, OrderStatus, Payment, StockItem

# Rapports section is cashier-only (cashier code session).
router = APIRouter(
    prefix="/reports", tags=["reports"], dependencies=[Depends(require_cashier)]
)

DESTINATION_LABELS = {
    Destination.bar: "Barman",
    Destination.cuisine: "Cuisinier",
    # Historical order items only: former direct/caisse items count
    # under the barman, where those products now live.
    Destination.caisse: "Barman",
}


def _aware(value: datetime) -> datetime:
    """SQLite can hand back naive datetimes; stored values are UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _period_data(db: Session, start: datetime, end: datetime):
    orders = (
        db.query(Order)
        .filter(Order.status == OrderStatus.paid,
                Order.paid_at >= start, Order.paid_at < end)
        .all()
    )
    payments = (
        db.query(Payment)
        .filter(Payment.created_at >= start, Payment.created_at < end)
        .all()
    )
    return orders, payments


def _summary(orders, payments) -> dict:
    return {
        "orders_paid": len(orders),
        "revenue": round(sum(o.total for o in orders), 2),
        "discounts": round(sum(p.discount for p in payments), 2),
        "by_method": {
            method: round(sum(p.amount - p.change_given for p in payments
                              if p.method == method), 2)
            for method in {p.method for p in payments}
        },
    }


@router.get("/daily")
def daily_report(day: date | None = None,
                 days: int = Query(1, ge=1, le=90),
                 db: Session = Depends(get_db)):
    """Paid-sales report for one day, or the `days`-day period ending on `day`.

    Also returns the equivalent previous period (for honest comparisons),
    an hourly (single day) or daily (multi-day) revenue series, and revenue
    by category. Category = the menu item's real `category` when set,
    otherwise the preparation destination (Barman / Cuisinier).
    """
    end_day = day or datetime.now(timezone.utc).date()
    start_day = end_day - timedelta(days=days - 1)
    start = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
    end = datetime.combine(end_day, time.min, tzinfo=timezone.utc) + timedelta(days=1)
    orders, payments = _period_data(db, start, end)
    prev_orders, prev_payments = _period_data(
        db, start - timedelta(days=days), start)

    per_waiter: dict[str, dict] = defaultdict(lambda: {"orders": 0, "revenue": 0.0})
    products: Counter = Counter()
    product_revenue: dict[str, float] = defaultdict(float)
    categories: dict[str, dict] = defaultdict(
        lambda: {"revenue": 0.0, "quantity": 0})
    menu_categories = {
        item.id: (item.category or "").strip()
        for item in db.query(MenuItem).all()
    }
    for order in orders:
        entry = per_waiter[order.waiter.name]
        entry["orders"] += 1
        entry["revenue"] = round(entry["revenue"] + order.total, 2)
        for item in order.items:
            products[item.name] += item.quantity
            product_revenue[item.name] += item.price * item.quantity
            category = menu_categories.get(item.menu_item_id) or \
                DESTINATION_LABELS[item.destination]
            categories[category]["revenue"] += item.price * item.quantity
            categories[category]["quantity"] += item.quantity

    if days == 1:
        buckets = [{"label": f"{hour:02d}h", "revenue": 0.0, "orders": 0}
                   for hour in range(24)]
        for order in orders:
            bucket = buckets[_aware(order.paid_at).hour]
            bucket["revenue"] = round(bucket["revenue"] + order.total, 2)
            bucket["orders"] += 1
        granularity = "hour"
    else:
        buckets = []
        by_day = {}
        for offset in range(days):
            bucket_day = start_day + timedelta(days=offset)
            bucket = {"label": bucket_day.strftime("%d/%m"),
                      "date": bucket_day.isoformat(),
                      "revenue": 0.0, "orders": 0}
            buckets.append(bucket)
            by_day[bucket_day] = bucket
        for order in orders:
            bucket = by_day[_aware(order.paid_at).date()]
            bucket["revenue"] = round(bucket["revenue"] + order.total, 2)
            bucket["orders"] += 1
        granularity = "day"

    return {
        "date": end_day.isoformat(),
        "period": {"days": days, "start": start_day.isoformat(),
                   "end": end_day.isoformat()},
        **_summary(orders, payments),
        "previous": _summary(prev_orders, prev_payments),
        "series": buckets,
        "series_granularity": granularity,
        "categories": [
            {"name": name, "revenue": round(data["revenue"], 2),
             "quantity": data["quantity"]}
            for name, data in sorted(
                categories.items(), key=lambda kv: kv[1]["revenue"],
                reverse=True)
        ],
        "per_waiter": dict(per_waiter),
        "top_products": [
            {"name": name, "quantity": qty,
             "revenue": round(product_revenue[name], 2)}
            for name, qty in products.most_common(10)
        ],
        "low_stock": [
            {"name": i.name, "quantity": i.quantity, "unit": i.unit}
            for i in db.query(StockItem).all() if i.level == "low"
        ],
    }
