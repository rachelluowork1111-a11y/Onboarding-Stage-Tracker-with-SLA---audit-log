"""Generate the shared, deterministic synthetic e-commerce portfolio dataset.

Data dictionary
---------------
customers
    customer_id: Synthetic stable ID; never derived from a real identity.
    first_order_date: Date of the customer's initial synthetic purchase.
    acquisition_channel: Synthetic channel label (Paid Social, Organic,
        Referral, or Email).
    customer_segment: Synthetic business segment.

orders
    order_id: Synthetic unique transaction ID.
    customer_id: Foreign key to customers.customer_id.
    order_date: Synthetic transaction date.
    revenue: Synthetic order revenue in arbitrary demo currency units.
    product_category: Synthetic category label.
    refund_flag: True means the order was fully refunded.

All rows are generated in memory from fixed seed 42. This module does
not read external data or persist personal information.
"""

from __future__ import annotations

from typing import Final

import numpy as np
import pandas as pd

DEFAULT_SEED: Final[int] = 42
CUSTOMER_COUNT: Final[int] = 1_200
FIRST_COHORT_MONTH: Final[str] = "2024-01"
LAST_COHORT_MONTH: Final[str] = "2025-06"
DATA_END_MONTH: Final[str] = "2025-12"

CHANNELS: Final[tuple[str, ...]] = (
    "Paid Social",
    "Organic",
    "Referral",
    "Email",
)
CATEGORIES: Final[tuple[str, ...]] = (
    "Home & Living",
    "Beauty",
    "Electronics",
    "Apparel",
)

# Category promotions cluster some repeat purchases in and just after these
# calendar windows; they are illustrative, not estimates of real demand.
PROMOTION_MONTHS: Final[dict[str, frozenset[int]]] = {
    "Home & Living": frozenset({5, 6, 11}),
    "Beauty": frozenset({3, 6, 12}),
    "Electronics": frozenset({11, 12}),
    "Apparel": frozenset({4, 9}),
}


def _date_in_month(rng: np.random.Generator, month: pd.Period) -> pd.Timestamp:
    day = int(rng.integers(1, month.days_in_month + 1))
    return pd.Timestamp(year=month.year, month=month.month, day=day)


def generate_synthetic_data(
    customer_count: int = CUSTOMER_COUNT,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return ``(customers, orders)`` with stable schemas and synthetic rows."""
    if customer_count < 1:
        raise ValueError("customer_count must be at least 1")

    rng = np.random.default_rng(DEFAULT_SEED)
    cohort_months = pd.period_range(FIRST_COHORT_MONTH, LAST_COHORT_MONTH, freq="M")
    cohort_assignment = rng.choice(cohort_months, size=customer_count)
    channels = rng.choice(CHANNELS, size=customer_count, p=[0.30, 0.34, 0.20, 0.16])
    segments = rng.choice(
        ["Consumer", "Small Business", "Enterprise"],
        size=customer_count,
        p=[0.62, 0.30, 0.08],
    )
    categories = rng.choice(CATEGORIES, size=customer_count, p=[0.30, 0.28, 0.22, 0.20])

    customers = pd.DataFrame(
        {
            "customer_id": [f"CUST-{number:05d}" for number in range(1, customer_count + 1)],
            "first_order_date": [
                _date_in_month(rng, pd.Period(month, freq="M"))
                for month in cohort_assignment
            ],
            "acquisition_channel": channels,
            "customer_segment": segments,
        }
    ).sort_values("customer_id", ignore_index=True)

    order_rows: list[dict[str, object]] = []
    category_prices = {
        "Home & Living": 72.0,
        "Beauty": 38.0,
        "Electronics": 118.0,
        "Apparel": 54.0,
    }

    for customer in customers.itertuples(index=False):
        first_date = pd.Timestamp(customer.first_order_date)
        home_category = str(categories[int(customer.customer_id[-5:]) - 1])
        order_rows.append(
            {
                "customer_id": customer.customer_id,
                "order_date": first_date,
                "revenue": round(float(rng.lognormal(np.log(category_prices[home_category]), 0.38)), 2),
                "product_category": home_category,
                "refund_flag": False,
            }
        )

        first_month = first_date.to_period("M")
        for month in pd.period_range(first_month + 1, DATA_END_MONTH, freq="M"):
            lag = month.ordinal - first_month.ordinal
            channel = str(customer.acquisition_channel)
            if channel == "Paid Social":
                repeat_probability = 0.19 * np.exp(-0.43 * lag)
            elif channel == "Organic":
                repeat_probability = 0.26 * np.exp(-0.085 * lag)
            elif channel == "Referral":
                repeat_probability = 0.24 * np.exp(-0.075 * lag)
            else:
                repeat_probability = 0.18 * np.exp(-0.12 * lag)

            category = home_category
            month_number = month.month
            if month_number in PROMOTION_MONTHS[category]:
                repeat_probability *= 1.65
            elif (month_number - 1) % 12 + 1 in PROMOTION_MONTHS[category]:
                repeat_probability *= 1.25
            if rng.random() >= min(repeat_probability, 0.85):
                continue

            if rng.random() < 0.22:
                category = str(rng.choice(CATEGORIES))
            order_rows.append(
                {
                    "customer_id": customer.customer_id,
                    "order_date": _date_in_month(rng, month),
                    "revenue": round(
                        float(rng.lognormal(np.log(category_prices[category]), 0.42)), 2
                    ),
                    "product_category": category,
                    "refund_flag": bool(rng.random() < 0.035),
                }
            )

    orders = pd.DataFrame(order_rows)

    # Inject a documented, deterministic demo event into the final complete
    # reporting week so both KPI rules can be demonstrated reliably.
    anomaly_week = pd.date_range("2025-12-22", periods=7, freq="D")
    existing_december = set(
        orders.loc[orders["order_date"].dt.to_period("M") == "2025-12", "customer_id"]
    )
    eligible_customers = [
        customer_id
        for customer_id in customers["customer_id"]
        if customer_id not in existing_december
    ]
    demo_customer_ids = rng.choice(
        eligible_customers,
        size=min(40, len(eligible_customers)),
        replace=False,
    )
    demo_categories = rng.choice(CATEGORIES, size=len(demo_customer_ids))
    demo_dates = rng.choice(anomaly_week.to_numpy(), size=len(demo_customer_ids))
    demo_refunds = np.zeros(len(demo_customer_ids), dtype=bool)
    demo_refunds[: max(1, int(len(demo_customer_ids) * 0.50))] = True
    rng.shuffle(demo_refunds)
    demo_orders = pd.DataFrame(
        {
            "customer_id": demo_customer_ids,
            "order_date": pd.to_datetime(demo_dates),
            "revenue": np.round(rng.uniform(5.0, 10.0, size=len(demo_customer_ids)), 2),
            "product_category": demo_categories,
            "refund_flag": demo_refunds,
        }
    )
    orders = pd.concat([orders, demo_orders], ignore_index=True)
    target_week_start = pd.Timestamp("2025-12-22")
    order_weeks = orders["order_date"].dt.to_period("W-SUN").dt.start_time
    net_revenue = orders["revenue"].where(~orders["refund_flag"], 0.0)
    weekly_revenue = net_revenue.groupby(order_weeks).sum()
    prior_weeks = pd.date_range(target_week_start - pd.Timedelta(weeks=4), periods=4, freq="W-MON")
    prior_average = float(weekly_revenue.reindex(prior_weeks, fill_value=0).mean())
    target_orders = order_weeks == target_week_start
    target_revenue = float(net_revenue.loc[target_orders].sum())
    if target_revenue > 0 and prior_average > 0:
        # Scale the final demo week to create a measurable revenue drop while
        # keeping the event grounded in the same order-level source table.
        scale = (prior_average * 0.60) / target_revenue
        orders.loc[target_orders & ~orders["refund_flag"], "revenue"] *= scale

    orders.insert(
        0,
        "order_id",
        [f"ORD-{number:07d}" for number in range(1, len(orders) + 1)],
    )
    orders = orders[
        ["order_id", "customer_id", "order_date", "revenue", "product_category", "refund_flag"]
    ].sort_values(["order_date", "order_id"], ignore_index=True)

    return customers, orders


if __name__ == "__main__":
    customer_data, order_data = generate_synthetic_data()
    print(f"Synthetic customers: {len(customer_data):,}")
    print(f"Synthetic orders: {len(order_data):,}")
    print(f"Seed: {DEFAULT_SEED}")
