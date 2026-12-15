-- Logical Output Contract: s5_customer_promo.sql
-- Required columns: report_date, service_id, new_user_pct, returning_user_pct, voucher_order_pct, subsidy_gmv_pct, top_vouchers_json
WITH fulfilled_today AS (
    SELECT *
    FROM taxi.trips
    WHERE DATE(created_at + INTERVAL '7 hours') = DATE %(report_date)s
      AND COALESCE(service_type, 0) <> 1
      AND (
          (company_code = 'GREENEV' AND status IN (5, 6, 7))
          OR (company_code <> 'GREENEV' AND paid = TRUE AND status NOT IN (8, 9))
      )
),
prev_users AS (
    SELECT DISTINCT customer_mobile_no_hash
    FROM taxi.trips
    WHERE DATE(created_at + INTERVAL '7 hours') < DATE %(report_date)s
      AND DATE(created_at + INTERVAL '7 hours') >= DATE %(report_date)s - INTERVAL '24 months'
      AND COALESCE(service_type, 0) <> 1
      AND (
          (company_code = 'GREENEV' AND status IN (5, 6, 7))
          OR (company_code <> 'GREENEV' AND paid = TRUE AND status NOT IN (8, 9))
      )
),
user_split AS (
    SELECT
        COUNT(DISTINCT f.customer_mobile_no_hash) AS total_users,
        COUNT(DISTINCT f.customer_mobile_no_hash) FILTER (WHERE p.customer_mobile_no_hash IS NULL) AS new_users,
        COUNT(DISTINCT f.customer_mobile_no_hash) FILTER (WHERE p.customer_mobile_no_hash IS NOT NULL) AS ret_users
    FROM fulfilled_today f
    LEFT JOIN prev_users p ON p.customer_mobile_no_hash = f.customer_mobile_no_hash
),
promo_agg AS (
    SELECT
        COUNT(*) AS total_orders,
        COALESCE(SUM(total_price), 0) AS gross_gmv,
        COUNT(*) FILTER (WHERE discount_status <> 3 AND discount_amount > 0 AND COALESCE(voucher, '') <> '') AS valid_voucher_orders,
        COALESCE(SUM(CASE WHEN discount_status <> 3 AND discount_amount > 0 AND COALESCE(voucher, '') <> '' THEN discount_amount ELSE 0 END), 0) AS total_subsidy
    FROM fulfilled_today
),
top_v AS (
    SELECT COALESCE(
        jsonb_agg(jsonb_build_object('voucher', voucher, 'orders', cnt, 'subsidy_vnd', amt) ORDER BY cnt DESC),
        '[]'::jsonb
    ) AS top_json
    FROM (
        SELECT voucher, COUNT(*) AS cnt, SUM(discount_amount) AS amt
        FROM fulfilled_today
        WHERE discount_status <> 3 AND discount_amount > 0 AND COALESCE(voucher, '') <> ''
        GROUP BY voucher
        LIMIT 5
    ) x
)
SELECT
    DATE %(report_date)s AS report_date,
    'taxi'::TEXT AS service_id,
    ROUND(100.0 * user_split.new_users / NULLIF(user_split.total_users, 0), 1) AS new_user_pct,
    ROUND(100.0 * user_split.ret_users / NULLIF(user_split.total_users, 0), 1) AS returning_user_pct,
    ROUND(100.0 * promo_agg.valid_voucher_orders / NULLIF(promo_agg.total_orders, 0), 1) AS voucher_order_pct,
    ROUND(100.0 * promo_agg.total_subsidy / NULLIF(promo_agg.gross_gmv, 0), 2) AS subsidy_gmv_pct,
    top_v.top_json AS top_vouchers_json
FROM user_split, promo_agg, top_v;
