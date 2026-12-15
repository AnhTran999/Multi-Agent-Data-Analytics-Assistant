# BÁO CÁO CHUẨN HÓA METADATA & AUDIT LỖI EXCEL GỐC (OFFLINE METADATA ONBOARDING AGENT)

- **Model AI sử dụng:** `gemini-3.5-flash-lite` (LangChain `ChatGoogleGenerativeAI`) + Lớp Guardrail bảo mật & nghiệp vụ Platform.
- **Phạm vi chuẩn hóa:** 35 bảng vật lý (`film`: 25 bảng, `taxi`: 8 bảng, `agent_bi`: 2 bảng) · 485 cột · 10 thuật ngữ Business Glossary.

## 1. Các lỗi mô tả có thật trong Excel gốc đã được tự động phát hiện & sửa

| Đối tượng (Bảng / Cột) | Mô tả lỗi trong Excel gốc | Mô tả sạch sau chuẩn hóa | Nguyên nhân lỗi |
|---|---|---|---|
| `film.pre_order_customer` | Lưu thông tin lịch sử cập nhật của đơn hàng | Lưu thông tin định danh khách hàng tại bước khởi tạo đơn (pre-order) — đã sửa lỗi copy-paste Excel gốc ghi nhầm 'lịch sử cập nhật đơn hàng'. | Copy-paste nhầm mô tả của bảng ORDER_CHANGE_LOG |
| `film.order_customer` | Lưu thông tin lịch sử cập nhật của đơn hàng | Lưu thông tin định danh khách hàng của đơn Vé Phim đã tạo (chứa PII: tên, CCCD/mã định danh, email) — đã sửa lỗi copy-paste Excel gốc. | Copy-paste nhầm mô tả của bảng ORDER_CHANGE_LOG |
| `film.cinema_favourite` | Lưu thông tin cocession crawl từ vendor | Lưu danh sách rạp chiếu phim yêu thích của khách hàng — đã sửa lỗi copy-paste Excel gốc ghi nhầm 'cocession crawl từ vendor'. | Copy-paste nhầm mô tả của bảng CONCESSION |
| `film.seat_definition (+ 7 bảng CAMPAIGN* trong Excel V4)` | Lưu thông tin schedule của KH để email notify | Mô tả chuẩn tách riêng cho từng bảng SEAT_DEFINITION, CAMPAIGN, SUB_CAMPAIGN* theo nghiệp vụ thực tế. | Copy-paste nhầm mô tả bảng SCHEDULE sang 8 sheet liên tiếp |
| `film.pre_order.bank_name` | ID bank | Tên ngân hàng / ví thực hiện giao dịch (đã sửa lỗi copy-paste Excel gốc ghi nhầm 'ID bank'). | Ghi nhầm sang mô tả của cột BANK_ID |
| `film.pre_order.cinema_address` | Tên cinema | Địa chỉ vật lý của rạp chiếu phim (đã sửa lỗi copy-paste Excel gốc ghi nhầm 'Tên cinema'). | Ghi nhầm sang mô tả của cột CINEMA_NAME_VI |
| `film.notify_sms.content & notify_ott.content` | Số lượng hiện tại | Nội dung tin nhắn SMS/OTT gửi thông báo tới khách hàng. | Copy-paste nhầm mô tả cột số lượng |
| `taxi.trips.paid_time` | Thời gian di chuyển | Thời điểm thanh toán thành công của cuốc xe lưu theo giờ UTC (+00:00) — cần +7h sang giờ VN (đã sửa lỗi Excel gốc ghi nhầm 'Thời gian di chuyển'). | Ghi nhầm ý nghĩa cột (thực tế là thời điểm thanh toán UTC) |
| `taxi.trips.payment_method` | Phương thức thanh toán (thiếu Enum) | Phương thức thanh toán (đã ghép enum từ booking_places): 0 = Tiền mặt (Cash), 1 = QR-Pay (Online), 2 = Billing / Tự động trừ tài khoản (Online). | Thiếu bảng mã Enum; tự động ghép từ sheet booking_places |
| `taxi.booking_places.trip_id` | Mã điểm đến | Khóa ngoại FK liên kết tới taxi.trips.id (đã sửa lỗi Excel gốc ghi nhầm 'Mã điểm đến'). | Ghi nhầm ý nghĩa cột (thực tế là FK trỏ sang taxi.trips.id) |
| `taxi.booking_places.merchant_id` | SDT merchant | Mã định danh merchant / MST đối tác vận tải (đã sửa lỗi Excel gốc ghi nhầm 'SDT merchant'). | Ghi nhầm ý nghĩa cột (thực tế là mã định danh/MST merchant) |

## 2. Danh mục cột bảo mật đã gắn Tag tự động trên OpenMetadata

- **`Security.Secret` (3 cột — Cấm tuyệt đối):** `film.vendor.secret`, `taxi.merchants.pay_on_behalf_password`, `taxi.merchants.pay_on_behalf_secret`
- **`PII.Sensitive` (28 cột — Cấm SELECT trực tiếp):** `film.cinema_favourite.bank_identity`, `film.film_query.app_mobile`, `film.notify_ott.bank_identity`, `film.notify_sms.receiver`, `film.order_customer.identity_code`, `film.order_customer.identity_email`, `film.order_customer.identity_name`, `film.orders.bank_identity`, `film.pre_order.bank_identity`, `film.pre_order_customer.identity_code`, `film.pre_order_customer.identity_email`, `film.pre_order_customer.identity_name`, `taxi.booking_places.customer_name`, `taxi.booking_places.driver_mobile_no`, `taxi.booking_places.driver_name`, `taxi.booking_places.phone_number`, `taxi.merchants.beneficiary_wallet_account_no`, `taxi.merchants.wallet_account_no`, `taxi.payments.account_no`, `taxi.payments.mobile`, `taxi.session_trackings.full_name`, `taxi.session_trackings.user_name`, `taxi.trip_ratings.customer_mobile_no`, `taxi.trip_ratings.customer_name`, `taxi.trips.customer_mobile_no`, `taxi.trips.customer_name`, `taxi.trips.driver_mobile_no`, `taxi.trips.driver_name`

## 3. Bộ Knowledge Pack đã xuất cho Sub-agent 2
- `knowledge/film/ERD_film.md` & `knowledge/film/verified_sql.sql`
- `knowledge/taxi/ERD_taxi.md` & `knowledge/taxi/verified_sql.sql`
