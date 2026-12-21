-- Percentages preserve the declared denominator (not a percentage of all events).
CREATE VIEW gate_frequencies AS
SELECT n.run_id,n.sample_id,n.gate_id,g.parent_id,n.event_count,
       p.event_count AS parent_events,
       100.0*n.event_count/NULLIF(p.event_count,0) AS pct_parent
FROM gate_count n
JOIN gate g ON n.gate_id=g.gate_id
LEFT JOIN gate_count p ON p.run_id=n.run_id AND p.sample_id=n.sample_id AND p.gate_id=g.parent_id;

-- Flags are explicit and retained, not silently dropped.
CREATE VIEW sample_qc AS
SELECT r.run_id,s.sample_id,a.mouse_id,a.cohort_id,c.week,
       ac.raw_events,live.pct_parent AS viability_pct,cd45.event_count AS cd45_events,
       CASE WHEN ac.raw_events<r.min_events THEN 1 ELSE 0 END AS low_event_count,
       CASE WHEN live.pct_parent IS NULL OR live.pct_parent<r.min_live_pct THEN 1 ELSE 0 END AS low_viability,
       CASE WHEN cd45.event_count<r.min_cd45 THEN 1 ELSE 0 END AS low_cd45,
       CASE WHEN ac.raw_events>=r.min_events AND live.pct_parent>=r.min_live_pct
              AND cd45.event_count>=r.min_cd45 THEN 'PASS' ELSE 'EXCLUDE' END AS qc_status
FROM analysis_run r CROSS JOIN sample s
JOIN acquisition ac ON ac.sample_id=s.sample_id
JOIN animal a ON a.mouse_id=s.mouse_id JOIN cohort c ON c.cohort_id=a.cohort_id
JOIN gate_frequencies live ON live.run_id=r.run_id AND live.sample_id=s.sample_id AND live.gate_id='live'
JOIN gate_count cd45 ON cd45.run_id=r.run_id AND cd45.sample_id=s.sample_id AND cd45.gate_id='cd45';

CREATE VIEW mouse_endpoints AS
SELECT q.run_id,q.sample_id,q.mouse_id,q.cohort_id,q.week,a.sex,q.qc_status,
       e.endpoint_id,e.label,n.event_count AS numerator_events,d.event_count AS denominator_events,
       100.0*n.event_count/NULLIF(d.event_count,0) AS frequency_pct
FROM sample_qc q JOIN animal a ON a.mouse_id=q.mouse_id CROSS JOIN endpoint e
JOIN gate_count n ON n.run_id=q.run_id AND n.sample_id=q.sample_id AND n.gate_id=e.gate_id
JOIN gate_count d ON d.run_id=q.run_id AND d.sample_id=q.sample_id AND d.gate_id=e.denominator_id;

-- Report per-mouse values; never pool events across animals.
CREATE VIEW cohort_summary AS
SELECT run_id,cohort_id,week,endpoint_id,label,
       COUNT(*) AS n_total,
       SUM(CASE WHEN qc_status='PASS' AND frequency_pct IS NOT NULL THEN 1 ELSE 0 END) AS n_valid,
       AVG(CASE WHEN qc_status='PASS' THEN frequency_pct END) AS mean_pct,
       AVG(CASE WHEN qc_status='PASS' THEN frequency_pct*frequency_pct END) AS mean_square,
       MIN(CASE WHEN qc_status='PASS' THEN frequency_pct END) AS min_pct,
       MAX(CASE WHEN qc_status='PASS' THEN frequency_pct END) AS max_pct
FROM mouse_endpoints
GROUP BY run_id,cohort_id,week,endpoint_id,label;

-- Compare late and early stages within matching genotype and diet, via a window function.
CREATE VIEW progression AS
WITH ordered AS (
 SELECT s.*,c.genotype,c.diet,
        FIRST_VALUE(mean_pct) OVER (
         PARTITION BY run_id,endpoint_id,c.genotype,c.diet ORDER BY s.week,s.cohort_id
        ) AS baseline_pct
 FROM cohort_summary s JOIN cohort c USING(cohort_id)
)
SELECT run_id,cohort_id,week,endpoint_id,label,mean_pct,baseline_pct,
       mean_pct-baseline_pct AS change_pp
FROM ordered;
