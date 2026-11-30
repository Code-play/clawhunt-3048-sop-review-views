-- S6-SOPR-002 / v_sop_instance_fact
--
-- One row per SOP execution instance in the retrospective population.
--
-- Population rules (S6-SOPR-001 metric dictionary + the scope of this ticket):
--   * soft-deleted instances (sop_instance.deleted_at IS NOT NULL) are excluded;
--   * cancelled instances (status = 'cancelled') are excluded.
--
-- Column rules:
--   * step_total / step_completed / step_skipped are rolled up from sop_step_run
--     keeping only the latest attempt per (instance_id, step_key) - a re-executed
--     step counts once, with its last valid status (dictionary boundary rule 5);
--   * steps whose latest status is 'cancelled' do not count towards step_total,
--     because they are not steps "that should have been executed";
--   * duration_minutes = whole minutes between started_at and finished_at
--     (floored), NULL when either timestamp is missing;
--   * is_overdue is evaluated at query time: an instance with a due_at that was
--     finished late, or is still open after its due_at, is overdue. Paused
--     instances are never overdue (dictionary boundary rule 2).
--
-- instance_id is carried first so the weekly aggregation can join back to
-- sop_instance for the cohort timestamp (created_at), which is the period
-- attribution rule of the dictionary for instances spanning periods.

CREATE OR REPLACE VIEW v_sop_instance_fact AS
WITH latest_step_run AS (
    SELECT DISTINCT ON (instance_id, step_key)
           instance_id,
           step_key,
           status
      FROM sop_step_run
     WHERE deleted_at IS NULL
     ORDER BY instance_id, step_key, attempt_no DESC, updated_at DESC, id DESC
),
step_rollup AS (
    SELECT instance_id,
           count(*) FILTER (WHERE status <> 'cancelled') AS step_total,
           count(*) FILTER (WHERE status = 'completed')  AS step_completed,
           count(*) FILTER (WHERE status = 'skipped')    AS step_skipped
      FROM latest_step_run
     GROUP BY instance_id
)
SELECT i.id                          AS instance_id,
       i.org_id,
       i.site_id,
       i.template_id,
       i.version_no,
       i.owner_role,
       i.status,
       COALESCE(s.step_total, 0)     AS step_total,
       COALESCE(s.step_completed, 0) AS step_completed,
       COALESCE(s.step_skipped, 0)   AS step_skipped,
       i.started_at,
       i.finished_at,
       CASE
           WHEN i.started_at IS NOT NULL AND i.finished_at IS NOT NULL
           THEN floor(extract(epoch FROM (i.finished_at - i.started_at)) / 60)::integer
       END                           AS duration_minutes,
       (i.due_at IS NOT NULL
        AND i.status <> 'paused'
        AND COALESCE(i.finished_at, now()) > i.due_at) AS is_overdue
  FROM sop_instance i
  LEFT JOIN step_rollup s ON s.instance_id = i.id
 WHERE i.deleted_at IS NULL
   AND i.status <> 'cancelled';
