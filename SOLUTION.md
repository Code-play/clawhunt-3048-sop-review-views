# S6-SOPR-002 · SOP instance completion rate and skip rate statistics

Delivery for ClawHunt #3048: two read-only statistical objects on PostgreSQL 16,
created by a downgradable Alembic migration, with a pytest suite that builds its
own temporary PostgreSQL 16 instance, seeds 3 templates / 2 venues / 200
fictitious instances and compares every weekly ratio with a hand calculation.

## 1. What is delivered

| object | kind | grain |
| --- | --- | --- |
| `v_sop_instance_fact` | view | one row per execution instance |
| `mv_sop_completion_weekly` | materialized view | org x site x template x version x ISO week |
| `ux_mv_sop_completion_weekly_key` | unique index | the six aggregate keys; enables `REFRESH ... CONCURRENTLY` |
| `refresh_sop_review_views()` | function | entry point of the daily 02:00 job, refreshes concurrently |

Repository layout:

```
alembic.ini                        Alembic entry point (URL comes from DATABASE_URL)
migrations/env.py                  Alembic environment
migrations/versions/0001_stub_sop_engine.py    stub of the S3-SOP source tables
migrations/versions/0002_sop_review_views.py   the two views, the index, the function
sql/01_v_sop_instance_fact.sql                 fact view definition
sql/02_mv_sop_completion_weekly.sql            weekly materialized view definition
sql/03_..._unique_index.sql                    unique index for CONCURRENTLY
sql/04_refresh_sop_review_views.sql            refresh function
app/models/                        SQLAlchemy 2 models of the stub schema
app/statistics.py                  read-only access layer (dashboard / query API)
scripts/run_tests_with_pg.py       throwaway postgres:16 container + pytest
scripts/seed_demo.py               fictitious datasets for manual inspection
tests/                             19 pytest cases over acceptance criteria + boundary cases
README.md                          how to run, refresh procedure, integration points
VERIFICATION.md                    criterion -> command -> expected -> measured
```

DDL lives in `sql/*.sql` (one statement per file) and the migration executes those
files, so the delivered SQL is grep-able and reviewable without reading Python.

## 2. How to run

```bash
pip install -e ".[dev]"
export DATABASE_URL=postgresql+psycopg://app:secret@127.0.0.1:5432/sop_review
alembic upgrade head
python scripts/seed_demo.py --dataset hand-calc --refresh
psql "$DATABASE_URL" -c "SELECT * FROM mv_sop_completion_weekly ORDER BY site_id, iso_week"
```

Tests, with no external service required beyond a Docker daemon:

```bash
python scripts/run_tests_with_pg.py
```

or against any empty PostgreSQL 16 database:
`TEST_DATABASE_URL=... python -m pytest -v`. Each test creates and drops its own
database, runs the real migration, and never writes outside that database.

## 3. Semantics implemented

Population (fact view): soft-deleted and cancelled instances are excluded; step
counts keep only the last valid attempt per `(instance_id, step_key)` and ignore
steps whose latest status is `cancelled`; `duration_minutes` is floored whole
minutes, `NULL` when a timestamp is missing; `is_overdue` is true when a due
instance finished late or is still open past its `due_at`, and paused instances
are never overdue.

Weekly coefficient: `completion_rate = instance_completed / instance_total` and
`step_skip_rate = skipped steps / steps that should have been executed`, both
`numeric(9,4)` and rounded half-up. The week is the ISO week (Monday-based) of
`sop_instance.created_at`, which is the metric dictionary's rule for instances
spanning period boundaries. A calendar spine (observed template/version/venue
dimensions CROSS JOIN the ISO weeks of the observed range) keeps empty weeks in
the series: an empty week and an all-cancelled week both appear as
`instance_total = 0` with `NULL` ratios instead of disappearing. That is the
denominator-zero rule, and it is a real row a dashboard can render, not an
untested branch.

## 4. Why these choices

* **NULL instead of 0** is expressed as `CASE WHEN <denominator> = 0 THEN NULL`,
  never `COALESCE(..., 0)`. A test asserts the compiled view definition still
  contains `THEN NULL`, so a later edit cannot silently turn "no data" into
  "0 % completion".
* **Four decimal places are a column type**, not formatting: the cast
  `(CASE ... END)::numeric(9,4)` is applied to the whole expression; a bare CASE
  would resolve to unconstrained `numeric`. A test reads `format_type()` and
  asserts `numeric(9,4)`.
* **Unique index covers every row.** The six key columns are `NOT NULL`; a
  composite unique index without predicate or expression therefore covers all
  rows, which is what `REFRESH MATERIALIZED VIEW CONCURRENTLY` requires. The suite
  proves the causality: the concurrent refresh succeeds, then fails with the
  documented "unique index" error once the index is dropped, then succeeds again
  after it is recreated.
* **Stub base tables instead of a dependency on S3-SOP.** The ticket allows stubs
  and requires documented integration points. Migration `0001` creates only the
  columns the statistics read; on a database where the real S3-SOP tables exist,
  `alembic stamp 0001_stub_sop_engine` skips the stub and only `0002` is applied.
  `sql/01` is the single place that names source columns, so a schema mapping
  change is one file plus one follow-up migration.
* **Cohort timestamp joined back in the MV** rather than widening the fact view:
  the fact view keeps the exact column list requested by the ticket plus
  `instance_id` (needed to join back for `created_at`).

## 5. Verification summary

`VERIFICATION.md` records, per acceptance criterion, the command, the expected
result and the measured output on PostgreSQL 16.15:

1. `alembic upgrade head` and `alembic downgrade -1` both succeed, and after the
   downgrade both views and the refresh function are gone while the base tables
   remain; `downgrade base` + `upgrade head` also round-trips.
2. 19 pytest tests pass; the 200-instance cohort produces 96 weekly rows whose
   totals and per-group ratios equal the independent hand calculation, including
   two pinned groups whose arithmetic is written out by hand.
3. Groups with denominator 0 report `NULL` (gap week, all-cancelled week, and a
   week whose only instance has no steps), each with a dedicated test.
4. `REFRESH MATERIALIZED VIEW CONCURRENTLY` runs in ~11 ms on the sample data
   without a missing-unique-index error, and `refresh_sop_review_views()` returns
   the refresh timestamp.

## 6. Limits and assumptions

* The base tables are the stub of S3-SOP; they are not the production engine
  schema. The mapping and the migration path for an integrated database are
  documented in README "Integration points".
* Refreshing the materialized view requires the function to be executed by the
  view owner (or a member role); the README states this and shows the `GRANT`
  needed by the read-only dashboard role.
* `is_overdue` is evaluated at query time, so it moves with the database clock;
  the weekly ratios are stable once refreshed.
* Row-level scoping by `org_id` / `site_id` is the query API's job (S6-SOPR-006);
  these objects expose both columns for that filter but do not implement RLS.
* No real personal or enterprise data is used: all fixtures are generated from a
  fixed namespace with invented names, and the client's name never appears.
