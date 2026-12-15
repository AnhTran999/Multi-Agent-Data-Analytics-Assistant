-- ============================================================================
-- VERIFIED SQL TEMPLATES — TAXI SERVICE (Approved by DA/PO)
-- Postgres dialect on schema `taxi` (ALL timestamps are UTC -> MUST +7 hours!)
-- ============================================================================

-- [1] Tổng quan cuốc Taxi thành công, Gross/Net GMV, Active Users theo ngày Việt Nam
SELECT
    DATE(t.created_at + INTERVAL '7 hours') AS report_date,
    COUNT(*) AS fulfilled_trips,
    SUM(t.total_price) AS gross_gmv,
    SUM(t.real_amount) AS net_gmv,
    ROUND(AVG(t.total_price), 0) AS aov,
    COUNT(DISTINCT t.customer_mobile_no_hash) AS active_users
FROM taxi.trips t
WHERE DATE(t.created_at + INTERVAL '7 hours') = DATE '2026-11-29'
  AND COALESCE(t.service_type, 0) <> 1
  AND (
      (t.company_code = 'GREENEV' AND t.status IN (5, 6, 7))
      OR (t.company_code <> 'GREENEV' AND t.paid = TRUE AND t.status NOT IN (8, 9))
  )
GROUP BY 1
LIMIT 50;

-- [2] So sánh tỷ lệ tài xế hủy giữa Tiền mặt (0) vs Online (1,2) của hãng CITYCAB tại quận Cầu Giấy tối 29/11 (18h-22h VN)
SELECT
    CASE WHEN t.payment_method = 0 THEN 'CASH' ELSE 'ONLINE' END AS payment_group,
    COUNT(*) AS total_trips,
    COUNT(*) FILTER (WHERE t.status = 8 AND t.cancel_by_driver = TRUE) AS driver_canceled_trips,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE t.status = 8 AND t.cancel_by_driver = TRUE) / NULLIF(COUNT(*), 0),
        1
    ) AS driver_cancel_rate_pct
FROM taxi.trips t
JOIN taxi.booking_places bp ON bp.trip_id = t.id
WHERE DATE(t.created_at + INTERVAL '7 hours') = DATE '2026-11-29'
  AND EXTRACT(HOUR FROM t.created_at + INTERVAL '7 hours') BETWEEN 18 AND 21
  AND COALESCE(t.service_type, 0) <> 1
  AND t.company_code = 'CITYCAB'
  AND bp.district = 'Cầu Giấy'
GROUP BY 1
ORDER BY driver_cancel_rate_pct DESC
LIMIT 50;

-- [3] Thống kê Voucher CityTaxi hợp lệ (discount_status <> 3 AND discount_amount > 0 AND voucher <> '')
SELECT
    t.voucher,
    COUNT(*) AS valid_voucher_trips,
    SUM(t.discount_amount) AS total_discount_vnd
FROM taxi.trips t
WHERE DATE(t.created_at + INTERVAL '7 hours') = DATE '2026-11-29'
  AND COALESCE(t.service_type, 0) <> 1
  AND (
      (t.company_code = 'GREENEV' AND t.status IN (5, 6, 7))
      OR (t.company_code <> 'GREENEV' AND t.paid = TRUE AND t.status NOT IN (8, 9))
  )
  AND t.discount_status <> 3
  AND t.discount_amount > 0
  AND COALESCE(t.voucher, '') <> ''
GROUP BY 1
ORDER BY valid_voucher_trips DESC
LIMIT 50;

-- [4] Quét tín hiệu gian lận Bot (stages 0->6 dưới 15 giây, quãng đường > 3km, mã TAXI50K)
SELECT
    t.company_code,
    t.voucher,
    COUNT(*) AS suspect_bot_trips,
    SUM(t.discount_amount) AS suspect_subsidy_vnd
FROM taxi.trips t
WHERE DATE(t.created_at + INTERVAL '7 hours') = DATE '2026-11-29'
  AND COALESCE(t.service_type, 0) <> 1
  AND t.distance > 3
  AND t.stages IS NOT NULL
  AND ((t.stages->1->>'duration_sec')::INT < 15)
GROUP BY 1, 2
LIMIT 50;
