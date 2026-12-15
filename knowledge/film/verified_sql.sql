-- ============================================================================
-- VERIFIED SQL TEMPLATES — FILM SERVICE (Approved by DA/PO)
-- Postgres dialect on schema `film` (created_date is already Vietnam time UTC+7)
-- ============================================================================

-- [1] Tổng quan đơn thành công, Gross/Net GMV, AOV và Active Users theo ngày (V2)
SELECT
    DATE(o.created_date) AS report_date,
    COUNT(*) AS fulfilled_orders,
    SUM(o.platform_total_amount) AS gross_gmv,
    SUM(o.billing_amount) AS net_gmv,
    ROUND(AVG(o.platform_total_amount), 0) AS aov,
    COUNT(DISTINCT o.bank_identity_hash) AS active_users
FROM film.orders o
WHERE DATE(o.created_date) = DATE '2026-11-29'
  AND o.status = 'payment'
  AND o.issue_status = 'issued'
GROUP BY 1
LIMIT 50;

-- [2] Soi lỗi đã trừ tiền nhưng rạp lỗi xuất vé (payment + failed/timeout) theo cụm rạp & khung giờ
SELECT
    ofm.vendor_name,
    EXTRACT(HOUR FROM o.created_date)::INT AS hour_vn,
    o.issue_status,
    COUNT(*) AS failed_issue_orders,
    SUM(o.billing_amount) AS affected_amount
FROM film.orders o
JOIN film.order_film ofm ON ofm.id = o.id
WHERE DATE(o.created_date) = DATE '2026-11-29'
  AND o.status = 'payment'
  AND o.issue_status IN ('failed', 'timeout')
GROUP BY 1, 2, 3
ORDER BY failed_issue_orders DESC
LIMIT 50;

-- [3] Thống kê Voucher hợp lệ (CHỈ promotion_status = 'commit' AND promotion_amount > 0) kèm nguồn đồng tài trợ
SELECT
    o.promotion_code,
    COUNT(*) AS valid_voucher_orders,
    SUM(o.promotion_amount) AS total_discount,
    SUM(o.promotion_platform_amount) AS platform_subsidy,
    SUM(o.promotion_vendor_amount) AS vendor_subsidy,
    SUM(o.promotion_bank_amount) AS bank_subsidy
FROM film.orders o
WHERE DATE(o.created_date) = DATE '2026-11-29'
  AND o.status = 'payment'
  AND o.issue_status = 'issued'
  AND o.promotion_status = 'commit'
  AND o.promotion_amount > 0
GROUP BY 1
ORDER BY valid_voucher_orders DESC
LIMIT 50;

-- [4] Ước lượng số khách hàng thực tế theo quy tắc loại ghế (couple/bed/sweetbox=2, triple=3, khác=1)
SELECT
    DATE(o.created_date) AS report_date,
    COUNT(os.id) AS total_seats,
    SUM(
        CASE
            WHEN LOWER(os.platform_seat_type) IN ('couple', 'bed', 'sweetbox', 'couple pack') THEN 2
            WHEN LOWER(os.platform_seat_type) = 'triple' THEN 3
            ELSE 1
        END
    ) AS estimated_customers
FROM film.orders o
JOIN film.order_seat os ON os.order_id = o.id
WHERE DATE(o.created_date) = DATE '2026-11-29'
  AND o.status = 'payment'
  AND o.issue_status = 'issued'
GROUP BY 1
LIMIT 50;

-- [5] Tỷ lệ bán kèm Combo bỏng nước (Concession Attach Rate) theo cụm rạp
SELECT
    ofm.vendor_name,
    COUNT(*) AS fulfilled_orders,
    COUNT(*) FILTER (WHERE o.number_of_concessions > 0) AS orders_with_concession,
    ROUND(100.0 * COUNT(*) FILTER (WHERE o.number_of_concessions > 0) / NULLIF(COUNT(*), 0), 1) AS concession_attach_rate_pct,
    ROUND(AVG(o.platform_total_amount) FILTER (WHERE o.number_of_concessions > 0), 0) AS aov_with_concession,
    ROUND(AVG(o.platform_total_amount) FILTER (WHERE o.number_of_concessions = 0), 0) AS aov_ticket_only
FROM film.orders o
JOIN film.order_film ofm ON ofm.id = o.id
WHERE DATE(o.created_date) = DATE '2026-11-29'
  AND o.status = 'payment'
  AND o.issue_status = 'issued'
GROUP BY 1
ORDER BY concession_attach_rate_pct DESC
LIMIT 50;
