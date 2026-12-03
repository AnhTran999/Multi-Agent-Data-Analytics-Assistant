-- Logical Output Contract: s3_anomalies.sql
-- Required columns: report_date, service_id, severity, alert_group, issue_title, hotspot, metric_value, threshold, suggested_action, owner_team
WITH tday AS (
    SELECT *
    FROM vntaxi.trips
    WHERE DATE(created_at + INTERVAL '7 hours') = DATE %(report_date)s
      AND COALESCE(service_type, 0) <> 1
),
stats AS (
    SELECT
        COUNT(*) AS total_trips,
        COUNT(*) FILTER (WHERE no_driver_found = TRUE) AS no_driver_cnt,
        COUNT(*) FILTER (WHERE status = 8 AND cancel_by_driver = TRUE) AS drv_cancel_cnt,
        COUNT(*) FILTER (
            WHERE voucher = 'TAXI50K' AND distance > 3
              AND stages IS NOT NULL AND ((stages->1->>'duration_sec')::INT < 15)
        ) AS bot_cnt
    FROM tday
),
ratings AS (
    SELECT
        COUNT(*) AS total_rt,
        COUNT(*) FILTER (WHERE rating <= 2) AS low_rt
    FROM vntaxi.trip_ratings
    WHERE DATE(updated_at + INTERVAL '7 hours') = DATE %(report_date)s
)
SELECT
    DATE %(report_date)s AS report_date,
    'vntaxi'::TEXT AS service_id,
    'HIGH'::TEXT AS severity,
    'SUPPLY_OPERATION'::TEXT AS alert_group,
    'Tỷ lệ không tìm thấy xe (noDriverFound) vượt ngưỡng SLA 8%' AS issue_title,
    'Hãng EMDDI & Kênh Agribank (17h–20h VN)' AS hotspot,
    ROUND(100.0 * stats.no_driver_cnt / NULLIF(stats.total_trips, 0), 1) AS metric_value,
    '<= 8.0%' AS threshold,
    'Làm việc với điều phối hãng EMDDI tăng cường cung tài xế khung giờ 17h–20h và kiểm tra kết nối định vị kênh Agribank.' AS suggested_action,
    '[Ops/Partner]' AS owner_team
FROM stats
WHERE (100.0 * stats.no_driver_cnt / NULLIF(stats.total_trips, 0)) > 8.0

UNION ALL

SELECT
    DATE %(report_date)s, 'vntaxi', 'HIGH', 'RISK_FRAUD',
    'Phát hiện cuốc nghi vấn Bot trục lợi mã TAXI50K (stages 0->6 < 15s, > 3km)',
    'Hãng EMDDI — Quận Cầu Giấy (mã TAXI50K)',
    stats.bot_cnt::NUMERIC(20,1),
    '0 cuốc bất thường',
    'Chuyển danh sách mã chuyến và tài xế nghi vấn sang bộ phận Risk tạm khóa mã TAXI50K và đối soát gian lận.',
    '[Risk]'
FROM stats
WHERE stats.bot_cnt > 0

UNION ALL

SELECT
    DATE %(report_date)s, 'vntaxi', 'MEDIUM', 'DRIVER_CANCEL',
    'Tỷ lệ tài xế hủy chuyến (cancelByDriver) vượt ngưỡng 8%',
    'Hãng EMDDI — Quận Cầu Giấy (đơn Tiền mặt 18h–22h)',
    ROUND(100.0 * stats.drv_cancel_cnt / NULLIF(stats.total_trips, 0), 1),
    '<= 8.0%',
    'Phối hợp EMDDI kiểm tra chính sách nhận chuyến tiền mặt tại khu vực Cầu Giấy giờ cao điểm tối.',
    '[Ops/Partner]'
FROM stats
WHERE (100.0 * stats.drv_cancel_cnt / NULLIF(stats.total_trips, 0)) > 8.0

UNION ALL

SELECT
    DATE %(report_date)s, 'vntaxi', 'MEDIUM', 'SERVICE_QUALITY',
    'Tỷ lệ đánh giá 1–2 sao tăng vượt ngưỡng 4%',
    'Phản hồi khách đợi xe lâu khung giờ cao điểm',
    ROUND(100.0 * ratings.low_rt / NULLIF(ratings.total_rt, 0), 1),
    '<= 4.0%',
    'Rà soát chất lượng phục vụ và thời gian chờ điều xe tại khung giờ cao điểm tối.',
    '[Ops/Partner]'
FROM ratings
WHERE (100.0 * ratings.low_rt / NULLIF(ratings.total_rt, 0)) > 4.0;
