# Project 2 — Onboarding Stage Tracker

A Streamlit tracker seeded from the shared synthetic customer IDs in `../seed_data.py`. Customer names are generated demo labels, owners and blockers are selected from synthetic examples, and no free-text identity field is collected.

## Run locally or on Replit

From the repository root:

```bash
python -m pip install -r requirements.txt
streamlit run project2_onboarding_tracker/app.py --server.address 0.0.0.0 --server.port 8501
```

For Replit, use the same command as the run command and make port `8501` available. The app creates `tracker.sqlite3` beside itself on first launch. Replit deployments that discard their filesystem on restart will also discard tracker updates; configure persistent storage if retaining demo history across restarts is required. The database is local to this demo and contains synthetic records only.

The repository root `.replit` file configures this tracker as the default Replit run target on port `8501`.

## Fields and workflow

The tracker displays `customer_id`, synthetic `customer_name`, `sign_up_date`, `current_stage`, `stage_start_date`, `SLA_days`, `owner`, `blocker_reason`, and computed `status`. New tracker records are selected from untracked IDs in the shared synthetic customer list. The stage flow is **Signed up → Demo booked → Payment → Activated**.

Each stage change resets `stage_start_date` to the current HKT date and assigns the illustrative stage SLA: Signed up 2 days, Demo booked 5 days, Payment 3 days, Activated 365 days. The final Activated stage uses a long observation window so a completed handoff is not treated as an active blocker.

## SLA and audit rules

All dates use **Hong Kong Time (HKT, UTC+8)** and SLA durations are calendar days (not business days).

- `OVERDUE`: `today - stage_start_date > SLA_days`.
- `AT_RISK`: not overdue, and elapsed time has reached 80% of the SLA **or** one day or less remains.
- `NORMAL`: all other cases.
- **Stuck** is an operational filter for Demo booked or Payment; it is separate from the SLA status.

The audit log is append-only through the app: adding a customer or changing a stage inserts a history event with the old and new stage, stage-start date, SLA days, HKT timestamp, owner, and note. An update does not overwrite prior audit events. The screen shows the most recent 200 events; the SQLite table retains older events.

## Limitations

Calendar-day SLAs are deliberately simple and must be aligned with real cross-team ownership and business calendars before use. The tracker does not integrate with payment systems, automate customer contact, or enforce production access controls. Synthetic data cannot reproduce real payment latency, cross-device attribution, or regulatory compliance requirements.
