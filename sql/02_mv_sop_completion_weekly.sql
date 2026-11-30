-- S6-SOPR-002 / mv_sop_completion_weekly
--
-- Coefficient of the retrospective dashboard, aggregated by
-- org_id x site_id x template_id x version_no x ISO week.
--
-- Period attribution: the ISO week of sop_instance.created_at, which is the
-- dictionary rule for instances spanning period boundaries. The fact view does
-- not expose created_at, so the cohort timestamp is joined back here.
--
-- Denominator rules:
--   * instance_total is the size of the "should have been completed" cohort of
--     the week: non-deleted, non-cancelled instances created in that week;
--   * completion_rate = instance_completed / instance_total, rounded to 4
--     decimal places, NULL when instance_total = 0 (never 0);
--   * step_skip_rate = skipped steps / steps that should have been executed in
--     the week, rounded to 4 decimal places, NULL when that denominator is 0.
--
-- A calendar-spine CROSS JOIN dimension grid keeps empty weeks in the series so
-- a gap or an all-cancelled week is visible as a row with instance_total = 0 and
-- NULL ratios instead of silently disappearing from the dashboard. Those are
-- exactly the groups whose denominator is 0.
--
-- The materialized view is created WITH DATA (REFRESH ... CONCURRENTLY requires
-- a populated view) and gets the unique index in
-- 03_mv_sop_completion_weekly_unique_index.sql.

CREATE MATERIALIZED VIEW mv_sop_completion_weekly AS
WITH eligible AS (
    SELECT f.org_id,
           f.site_id,
           f.template_id,
           f.version_no,
           date_trunc('week', i.created_at)::date AS week_start,
           f.status,
           f.step_total,
           f.step_skipped
      FROM v_sop_instance_fact f
      JOIN sop_instance i ON i.id = f.instance_id
),
bounds AS (
    SELECT min(week_start) AS week_start_min,
           max(week_start) AS week_start_max
      FROM eligible
),
weeks AS (
    SELECT gs::date AS week_start
      FROM bounds,
           LATERAL generate_series(bounds.week_start_min, bounds.week_start_max, interval '7 days') AS gs
),
dims AS (
    SELECT DISTINCT org_id, site_id, template_id, version_no
      FROM eligible
),
grid AS (
    SELECT d.org_id,
           d.site_id,
           d.template_id,
           d.version_no,
           w.week_start
      FROM dims d
     CROSS JOIN weeks w
),
weekly AS (
    SELECT org_id,
           site_id,
           template_id,
           version_no,
           week_start,
           count(*)                                     AS instance_total,
           count(*) FILTER (WHERE status = 'completed') AS instance_completed,
           COALESCE(sum(step_total), 0)                 AS step_total,
           COALESCE(sum(step_skipped), 0)               AS step_skipped
      FROM eligible
     GROUP BY org_id, site_id, template_id, version_no, week_start
)
SELECT g.org_id,
       g.site_id,
       g.template_id,
       g.version_no,
       extract(isoyear FROM g.week_start)::smallint AS iso_year,
       extract(week FROM g.week_start)::smallint    AS iso_week,
       g.week_start,
       COALESCE(w.instance_total, 0)::integer      AS instance_total,
       COALESCE(w.instance_completed, 0)::integer  AS instance_completed,
       -- The outer cast keeps the numeric(9,4) typmod on the materialized column;
       -- a bare CASE expression would be resolved to plain numeric and the four
       -- decimal places would only survive by accident.
       (CASE
           WHEN COALESCE(w.instance_total, 0) = 0 THEN NULL
           ELSE round(w.instance_completed::numeric / w.instance_total, 4)
       END)::numeric(9, 4)                          AS completion_rate,
       (CASE
           WHEN COALESCE(w.step_total, 0) = 0 THEN NULL
           ELSE round(w.step_skipped::numeric / w.step_total, 4)
       END)::numeric(9, 4)                          AS step_skip_rate
  FROM grid g
  LEFT JOIN weekly w
         ON w.org_id = g.org_id
        AND w.site_id = g.site_id
        AND w.template_id = g.template_id
        AND w.version_no = g.version_no
        AND w.week_start = g.week_start;
