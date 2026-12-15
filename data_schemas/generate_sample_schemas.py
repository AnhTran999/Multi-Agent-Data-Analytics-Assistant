"""Generate synthetic sample Excel schema workbooks for the Offline Onboarding Pipeline.

These synthetic workbooks intentionally embed realistic documentation defects
(copy-paste table descriptions, mislabeled columns, missing payment_method enum)
so the Gemini + OpenMetadata onboarding agent can be tested end-to-end without
using any proprietary production schema files.
"""

from __future__ import annotations

from pathlib import Path

import openpyxl

OUT_DIR = Path(__file__).resolve().parent


def generate_film_v2_workbook(path: Path) -> None:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    sheets: list[tuple[str, str, list[tuple[str, str, str, str, str]]]] = [
        (
            "ORDER",
            "Confirmed cinema ticketing orders (V2)",
            [
                ("ID", "BIGINT", "", "", "Primary order ID"),
                ("STATUS", "VARCHAR", "", "", "Order status: initial, payment, cancel, expired"),
                ("ISSUE_STATUS", "VARCHAR", "", "", "Ticket issuance status: initial, issued, failed, timeout"),
                ("BANK_IDENTITY", "VARCHAR", "", "", "Customer account phone/identifier (PII)"),
                ("PLATFORM_FINAL_AMOUNT", "NUMERIC", "", "", "Final payment amount after discounts"),
                ("PROMOTION_STATUS", "VARCHAR", "", "", "Voucher status: hold, commit, release, timeout"),
            ],
        ),
        (
            "PRE_ORDER",
            "Pre-order checkout records before payment confirmation",
            [
                ("ID", "BIGINT", "", "", "Primary pre-order ID"),
                ("BANK_ID", "BIGINT", "ID", "BANK", "Foreign key to film.bank"),
                ("BANK_NAME", "VARCHAR", "", "", "ID bank"),  # Intentional doc defect
                ("CINEMA_ADDRESS", "VARCHAR", "", "", "Tên cinema"),  # Intentional doc defect
                ("BANK_IDENTITY", "VARCHAR", "", "", "Customer account identifier (PII)"),
            ],
        ),
        (
            "PRE_ORDER_CUSTOMER",
            "Lưu thông tin lịch sử cập nhật của đơn hàng",  # Intentional copy-paste defect
            [
                ("ID", "BIGINT", "ID", "PRE_ORDER", "FK to pre_order"),
                ("IDENTITY_NAME", "VARCHAR", "", "", "Customer full name (PII)"),
                ("IDENTITY_CODE", "VARCHAR", "", "", "National ID number (PII)"),
                ("IDENTITY_EMAIL", "VARCHAR", "", "", "Customer email (PII)"),
            ],
        ),
        (
            "ORDER_CUSTOMER",
            "Lưu thông tin lịch sử cập nhật của đơn hàng",  # Intentional copy-paste defect
            [
                ("ID", "BIGINT", "ID", "ORDER", "FK to orders"),
                ("IDENTITY_NAME", "VARCHAR", "", "", "Customer full name (PII)"),
                ("IDENTITY_CODE", "VARCHAR", "", "", "National ID number (PII)"),
                ("IDENTITY_EMAIL", "VARCHAR", "", "", "Customer email (PII)"),
            ],
        ),
        (
            "CINEMA_FAVOURITE",
            "Lưu thông tin cocession crawl từ vendor",  # Intentional copy-paste defect
            [
                ("ID", "BIGINT", "", "", "Primary key"),
                ("BANK_IDENTITY", "VARCHAR", "", "", "Customer identifier (PII)"),
                ("CINEMA_ID", "BIGINT", "ID", "CINEMA", "FK to cinema"),
            ],
        ),
        (
            "SEAT_DEFINITION",
            "Lưu thông tin schedule của KH để email notify",  # Intentional copy-paste defect
            [
                ("ID", "BIGINT", "", "", "Primary key"),
                ("TYPE", "VARCHAR", "", "", "Seat type: normal, vip, couple, sweetbox, triple"),
            ],
        ),
        (
            "CAMPAIGN",
            "Lưu thông tin schedule của KH để email notify",  # Intentional copy-paste defect
            [
                ("ID", "BIGINT", "", "", "Campaign ID"),
                ("NAME", "VARCHAR", "", "", "Promotion campaign name"),
            ],
        ),
        (
            "VENDOR",
            "Cinema vendor master catalog",
            [
                ("ID", "BIGINT", "", "", "Vendor ID"),
                ("NAME_EN", "VARCHAR", "", "", "Vendor display name"),
                ("SECRET", "VARCHAR", "", "", "API signing secret key (Security.Secret)"),
            ],
        ),
        (
            "NOTIFY_SMS",
            "Outbound SMS notification logs",
            [
                ("ID", "BIGINT", "", "", "Log ID"),
                ("RECEIVER", "VARCHAR", "", "", "Recipient mobile phone (PII)"),
                ("CONTENT", "VARCHAR", "", "", "Số lượng hiện tại"),  # Intentional doc defect
            ],
        ),
        (
            "NOTIFY_OTT",
            "Outbound OTT push notification logs",
            [
                ("ID", "BIGINT", "", "", "Log ID"),
                ("BANK_IDENTITY", "VARCHAR", "", "", "Recipient account ID (PII)"),
                ("CONTENT", "VARCHAR", "", "", "Số lượng hiện tại"),  # Intentional doc defect
            ],
        ),
    ]

    for sheet_name, desc, cols in sheets:
        ws = wb.create_sheet(title=sheet_name)
        ws.append(["Table", sheet_name])
        ws.append(["Desc", desc])
        ws.append([])
        ws.append(
            ["No.", "Field", "", "Type", "", "", "", "", "", "Referenced Field", "Referenced Table", "Note"]
        )
        for idx, (fname, ftype, rfield, rtbl, note) in enumerate(cols, start=1):
            ws.append([idx, fname, "", ftype, "", "", "", "", "", rfield, rtbl, note])

    wb.save(path)


def generate_film_v1_workbook(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws_tables = wb.active
    ws_tables.title = "Tables"
    ws_tables.append(["No", "Table Name", "Description"])
    ws_tables.append([1, "FILM_QUERY", "Legacy V1 film booking orders (status='05' means success)"])
    ws_tables.append([2, "FILM_BOOK_TICKET_TYPE", "Legacy V1 booked ticket categories"])
    ws_tables.append([3, "FILM_BOOK_SEATS", "Legacy V1 individual booked seats"])

    ws_q = wb.create_sheet("FILM_QUERY")
    ws_q.append(["Column Name", "Type", "Nullable", "Description"])
    ws_q.append(["QUERY_ID", "BIGINT", "N", "Primary legacy booking ID"])
    ws_q.append(["STATUS", "CHAR(2)", "N", "Booking status ('05' = successful order)"])
    ws_q.append(["APP_MOBILE", "VARCHAR", "Y", "Raw customer mobile phone (PII)"])
    ws_q.append(["CREATED_DATE", "TIMESTAMP", "N", "Booking creation timestamp (UTC+7)"])

    wb.save(path)


def generate_film_sync_workbook(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DB_Landing_Request"
    ws.append(["Synthetic Sync SLA Specification"])
    ws.append([])
    ws.append(["No", "Table", "Group", "", "", "Sync Frequency", "Time Column", "Cutoff Policy"])
    ws.append([1, "orders", "Transaction", "", "", "Daily T-1", "created_date", "06:00 UTC+7"])
    ws.append([2, "pre_order", "Transaction", "", "", "Daily T-1", "created_date", "06:00 UTC+7"])
    wb.save(path)


def generate_taxi_workbook(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws_list = wb.active
    ws_list.title = "Danh sách bảng dữ liệu"
    ws_list.append(["Table", "Description"])
    ws_list.append(["trips", "Ride-hailing trip records (timestamps stored in UTC +00:00)"])
    ws_list.append(["booking_places", "Pickup/dropoff district metadata linked to trips"])
    ws_list.append(["merchants", "Partner fleet merchant configurations and payment credentials"])
    ws_list.append(["session_trackings", "App funnel telemetry (partial session_id match with trips)"])

    ws_trips = wb.create_sheet("trips")
    ws_trips.append(["JSON Sample Field", "Description"])
    ws_trips.append(['"createdAt": "2026-11-29T10:00:00Z",', "Trip creation time in UTC (+00:00); add +7h for local time"])
    ws_trips.append(['"paidTime": "2026-11-29T10:20:00Z",', "Thời gian di chuyển"])  # Intentional doc defect
    ws_trips.append(['"paymentMethod": 1,', "Phương thức thanh toán"])  # Missing enum intentionally
    ws_trips.append(['"serviceType": 0,', "0 = Car Taxi, 1 = Motorbike (exclude 1 for car KPIs)"])
    ws_trips.append(['"customerMobileNo": "0900000001",', "Customer mobile number (PII)"])
    ws_trips.append(['"driverMobileNo": "0911111111",', "Driver mobile number (PII)"])

    ws_bp = wb.create_sheet("booking_places")
    ws_bp.append(["JSON Sample Field", "Description"])
    ws_bp.append(['"tripId": "trip_001",', "Mã điểm đến"])  # Intentional doc defect (actually FK -> trips.id)
    ws_bp.append(['"merchantId": "M001",', "SDT merchant"])  # Intentional doc defect (actually merchant code)
    ws_bp.append(['"paymentMethod": 0,', "0: Tiền mặt, 1: QR-Pay, 2: Billing"])
    ws_bp.append(['"district": "Cầu Giấy",', "Pickup district name"])

    ws_m = wb.create_sheet("merchants")
    ws_m.append(["JSON Sample Field", "Description"])
    ws_m.append(['"payOnBehalfPassword": "***",', "Partner payout API password (Security.Secret)"])
    ws_m.append(['"payOnBehalfSecret": "***",', "Partner payout HMAC secret (Security.Secret)"])

    wb.save(path)


def generate_all() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    generate_film_v2_workbook(OUT_DIR / "sample_film_v2_schema.xlsx")
    generate_film_v1_workbook(OUT_DIR / "sample_film_v1_schema.xlsx")
    generate_film_sync_workbook(OUT_DIR / "sample_film_sync_sla.xlsx")
    generate_taxi_workbook(OUT_DIR / "sample_taxi_schema.xlsx")
    print(f"[OK] Generated 4 synthetic sample Excel schemas in {OUT_DIR}")


if __name__ == "__main__":
    generate_all()
