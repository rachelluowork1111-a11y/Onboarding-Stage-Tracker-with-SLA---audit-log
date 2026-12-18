from __future__ import annotations

import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from seed_data import generate_synthetic_data  # noqa: E402

HKT = ZoneInfo("Asia/Hong_Kong")
DATABASE_PATH = Path(__file__).with_name("tracker.sqlite3")
STAGES = ("Signed up", "Demo booked", "Payment", "Activated")
STAGE_SLA_DAYS = {"Signed up": 2, "Demo booked": 5, "Payment": 3, "Activated": 365}
STUCK_STAGES = {"Demo booked", "Payment"}
OWNERS = ("Ops Owner 1", "Ops Owner 2", "Ops Owner 3", "Ops Owner 4")
BLOCKER_OPTIONS = (
    "",
    "Awaiting customer response",
    "Payment details incomplete",
    "Demo scheduling pending",
    "Internal handoff pending",
)
STATUS_COLORS = {
    "NORMAL": "background-color: #e6f4ea; color: #155724",
    "AT_RISK": "background-color: #fff3cd; color: #664d03",
    "OVERDUE": "background-color: #f8d7da; color: #842029",
}

st.set_page_config(page_title="Onboarding Tracker | Synthetic Portfolio", layout="wide")


def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def _audit(
    connection: sqlite3.Connection,
    customer_id: str,
    action: str,
    old_stage: str | None,
    new_stage: str,
    old_stage_start_date: str | None,
    new_stage_start_date: str,
    old_sla_days: int | None,
    new_sla_days: int,
    owner: str,
    note: str,
) -> None:
    connection.execute(
        """
        INSERT INTO stage_history (
            customer_id, changed_at_hkt, action, old_stage, new_stage,
            old_stage_start_date, new_stage_start_date, old_sla_days,
            new_sla_days, owner, note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            customer_id,
            datetime.now(HKT).isoformat(timespec="seconds"),
            action,
            old_stage,
            new_stage,
            old_stage_start_date,
            new_stage_start_date,
            old_sla_days,
            new_sla_days,
            owner,
            note,
        ),
    )


def initialize_database() -> None:
    customers, _ = generate_synthetic_data()
    today = datetime.now(HKT).date()
    with _connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS tracker_customers (
                customer_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                sign_up_date TEXT NOT NULL,
                current_stage TEXT NOT NULL,
                stage_start_date TEXT NOT NULL,
                sla_days INTEGER NOT NULL CHECK (sla_days > 0),
                owner TEXT NOT NULL,
                blocker_reason TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stage_history (
                audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id TEXT NOT NULL,
                changed_at_hkt TEXT NOT NULL,
                action TEXT NOT NULL,
                old_stage TEXT,
                new_stage TEXT NOT NULL,
                old_stage_start_date TEXT,
                new_stage_start_date TEXT NOT NULL,
                old_sla_days INTEGER,
                new_sla_days INTEGER NOT NULL,
                owner TEXT NOT NULL,
                note TEXT NOT NULL
            );
            """
        )
        current_count = connection.execute(
            "SELECT COUNT(*) FROM tracker_customers"
        ).fetchone()[0]
        if current_count:
            return

        sample = customers.head(40)
        for index, customer in enumerate(sample.itertuples(index=False)):
            if index < 4:
                stage = ("Demo booked", "Payment")[index % 2]
                sla_days, elapsed_days = 5, 9
            elif index < 10:
                stage = ("Demo booked", "Payment")[index % 2]
                sla_days, elapsed_days = 5, 4
            else:
                stage = STAGES[index % len(STAGES)]
                sla_days = STAGE_SLA_DAYS[stage]
                elapsed_days = 1
            stage_start = today - timedelta(days=elapsed_days)
            sign_up = stage_start - timedelta(days=3 + index % 8)
            customer_id = str(customer.customer_id)
            owner = f"Ops Owner {index % 4 + 1}"
            name = f"Demo Account {customer_id[-5:]}"
            connection.execute(
                """
                INSERT INTO tracker_customers VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    customer_id,
                    name,
                    sign_up.isoformat(),
                    stage,
                    stage_start.isoformat(),
                    sla_days,
                    owner,
                    "Awaiting customer response" if stage in STUCK_STAGES else "",
                ),
            )
            _audit(
                connection,
                customer_id,
                "SEEDED",
                None,
                stage,
                None,
                stage_start.isoformat(),
                None,
                sla_days,
                owner,
                "Synthetic initial tracker record",
            )


def classify_status(stage_start_date: str, sla_days: int, today: date) -> str:
    elapsed_days = (today - date.fromisoformat(stage_start_date)).days
    if elapsed_days > sla_days:
        return "OVERDUE"
    days_remaining = sla_days - elapsed_days
    if elapsed_days >= 0.8 * sla_days or days_remaining <= 1:
        return "AT_RISK"
    return "NORMAL"


def get_tracker_rows() -> pd.DataFrame:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT customer_id, customer_name, sign_up_date, current_stage,
                   stage_start_date, sla_days, owner, blocker_reason
            FROM tracker_customers
            ORDER BY sign_up_date DESC, customer_id
            """
        ).fetchall()
    tracker = pd.DataFrame([dict(row) for row in rows])
    if tracker.empty:
        tracker["status"] = pd.Series(dtype=str)
        tracker["days_in_stage"] = pd.Series(dtype=int)
        return tracker
    today = datetime.now(HKT).date()
    tracker["days_in_stage"] = tracker["stage_start_date"].map(
        lambda value: (today - date.fromisoformat(value)).days
    )
    tracker["status"] = tracker.apply(
        lambda row: classify_status(row["stage_start_date"], row["sla_days"], today),
        axis=1,
    )
    return tracker


def add_customer(
    customer_id: str,
    customer_name: str,
    sign_up_date: date,
    stage: str,
    owner: str,
    blocker_reason: str,
) -> None:
    today = datetime.now(HKT).date()
    if sign_up_date > today:
        raise ValueError("Sign-up date cannot be in the future (HKT).")
    stage_start = today.isoformat()
    sla_days = STAGE_SLA_DAYS[stage]
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO tracker_customers VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_id,
                customer_name.strip(),
                sign_up_date.isoformat(),
                stage,
                stage_start,
                sla_days,
                owner.strip(),
                blocker_reason.strip(),
            ),
        )
        _audit(
            connection,
            customer_id,
            "CREATED",
            None,
            stage,
            None,
            stage_start,
            None,
            sla_days,
            owner.strip(),
            "Added from the shared synthetic customer list",
        )


def update_stage(customer_id: str, new_stage: str, owner: str, blocker_reason: str) -> bool:
    with _connect() as connection:
        old = connection.execute(
            "SELECT * FROM tracker_customers WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        if old is None:
            raise ValueError("The selected tracker customer no longer exists.")
        if old["current_stage"] == new_stage:
            return False
        new_start = datetime.now(HKT).date().isoformat()
        new_sla = STAGE_SLA_DAYS[new_stage]
        connection.execute(
            """
            UPDATE tracker_customers
            SET current_stage = ?, stage_start_date = ?, sla_days = ?,
                owner = ?, blocker_reason = ?
            WHERE customer_id = ?
            """,
            (new_stage, new_start, new_sla, owner.strip(), blocker_reason.strip(), customer_id),
        )
        _audit(
            connection,
            customer_id,
            "STAGE_CHANGED",
            old["current_stage"],
            new_stage,
            old["stage_start_date"],
            new_start,
            int(old["sla_days"]),
            new_sla,
            owner.strip(),
            blocker_reason.strip() or "Stage updated",
        )
        return True


def get_audit_rows() -> pd.DataFrame:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT audit_id, changed_at_hkt, customer_id, action, old_stage, new_stage,
                   old_stage_start_date, new_stage_start_date, old_sla_days, new_sla_days,
                   owner, note
            FROM stage_history
            ORDER BY audit_id DESC
            LIMIT 200
            """
        ).fetchall()
    return pd.DataFrame([dict(row) for row in rows])


initialize_database()
st.title("Onboarding Stage Tracker")
st.caption("Synthetic operations demo · all dates and audit timestamps use Hong Kong Time (HKT, UTC+8).")
st.info(
    "**Stage flow:** Signed up → Demo booked → Payment → Activated. "
    "SLA status uses calendar days elapsed in HKT. A stage transition starts a new SLA clock "
    "and appends the previous stage and SLA to the audit history."
)

tracker = get_tracker_rows()
filter_choice = st.selectbox(
    "Filter customers",
    ["All customers", "Stuck (Demo booked / Payment)", "At risk", "Overdue"],
)
filtered = tracker.copy()
if filter_choice == "Stuck (Demo booked / Payment)":
    filtered = filtered.loc[filtered["current_stage"].isin(STUCK_STAGES)]
elif filter_choice == "At risk":
    filtered = filtered.loc[filtered["status"] == "AT_RISK"]
elif filter_choice == "Overdue":
    filtered = filtered.loc[filtered["status"] == "OVERDUE"]

display_columns = [
    "customer_id",
    "customer_name",
    "sign_up_date",
    "current_stage",
    "stage_start_date",
    "sla_days",
    "days_in_stage",
    "owner",
    "blocker_reason",
    "status",
]
st.dataframe(
    filtered[display_columns]
    .style.apply(
        lambda row: [STATUS_COLORS.get(row["status"], "")] * len(row),
        axis=1,
    ),
    width="stretch",
    hide_index=True,
)

source_customers, _ = generate_synthetic_data()
with st.expander("Add a customer from the shared synthetic source list", expanded=False):
    already_tracked = set(tracker["customer_id"])
    available = source_customers.loc[~source_customers["customer_id"].isin(already_tracked)]
    if available.empty:
        st.info("All shared synthetic customer IDs are already in the tracker.")
    else:
        with st.form("add_customer_form"):
            selected_id = st.selectbox("Synthetic customer ID", available["customer_id"].tolist())
            signup_date = st.date_input("Sign-up date (HKT)", value=datetime.now(HKT).date())
            initial_stage = st.selectbox("Current stage", STAGES)
            new_owner = st.selectbox("Owner", OWNERS)
            blocker = st.selectbox("Blocker reason", BLOCKER_OPTIONS)
            add_submitted = st.form_submit_button("Add customer")
        if add_submitted:
            try:
                add_customer(
                    selected_id,
                    f"Demo Account {selected_id[-5:]}",
                    signup_date,
                    initial_stage,
                    new_owner,
                    blocker,
                )
            except (ValueError, sqlite3.IntegrityError) as error:
                st.error(f"Could not add customer: {error}")
            else:
                st.success("Synthetic customer added; the creation event was recorded.")
                st.rerun()

with st.expander("Update a stage", expanded=False):
    if tracker.empty:
        st.info("There are no tracker customers to update.")
    else:
        with st.form("update_stage_form"):
            update_id = st.selectbox(
                "Customer",
                tracker["customer_id"].tolist(),
                format_func=lambda customer_id: (
                    f"{customer_id} — "
                    f"{tracker.loc[tracker['customer_id'] == customer_id, 'customer_name'].iloc[0]}"
                ),
            )
            selected_row = tracker.loc[tracker["customer_id"] == update_id].iloc[0]
            updated_stage = st.selectbox(
                "New stage",
                STAGES,
                index=STAGES.index(selected_row["current_stage"]),
            )
            updated_owner = st.selectbox(
                "Owner",
                OWNERS,
                index=OWNERS.index(selected_row["owner"])
                if selected_row["owner"] in OWNERS
                else 0,
            )
            updated_blocker = st.selectbox(
                "Blocker reason (select blank to clear)",
                BLOCKER_OPTIONS,
                index=BLOCKER_OPTIONS.index(selected_row["blocker_reason"])
                if selected_row["blocker_reason"] in BLOCKER_OPTIONS
                else 0,
            )
            update_submitted = st.form_submit_button("Save stage change")
        if update_submitted:
            try:
                changed = update_stage(
                    update_id,
                    updated_stage,
                    updated_owner,
                    updated_blocker,
                )
            except ValueError as error:
                st.error(f"Could not update stage: {error}")
            else:
                if changed:
                    st.success("Stage updated; its start date and SLA clock were reset.")
                    st.rerun()
                else:
                    st.warning("Choose a different stage to create a stage-change audit event.")

st.subheader("Stage-change audit log")
st.caption(
    "Audit events are append-only in the app: stage history is inserted, never overwritten "
    "by an update. The table shows the latest 200 events."
)
audit = get_audit_rows()
st.dataframe(audit, width="stretch", hide_index=True)
