-- Logical Output Contract: s4_channel_partner.sql
-- Required columns: report_date, service_id, dim_type, dim_name, orders, gmv, wow_pct, cr_pct
WITH base AS (
    SELECT
        DATE(t.created_at + INTERVAL '7 hours') AS rdate,
        COALESCE(b.bank_group, 'OTHER_BANK') AS bank_group,
        t.company_code,
        CASE
            WHEN (t.company_code = 'GREENEV' AND t.status IN (5, 6, 7))
              OR (t.company_code <> 'GREENEV' AND t.paid = TRUE AND t.status NOT IN (8, 9))
            THEN 1 ELSE 0
        END AS is_ok,
        t.total_price
    FROM taxi.trips t
    LEFT JOIN taxi.dim_bank b ON b.bank_id = t.bank_id
    WHERE DATE(t.created_at + INTERVAL '7 hours') IN (DATE %(report_date)s, DATE %(report_date)s - INTERVAL '7 days')
      AND COALESCE(t.service_type, 0) <> 1
),
bank_agg AS (
    SELECT
        'BANK'::TEXT AS dim_type,
        bank_group AS dim_name,
        SUM(CASE WHEN rdate = DATE %(report_date)s THEN is_ok ELSE 0 END) AS cur_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s - INTERVAL '7 days' THEN is_ok ELSE 0 END) AS prev_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s AND is_ok = 1 THEN total_price ELSE 0 END) AS cur_gmv,
        COUNT(*) FILTER (WHERE rdate = DATE %(report_date)s) AS cur_total
    FROM base
    GROUP BY bank_group
),
partner_agg AS (
    SELECT
        'PARTNER'::TEXT AS dim_type,
        company_code AS dim_name,
        SUM(CASE WHEN rdate = DATE %(report_date)s THEN is_ok ELSE 0 END) AS cur_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s - INTERVAL '7 days' THEN is_ok ELSE 0 END) AS prev_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s AND is_ok = 1 THEN total_price ELSE 0 END) AS cur_gmv,
        COUNT(*) FILTER (WHERE rdate = DATE %(report_date)s) AS cur_total
    FROM base
    GROUP BY company_code
)
SELECT
    DATE %(report_date)s AS report_date,
    'taxi'::TEXT AS service_id,
    dim_type,
    dim_name,
    cur_orders::BIGINT AS orders,
    cur_gmv::NUMERIC(20,0) AS gmv,
    ROUND(100.0 * (cur_orders - prev_orders) / NULLIF(prev_orders, 0), 1) AS wow_pct,
    ROUND(100.0 * cur_orders / NULLIF(cur_total, 0), 1) AS cr_pct
FROM (SELECT * FROM bank_agg UNION ALL SELECT * FROM partner_agg) u
ORDER BY dim_type, orders DESC;
