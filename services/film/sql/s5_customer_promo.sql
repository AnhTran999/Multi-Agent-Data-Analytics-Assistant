-- Logical Output Contract: s5_customer_promo.sql (Film V2)
WITH ok_today AS (
    SELECT *
    FROM film.orders
    WHERE DATE(created_date) = DATE %(report_date)s
      AND status = 'payment'
      AND issue_status = 'issued'
),
prev_users AS (
    SELECT DISTINCT bank_identity_hash
    FROM film.orders
    WHERE DATE(created_date) < DATE %(report_date)s
      AND DATE(created_date) >= DATE %(report_date)s - INTERVAL '24 months'
      AND status = 'payment'
      AND issue_status = 'issued'
),
user_split AS (
    SELECT
        COUNT(DISTINCT f.bank_identity_hash) AS total_users,
        COUNT(DISTINCT f.bank_identity_hash) FILTER (WHERE p.bank_identity_hash IS NULL) AS new_users,
        COUNT(DISTINCT f.bank_identity_hash) FILTER (WHERE p.bank_identity_hash IS NOT NULL) AS ret_users
    FROM ok_today f
    LEFT JOIN prev_users p ON p.bank_identity_hash = f.bank_identity_hash
),
promo_agg AS (
    SELECT
        COUNT(*) AS total_orders,
        COALESCE(SUM(platform_total_amount), 0) AS gross_gmv,
        COUNT(*) FILTER (WHERE promotion_status = 'commit' AND promotion_amount > 0) AS valid_voucher_orders,
        COALESCE(SUM(CASE WHEN promotion_status = 'commit' AND promotion_amount > 0 THEN promotion_amount ELSE 0 END), 0) AS total_subsidy
    FROM ok_today
),
top_v AS (
    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'voucher', promotion_code,
                'orders', cnt,
                'subsidy_vnd', amt,
                'platform_vnd', platform_amt,
                'vendor_vnd', vendor_amt
            ) ORDER BY cnt DESC
        ),
        '[]'::jsonb
    ) AS top_json
    FROM (
        SELECT
            promotion_code,
            COUNT(*) AS cnt,
            SUM(promotion_amount) AS amt,
            SUM(promotion_platform_amount) AS platform_amt,
            SUM(promotion_vendor_amount) AS vendor_amt
        FROM ok_today
        WHERE promotion_status = 'commit' AND promotion_amount > 0
        GROUP BY promotion_code
        LIMIT 5
    ) x
)
SELECT
    DATE %(report_date)s AS report_date,
    'film'::TEXT AS service_id,
    ROUND(100.0 * user_split.new_users / NULLIF(user_split.total_users, 0), 1) AS new_user_pct,
    ROUND(100.0 * user_split.ret_users / NULLIF(user_split.total_users, 0), 1) AS returning_user_pct,
    ROUND(100.0 * promo_agg.valid_voucher_orders / NULLIF(promo_agg.total_orders, 0), 1) AS voucher_order_pct,
    ROUND(100.0 * promo_agg.total_subsidy / NULLIF(promo_agg.gross_gmv, 0), 2) AS subsidy_gmv_pct,
    top_v.top_json AS top_vouchers_json
FROM user_split, promo_agg, top_v;
