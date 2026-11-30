# SOP instance completion rate and skip rate statistics (ClawHunt #3048 / S6-SOPR-002)

Two read-only statistical objects for the SOP retrospective, delivered as an
Alembic migration on PostgreSQL 16:

| object | kind | grain |
| --- | --- | --- |
| `v_sop_instance_fact` | plain view | one row per execution instance |
| `mv_sop_completion_weekly` | materialized view | `org_id` x `site_id` x `template_id` x `version_no` x ISO week |

plus the unique index that makes `REFRESH MATERIALIZED VIEW CONCURRENTLY` work and
the `refresh_sop_review_views()` function the daily 02:00 job calls.

## Requirements

* Python 3.11+
* PostgreSQL 16 (no extension is required; `gen_random_uuid()` is built in since
  PostgreSQL 13, so a plain `postgres:16` instance is enough - the pgvector image
  of the client's stack works just as well)
* `alembic>=1.13`, `sqlalchemy>=2.0`, `psycopg[binary]>=3.1`, `pytest>=8` (dev)

## Run

```bash
pip install -e ".[dev]"          # or: uv venv && uv pip install -e ".[dev]"

export DATABASE_URL=postgresql+psycopg://app:secret@127.0.0.1:5432/sop_review
alembic upgrade head

# optional: load a fictitious dataset to inspect the views
python scripts/seed_demo.py --dataset hand-calc --refresh
psql "$DATABASE_URL" -c "SELECT iso_week, instance_total, completion_rate, step_skip_rate
                           FROM mv_sop_completion_weekly ORDER BY site_id, iso_week"
```

`python scripts/seed_demo.py --dataset weekly` seeds the 200-instance fixture used
by the acceptance test; `--dataset fact-rules` seeds every boundary case of the
fact view. The data is fictitious, deterministic, and safe to load anywhere.

## Refresh procedure

`v_sop_instance_fact` is a plain view and needs no refresh: it always reads the
live `sop_instance` / `sop_step_run` tables.

`mv_sop_completion_weekly` is refreshed by the function below, using
`CONCURRENTLY` so dashboard readers keep their snapshot during the swap:

```sql
SELECT refresh_sop_review_views();   -- returns the refresh completion timestamp
```

Schedule it for the daily 02:00 job (`Asia/Shanghai`), for example:

```bash
# cron
0 2 * * * psql "$DATABASE_URL" -c "SELECT refresh_sop_review_views();"
```

```sql
-- pg_cron
SELECT cron.schedule('sop-review-refresh', '0 2 * * *',
                     $$SELECT refresh_sop_review_views()$$);
```

```python
# APScheduler in the application process
scheduler.add_job(statistics.refresh_views, "cron", hour=2, minute=0)
```

Operational notes:

* `CONCURRENTLY` requires a populated materialized view and the unique index
  `ux_mv_sop_completion_weekly_key`; both are created by the migration. A plain
  `REFRESH MATERIALIZED VIEW mv_sop_completion_weekly;` is the fallback if the
  function is executed by a role that cannot run the concurrent variant.
* Refreshing requires ownership of the materialized view (or a superuser). Run
  the job as the migration/deployment owner, or grant the scheduler role
  membership in that role; `GRANT SELECT` on the view and the MV is enough for the
  dashboard role.
* Only whole rows are added/dropped by a refresh. Changing the view *definition*
  needs a new migration (`DROP MATERIALIZED VIEW` + `CREATE MATERIALIZED VIEW`),
  because `CREATE OR REPLACE VIEW` cannot change the shape of a materialized view.
* Before the first successful refresh the materialized view is empty; the
  migration creates it `WITH DATA`, so a fresh deployment is already consistent
  with the data present at migration time.

## Definition of the statistics

Population of `v_sop_instance_fact` (one row per instance):

* soft-deleted instances (`deleted_at IS NOT NULL`) and cancelled instances are
  excluded;
* `step_total` / `step_completed` / `step_skipped` keep only the last valid attempt
  per `(instance_id, step_key)` (re-execution counts once) and ignore steps whose
  latest status is `cancelled`, because those are not steps "that should have been
  executed";
* `duration_minutes` = floored whole minutes from `started_at` to `finished_at`,
  `NULL` when either timestamp is missing;
* `is_overdue` is evaluated at query time: an instance with a `due_at` that was
  finished late, or is still open after its `due_at`, is overdue; `paused`
  instances are never overdue.

Columns: `instance_id`, `org_id`, `site_id`, `template_id`, `version_no`,
`owner_role`, `status`, `step_total`, `step_completed`, `step_skipped`,
`started_at`, `finished_at`, `duration_minutes`, `is_overdue`.
`instance_id` is carried as the first column so the weekly aggregation can join
back to `sop_instance` for the cohort timestamp; it is the only addition to the
column list requested by the ticket.

`mv_sop_completion_weekly` (per `org_id` x `site_id` x `template_id` x
`version_no` x ISO week):

| column | definition |
| --- | --- |
| `iso_year`, `iso_week`, `week_start` | ISO week of `sop_instance.created_at` (the dictionary rule for instances spanning period boundaries); `week_start` is the Monday |
| `instance_total` | non-deleted, non-cancelled instances created in that week ("should have been completed") |
| `instance_completed` | of those, `status = 'completed'` |
| `completion_rate` | `instance_completed / instance_total`, `numeric(9,4)`, rounded half-up, `NULL` when `instance_total = 0` |
| `step_skip_rate` | skipped steps / steps that should have been executed in the week, `numeric(9,4)`, `NULL` when that denominator is 0 |

A calendar spine (each observed template/version/venue dimension CROSS JOIN the
ISO weeks between the first and last observed week) keeps empty weeks in the
series, so a gap or an all-cancelled week shows up as `instance_total = 0` with
`NULL` ratios instead of disappearing from the dashboard. Those are exactly the
groups whose denominator is zero.

## Tests

```bash
python scripts/run_tests_with_pg.py           # throws a postgres:16-alpine container away afterwards
# or, against any empty PostgreSQL 16 database:
TEST_DATABASE_URL=postgresql+psycopg://postgres:secret@127.0.0.1:5432/postgres python -m pytest -v
```

Every test creates its own database on the server, runs `alembic upgrade head`,
seeds fictitious data and drops the database again, so the suite is safe against
a shared development server and never touches production data.

| file | covers |
| --- | --- |
| `tests/test_migrations.py` | upgrade head, `downgrade -1` drops both views (base tables survive), full `downgrade base` + upgrade again, column contract, `numeric(9,4)` |
| `tests/test_completion_rates.py` | the 200-instance cohort against an independent hand calculation, 96 grid rows, four-decimal formatting, two pinned groups with written arithmetic |
| `tests/test_zero_denominator.py` | zero denominators are `NULL` (gap week, all-cancelled week, zero-step group) on a hand-calculated dataset and on the cohort |
| `tests/test_refresh_concurrently.py` | unique index shape, `REFRESH ... CONCURRENTLY` success, the documented failure after dropping the index, `refresh_sop_review_views()` |
| `tests/test_fact_view.py` | soft delete / cancellation exclusion, overdue rules (including paused), last-attempt roll-up, cancelled steps, missing duration |

19 tests, all passing on PostgreSQL 16.15 (see `VERIFICATION.md`).

## Integration points

* **S3-SOP engine and workbench (S3-SOP-001 #1829, S3-SOP-002 #2508)** - this
  ticket's dependency. Its tables are the source of truth; migration
  `0001_stub_sop_engine` creates a *stub* subset (only the columns the statistics
  read) so the views can be delivered and tested before the engine lands.
  On a database where the real S3-SOP tables already exist, do **not** run the
  stub migration: `alembic stamp 0001_stub_sop_engine` and then
  `alembic upgrade head`. Mapping used by the views:

  | dictionary object (S6-SOPR-001) | table here | notes |
  | --- | --- | --- |
  | `sop_template` | `sop_template` | `code`, `name`, `status`, audit columns |
  | `sop_template_version` | `sop_template_version` | `template_id`, `version_no` |
  | `sop_instance` | `sop_instance` | `version_no` is stored inline (no `template_version_id` FK); `owner_role` is the assignee role dimension |
  | `sop_step_run` | `sop_step_run` | `step_key`, `step_no`, `attempt_no`, `status`, `assignee_id`, timestamps, `due_at`, `skip_reason_code`, `skip_reason_text` |

  If the engine's column names differ, adjust `sql/01_v_sop_instance_fact.sql`
  (the single place that reads the source tables) and generate a follow-up
  migration; no other file references the base columns.
* **S6-SOPR-001 metric dictionary (#3039)** - implements the instance completion
  rate and step skip rate formulas and their boundary rules (soft delete,
  cancellation, pause, cross-period attribution by `created_at`, re-execution keeps
  the last valid record, steps without `due_at` only measured for duration).
* **S6-SOPR-006 read-only query API (#3084) and the retrospective dashboard
  (S6-SOPR-009)** - read the objects through `app/statistics.py`
  (`fetch_weekly_completion`, `fetch_instance_fact`, `refresh_views`).
* **Daily 02:00 scheduler** - calls `refresh_sop_review_views()`; see the refresh
  procedure above.
* **Data scope / permissions** - the objects are read-only for the reporting side;
  the dashboard role needs `SELECT` only (`GRANT SELECT ON v_sop_instance_fact,
  mv_sop_completion_weekly TO app_ro;`). Row-level scoping by `org_id`/`site_id`
  is enforced by the query API, which filters on those columns.

## Design notes

* ISO weeks are Monday-based (`date_trunc('week')`), matching the calendar-week
  dimension of the dictionary.
* `org_id` and `site_id` are `NOT NULL` in the stub schema, so every row of the
  materialized view is covered by the unique index and `CONCURRENTLY` never hits a
  "row not covered by unique index" error.
* Ratios are `numeric(9,4)`; the cast is applied to the whole `CASE` expression so
  the four decimal places are a column property, not a formatting accident.
* All timestamps are `timestamptz`; the comparison for `is_overdue` uses the
  database clock, so the view is consistent across application hosts.
* No real personal or enterprise data appears anywhere: every fixture row is
  generated from a fixed namespace and invented names.
