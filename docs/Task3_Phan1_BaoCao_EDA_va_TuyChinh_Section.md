# TASK 3 — PHẦN 1: QUY CHUẨN BÁO CÁO EDA DỊCH VỤ & CƠ CHẾ TÙY CHỈNH SECTION

**Phạm vi:** Tài liệu thiết kế chi tiết cho **Thẻ con 1 của Task 3** — chuẩn hóa cấu trúc một bài **Báo cáo phân tích khám phá sức khỏe dịch vụ (Operational EDA Report)** áp dụng chung cho hệ sinh thái dịch vụ VNPAY, quy trình tính toán chống ảo giác số liệu, và cơ chế **điều chỉnh số lượng Section / tự định nghĩa Section mới** theo yêu cầu người dùng.  
*Ghi chú: Toàn bộ thiết kế được kiểm chứng trực tiếp trên hai bộ schema thực tế tại VNPAY là **VnTaxi (`lakehouse.lh_vntaxi`)** và **Vé Phim (`Film V1 + V2`)**, minh họa xuyên suốt qua ngày báo cáo `29/11/2026` (kèm bản mẫu giao diện trực quan [Task3_Service_EDA_Superset_Demo.html](file:///f:/HA/task%201/Task3/Task3_Service_EDA_Superset_Demo.html)).*

---

## Tóm tắt điều hành (Executive Summary)

Khác với EDA trong bài toán huấn luyện Machine Learning (Task 1–2, tập trung soi `NULL`, ngoại lai và phân phối đặc trưng), **EDA báo cáo sức khỏe dịch vụ (Task 3)** phục vụ trực tiếp đội ngũ Vận hành / Product Owner / Lãnh đạo mỗi sáng nhằm trả lời nhanh 3 câu hỏi: *(1) Hôm qua dịch vụ tăng hay giảm so với bình thường? (2) Nếu giảm thì rơi ở khâu nào, do ai? (3) Hôm nay cần xử lý việc gì ngay?*

Để hệ thống vừa **chính xác tuyệt đối về số liệu** vừa **linh hoạt tùy biến nội dung theo từng người đọc**, Phần 1 thiết lập **3 trụ cột thiết kế**:

1. **Chuẩn hóa báo cáo thành 5 Section độc lập + 1 Khung Tóm tắt AI:** `Section 1 (Toàn cảnh Kinh doanh)` → `Section 2 (Phễu & Trạng thái GD)` → `Section 3 (Cảnh báo bất thường)` → `Section 4 (Kênh Ngân hàng & Đối tác)` → `Section 5 (Khách hàng & Voucher)`.
2. **Tách đôi tuyệt đối "Code/SQL tính số" và "LLM diễn giải":** Mọi phép cộng, tỷ lệ, so sánh kỳ (`DoD`, `WoW`, `TB 7 ngày`) và phát hiện bất thường được tính bằng **SQL/Code** thành gói **Fact JSON** gọn nhẹ; LLM chỉ đọc gói Fact JSON để viết phân tích nhân–quả và bị kiểm tra chéo lại bởi **Fact-Check Guardrail** trước khi gửi ra ngoài.
3. **Cơ chế tùy chỉnh Section 2 chiều:** Người dùng vừa có thể chọn **số lượng Section hiển thị** (`N = 3, 4, 5...` — hệ thống tự chấm điểm độ nóng `Importance Score` để giữ lại đúng `N` khối quan trọng nhất hôm nay), vừa có thể **tự định nghĩa thêm Section mới** qua biểu mẫu khai báo hoặc câu yêu cầu tiếng Việt có kiểm chứng cột dữ liệu.

```mermaid
flowchart LR
    A["1. Dữ liệu dịch vụ<br/>(VnTaxi, Vé Phim...)<br/>qua lớp ánh xạ chuẩn"] --> B["2. SQL / Rule Engine<br/>Tính 5 khối EDA + Cảnh báo<br/>(100% chính xác, không dùng LLM)"]
    B --> C["3. Gói Fact JSON<br/>(~20–30 chỉ số sạch)<br/>+ Chấm điểm Importance Score"]
    C --> D["4. Bộ lọc Section<br/>Chọn Top N Section<br/>+ Ghép Custom Section"]
    D --> E["5. LLM Analyst<br/>Viết nhận định nhân–quả<br/>& Hành động đề xuất"]
    E --> F["6. Fact-Check Guardrail<br/>Đối chiếu 100% số với Fact JSON<br/>→ Gửi Báo cáo & Superset"]
```

---

## Phần 1. Đối chiếu dữ liệu thực tế (VnTaxi vs Vé Phim) & Các bẫy nghiệp vụ

Khi đặt hai cơ sở dữ liệu thật của VNPAY cạnh nhau là **VnTaxi** (`lakehouse.lh_vntaxi` / MongoDB `dwhtaxi`) và **Vé Phim** (`Film V1: FILM_QUERY` và `Film V2: PRE_ORDER / ORDER`), có thể thấy **~80% logic kinh doanh là giống nhau**, nhưng **cách lưu trữ và các quy tắc nghiệp vụ ẩn khác nhau hoàn toàn**. Nếu cho AI Agent truy vấn trực tiếp vào hàng chục bảng thô mà không chuẩn hóa luật nghiệp vụ, báo cáo chắc chắn sẽ sai số liệu.

**Bảng 1. Đối chiếu cấu trúc dữ liệu thật và các bẫy nghiệp vụ giữa VnTaxi và Vé Phim**

| Khía cạnh phân tích | VnTaxi (`lakehouse.lh_vntaxi`) | Vé Phim (`V1 + V2`) | Bẫy nghiệp vụ bắt buộc phải khóa cứng |
|---|---|---|---|
| **Định danh Khách hàng** | `customerMobileNo_HASH` (`trips`), `userName_HASH` (`session_trackings`) | V1: `app_mobile_hash`<br>V2: `bank_identity_hash` | Cần quy về 1 khóa `customer_id` thống nhất để tính tỷ lệ Khách mới / Quay lại. |
| **Múi giờ giao dịch** | `createdAt` trên MongoDB lưu theo giờ **UTC** | `CREATED_DATE` lưu theo giờ Việt Nam (`UTC+7`) | **Bẫy lệch ngày:** Nếu quên `+ 7 giờ` ở VnTaxi, toàn bộ đơn từ 17h–24h tối sẽ bị nhảy sang ngày hôm sau. |
| **Đơn thành công** | Hãng `GSM`: `status IN (5,6,7)`<br>Hãng khác: `paid = true` kèm điều kiện `autoPaymentEnabled` & `paymentStatus = 1` (`statusNew`) | V1: `status = '05'`<br>V2: `STATUS = 'payment'` **và** `ISSUE_STATUS = 'issued'` | **Bẫy nghiệm thu:** Ở Vé Phim V2, chỉ lọc `STATUS = 'payment'` sẽ bỏ sót các đơn **đã trừ tiền nhưng rạp xuất vé bị `failed`/`timeout`**. |
| **Phễu & Lý do thất bại** | `session_trackings` → `trips.status` (0..7) vs `noDriverFound`, `status = 8` (tách `cancelByDriver`, `cancelByCallCenter`, `cancelByPartner`, khách hủy), `status = 9` (hoàn tiền) | `PRE_ORDER` → `ORDER.STATUS` (`initial`, `payment`, `expired`) → `ISSUE_STATUS` (`issued`, `failed`, `timeout`) → `ORDER_REFUND` (`approved`) | Ở VnTaxi, bảng `session_trackings` thi thoảng không map đủ 100% `sessionId` sang `trips` → bước đầu phễu tính ở cấp độ tổng hợp ngày, không ép `INNER JOIN`. |
| **Voucher hợp lệ** | Luật cập nhật 26/12/2024:<br>`discountStatus <> 3 AND discountAmount > 0 AND voucher <> ''` | `PROMOTION_STATUS = 'commit' AND PROMOTION_AMOUNT > 0` *(loại bỏ `hold`, `release`, `timeout`)* | Nếu chỉ kiểm tra `voucher IS NOT NULL` sẽ đếm nhầm cả các mã bị hủy/hoàn (`discountStatus = 3` hoặc `txDiscountAmount = 0`). |
| **Kênh bán (Bank / Ví)** | `bankId` nối `dim_bank` → **Ví VNPAY (`908401`)**, **Big4** (`VCB, BIDV, Agribank, VietinBank`), Bank khác | `BANK_ID` nối bảng `BANK` → **Ví VNPAY**, **Big4**, Bank khác | **Điểm chung 100%** trên toàn hệ sinh thái VNPAY — luôn có mặt ở mọi dịch vụ. |
| **Chiều đặc thù (20% riêng)** | Hãng xe (`companyCode`: GSM, EMDDI, Mai Linh, G7), loại xe (`serviceType = 1` là Bike, `0/null` là Taxi), tiền mặt vs online (`paymentMethod`), `rating`, `stages` (soi bot) | Cụm rạp (`VENDOR_NAME`: CGV, Lotte, BHD...), tên phim, số ghế/ước lượng khách (`couple=2, triple=3`), combo bỏng nước (`CONCESSION`), nguồn tài trợ KM (`VNPAY/Vendor/Bank`) | Nếu quên lọc `serviceType != 1` ở Taxi sẽ trộn cả xe máy (Bike) vào làm tụt AOV giả tạo. |

*Ghi chú về kiến trúc dữ liệu hiện tại:* Qua trao đổi thực tế với team, VNPAY hiện **chưa có sẵn lớp Data Mart hay Metadata đồng nhất giữa các dịch vụ**. Vì vậy, **Task 3** tập trung định nghĩa **Khuôn chuẩn đầu ra (5 Section + bộ cột nghiệp vụ chuẩn)** và cách vận hành Agent dựa trên bộ cấu hình/SQL chuẩn hóa từng dịch vụ (trình bày sâu ở **Phần 2 — Scale**); còn bài toán **tự động đọc Data Dictionary / DB Schema để sinh tài liệu chuẩn và SQL ánh xạ** sẽ được giải quyết triệt để ở **Task 4**.

---

## Phần 2. Quy chuẩn Template Báo cáo EDA 5 Section (+ Khung Tóm tắt AI)

Một bài báo cáo EDA dịch vụ hoàn chỉnh được tổ chức cố định theo trình tự đọc từ **Tổng quan → Truy vết điểm nghẽn → Báo động đỏ → Phân rã chi tiết**:

- **Đầu trang — Khung Tóm tắt Điều hành (AI Executive Summary):** 3–5 gạch đầu dòng do AI tổng hợp từ toàn bộ 5 Section bên dưới, gắn nhãn trạng thái (`Ổn định` / `Theo dõi` / `Cảnh báo cao`) và 2–3 hành động đề xuất cho đúng bộ phận phụ trách (`[Tech]`, `[Ops/Partner]`, `[Risk]`, `[Marketing]`).
- **5 Section phân tích độc lập** được chốt chuẩn trong **Bảng 2**.

**Bảng 2. Quy chuẩn chi tiết 5 Section của Báo cáo EDA dịch vụ VNPAY**

| Section | Tên Section & Câu hỏi nghiệp vụ | Chỉ số cốt lõi (KPIs) & Đối chứng | Bảng / Biểu đồ chuẩn (Superset) | Minh họa ánh xạ DB thật (`VnTaxi` vs `Vé Phim`) |
|---|---|---|---|---|
| **Section 1** | **Toàn cảnh Kinh doanh** *(Business Overview)*<br>*Hôm qua dịch vụ bán tốt hay xấu hơn quá khứ? Xu hướng 7–30 ngày ra sao?* | • Số đơn/cuốc thành công<br>• Tổng **Gross GMV** & Thực thu **Net GMV**<br>• Giá trị TB/đơn (**AOV**)<br>• Số khách giao dịch (**Active Users**)<br>• Tỷ lệ hoàn tất đơn (**CR %**)<br>*Luôn đối chiếu:* **DoD** (hôm kia), **WoW** (cùng thứ tuần trước), **TB 7 ngày** | • **4–5 KPI Cards** (Big Number + % WoW/DoD)<br>• **Biểu đồ xu hướng 7–30 ngày** (Cột số đơn + đường TB 7 ngày, tô đỏ ngày bất thường)<br>• **Bảng đối chiếu đa mốc** | • *Taxi:* `statusNew = True`, `totalPrice`, `realAmount`, `customerMobileNo_HASH`<br>• *Phim:* `STATUS='payment' & ISSUE_STATUS='issued'`, `VNPAY_TOTAL_AMOUNT`, `BILLING_AMOUNT`, `bank_identity_hash` |
| **Section 2** | **Phễu chuyển đổi & Trạng thái giao dịch** *(Funnel & Order Health)*<br>*Khách bị rơi ở bước nào? Tỷ lệ hủy/lỗi hôm qua có phình to bất thường không?* | • Tỷ lệ chuyển đổi qua **4 bước phễu**<br>• Tỷ trọng từng nhóm trạng thái lỗi/hủy trên tổng đơn khởi tạo<br>• Ước tính GMV bị thất thoát theo từng nguyên nhân | • **Biểu đồ Phễu 4 bước** (từ 100% đầu phễu xuống bước hoàn tất)<br>• **Bảng phân rã nguyên nhân mất đơn** (số lượng, %, % WoW, điểm nóng) | • *Taxi:* `session_trackings → trips → noDriverFound=false → statusNew`; lỗi tách `noDriverFound` / `cancelByDriver` / khách hủy / hoàn tiền<br>• *Phim:* `PRE_ORDER → ORDER → payment → issued`; lỗi tách `expired` / **trừ tiền nhưng lỗi xuất vé** / `ORDER_REFUND` |
| **Section 3** | **Cảnh báo bất thường & Khoanh vùng nguyên nhân** *(Anomaly & Risk Alerts)*<br>*Hôm nay có sự cố kỹ thuật, tụt bất thường hay dấu hiệu gian lận nào cần xử lý gấp?* | Tự động quét **3 nhóm cảnh báo** *(chi tiết tại Mục 2.1)*:<br>1. **Thủng ngưỡng KPI** (kèm khoanh vùng 1 bước)<br>2. **Sự cố vận hành / kỹ thuật**<br>3. **Rủi ro / Gian lận** | • **Bảng Cảnh báo xếp hạng theo mức độ** (`Cao` / `Trung bình` / `Thấp`) gồm 5 cột: Mức độ · Nhóm cảnh báo · Vấn đề · Điểm nóng · Gợi ý xử lý | • *Taxi:* `noDriverFound > 8%` (EMDDI 17h–20h); nghi vấn bot `stages 0→6 < 15s` dùng mã `TAXI50K`; đánh giá 1–2★ tăng<br>• *Phim:* `payment` nhưng `ISSUE_STATUS=timeout/failed > 2%` (CGV 18h–21h); `NOTIFY_OTT/SMS` lỗi > 1.5%; `PROMOTION_STATUS=timeout` |
| **Section 4** | **Cơ cấu Kênh Ngân hàng & Đối tác** *(Channel & Partner Mix)*<br>*Kênh Ví/Big4 nào và Đối tác nào đang kéo doanh thu đi lên hay đi xuống?* | • **Phần chung (VNPAY):** Số đơn, tỷ trọng %, % WoW, CR % theo Ví VNPAY / Big4 / Bank khác<br>• **Phần riêng (Plug-in):** Top đối tác cung cấp & chỉ số đặc thù dịch vụ | • **Bảng Kênh Ngân hàng** (Ví + Big4 + Khác)<br>• **Biểu đồ thanh ngang Đối tác** (tô đỏ đối tác giảm mạnh kèm % WoW) | • *Taxi:* `dim_bank` + `companyCode` (`GSM, EMDDI, Mai Linh, G7`), `serviceType` (Taxi/Bike), `paymentMethod` (Online/Tiền mặt)<br>• *Phim:* `BANK` + `VENDOR_NAME` (`CGV, Lotte, BHD, Galaxy`), phim hot, tỷ lệ mua kèm `CONCESSION` |
| **Section 5** | **Khách hàng & Hiệu quả Voucher** *(Customer & Promo Health)*<br>*Có giữ chân được khách không? Đốt mã giảm giá có vượt ngưỡng ngân sách không?* | • % **Khách mới** *(chưa mua trong 24 tháng — đồng nhất Task 2)* vs Khách quay lại vs Khách đi đều (≥2 lần/30N)<br>• % Đơn dùng Voucher hợp lệ<br>• **Tỷ lệ Trợ giá (`Tiền giảm / GMV`)** so với ngưỡng an toàn (VD: 8%)<br>• AOV có mã vs không mã & nguồn đồng tài trợ | • **Bảng chỉ số Khách hàng & Voucher**<br>• **Bảng Top mã Voucher / Campaign** (kèm phân tách nguồn tiền VNPAY / Đối tác / Bank) | • *Taxi:* Rule voucher `discountStatus <> 3 & discountAmount > 0`<br>• *Phim:* `PROMOTION_STATUS = 'commit'`, tách rõ `PROMOTION_VNPAY_AMOUNT`, `PROMOTION_VENDOR_AMOUNT`, `PROMOTION_BANK_AMOUNT` |

### 2.1. Chi tiết 3 nhóm cảnh báo tự động trong Section 3 (100% tính được bằng SQL/Rule)
Để tránh tình trạng AI "tự bịa ra cảnh báo", Section 3 vận hành hoàn toàn trên **3 bộ luật định lượng**:
1. **Nhóm 1 — Cảnh báo thủng ngưỡng KPI & Khoanh vùng 1 bước (*Contribution-to-Delta*):**
   - So sánh số đơn/GMV ngày `T-1` với **dải bình thường của cùng thứ trong 4 tuần gần nhất** (`Trung bình ± 2 × Độ lệch chuẩn`, hoặc ngưỡng lệch `±12%`). *Lưu ý: phải so cùng thứ trong tuần vì cuối tuần Vé Phim tăng gấp ~1,6 lần ngày thường.*
   - Khi tổng đơn thủng ngưỡng, SQL tự nhóm theo `partner_name`, `bank_group`, và `hour_slot` để tìm đúng lát cắt chiếm tỷ trọng sụt giảm lớn nhất *(VD: EMDDI & Agribank khung 17h–20h chiếm 64% tổng lượng cuốc hụt)*.
2. **Nhóm 2 — Cảnh báo sự cố vận hành & kỹ thuật:** Dựa trên ngưỡng SLA của các cột trạng thái có sẵn trong DB (`noDriverFound > 8%`, `trip_ratings 1–2★ > 4%`, Vé Phim `paid & issue_failed > 2%`, `NOTIFY_OTT/SMS failure > 1.5%`).
3. **Nhóm 3 — Cảnh báo rủi ro & gian lận:** Tận dụng tín hiệu đặc thù trong DB — tiêu biểu ở VnTaxi là quét mảng `stages` tìm các cuốc có thời gian chuyển từ `status=0` (đặt xe) sang `status=6` (thanh toán) **dưới 15 giây** trên quãng đường > 3 km kèm áp mã giảm giá (dấu hiệu bot/tài xế thông đồng trục lợi voucher).

### 2.2. Phân vai giữa Superset (Tương tác UI) và AI Agent (Phân tích chữ)
Khi người dùng muốn nhấn dropdown đổi mốc thời gian (`7 ngày`, `30 ngày`, `tùy chọn`) hoặc lọc theo kênh/đối tác:
- **Apache Superset (Native Filters):** Đảm nhiệm việc đổi bộ lọc và vẽ lại bảng/biểu đồ tức thì trong 1–3 giây bằng SQL trực tiếp (**0 đồng chi phí token LLM**).
- **AI Agent:** Đảm nhiệm 2 việc Superset không làm được: (1) tự động chạy lịch 8h sáng tổng hợp đa biểu đồ thành bài nhận xét nhân–quả kèm hành động cụ thể gửi qua Chat/Email (có link trỏ về Superset), và (2) tạo lại bài phân tích theo yêu cầu tùy biến hoặc hỏi đáp sâu qua Chatbot (trình bày ở Phần 3).

---

## Phần 3. Quy trình "SQL tính Fact JSON → LLM diễn giải → Fact-Check"

### 3.1. Vì sao tuyệt đối không đưa dữ liệu thô / file CSV cho LLM tự tính?
1. **Ảo giác tính toán (Math Hallucination):** LLM dự đoán ngôn ngữ theo xác suất, không phải bộ máy tính số học — đưa hàng nghìn dòng giao dịch để cộng GMV hay tính `% WoW` rất dễ lệch số, làm mất hoàn toàn độ tin cậy của báo cáo vận hành.
2. **Giới hạn ngữ cảnh & Chi phí (Context & Cost):** Mỗi ngày VnTaxi hay Vé Phim phát sinh hàng chục nghìn bản ghi — không thể đưa vào prompt và cực kỳ tốn chi phí token.
3. **Lệch chuẩn nghiệp vụ (Logic Drift):** Để LLM tự đọc bảng thô sẽ dễ quên cộng `+7h` ở Taxi, quên điều kiện `GSM`, hay đếm nhầm voucher bị hoàn.
4. **Không truy vết được (No Auditability):** Mọi con số trên báo cáo VNPAY phải mở được câu SQL gốc để kiểm chứng trong vài giây khi lãnh đạo hỏi lại.

### 3.2. Minh họa luồng dữ liệu thực tế cho ngày `29/11/2026` (Dịch vụ VnTaxi)

**Bước 1 — SQL Engine nén hàng chục nghìn dòng thành gói `Fact JSON` (~12–20 trường sạch):**
```json
{
  "service": "vntaxi",
  "report_date": "2026-11-29",
  "kpi": {
    "fulfilled_trips": 18530,
    "trips_wow_pct": -15.0,
    "gmv_gross_ty_vnd": 2.08,
    "completion_rate_pct": 66.7
  },
  "funnel": {
    "sdk_sessions_wow_pct": 7.0,
    "no_driver_found_pct": 14.8,
    "cancel_by_driver_pct": 8.9
  },
  "alerts": [
    { "level": "HIGH", "type": "SUPPLY_DROP", "hotspot": "EMDDI & Agribank (17h-20h)" },
    { "level": "HIGH", "type": "BOT_SIGNAL", "suspect_trips": 182, "voucher": "TAXI50K" }
  ],
  "section_scores": { "S1": 92, "S2": 96, "S3": 98, "S4": 74, "S5": 65 }
}
```

**Bước 2 — LLM Analyst đọc duy nhất gói `Fact JSON` để nối câu chuyện nhân–quả:**
> *"Ngày 29/11, VnTaxi hoàn tất **18.530 cuốc (-15,0% WoW)**, đạt GMV **2,08 tỷ VND**. Đáng chú ý, nhu cầu đặt xe không giảm (lượt mở app vẫn **+7,0% WoW**); nguyên nhân sụt giảm nằm ở nguồn cung tài xế khi tỷ lệ không tìm thấy xe (`noDriverFound`) tăng vọt lên **14,8%** và tài xế hủy đạt **8,9%**, tập trung tại hãng **EMDDI** và kênh **Agribank** khung **17h–20h**. Ngoài ra, hệ thống ghi nhận **182 cuốc nghi vấn bot** áp mã `TAXI50K` cần chuyển bộ phận Risk kiểm tra."*

**Bước 3 — Fact-Check Guardrail (Lớp khóa cuối bằng code):**
Trước khi gửi báo cáo, một hàm kiểm tra tự động trích toàn bộ con số xuất hiện trong văn bản LLM (`18.530`, `-15,0%`, `2,08`, `+7,0%`, `14,8%`, `8,9%`, `182`) và đối chiếu khớp **100%** với gói `Fact JSON` (cho phép sai số làm tròn hiển thị ±0,1). Nếu phát hiện bất kỳ con số "lạ" nào không có nguồn trong `Fact JSON`, hệ thống tự động yêu cầu LLM viết lại (tối đa 2 lần) hoặc trả về mẫu bản tin cố định an toàn.

---

## Phần 4. Cơ chế Tùy chỉnh Số lượng Section & Tự định nghĩa Section mới

Đây là phần giải quyết trực tiếp **Yêu cầu 2** của đề bài: *mỗi ý phân tích là một Section, người dùng có thể điều chỉnh số lượng Section quan trọng hiển thị và có thể tự định nghĩa Section mới*.

### 4.1. Điều chỉnh số lượng Section hiển thị (`max_sections = N`)
Trên thực tế vận hành, lãnh đạo cấp cao bận rộn chỉ muốn đọc bản **Rút gọn 3 Section nóng nhất** trong 1 phút, trong khi chuyên viên vận hành/PO muốn xem **Đầy đủ 5 Section**. Để hệ thống **không cắt bừa** khi người dùng chọn `N < 5`, mỗi Section được chấm điểm ưu tiên hằng ngày hoàn toàn bằng công thức định lượng (`Importance Score`, thang `0–100`):

$$\text{Importance Score}(S_k) = \text{BaseScore}(S_k) + \text{AnomalyBoost}(S_k)$$

- **`BaseScore` (Điểm nền tảng):** `Section 1 (Toàn cảnh)` luôn đặt mức nền cao nhất (`70đ`) hoặc gắn cờ `always_include = true` để người đọc luôn có bức tranh tổng thể trước khi xem chi tiết; các Section còn lại có điểm nền từ `50–60đ`.
- **`AnomalyBoost` (Điểm biến động hôm nay, tối đa `+40đ`):** Cộng tự động dựa trên mức độ bất thường đo được trong ngày `T-1`:
  - Có cảnh báo mức `HIGH` thuộc Section đó: **`+35đ`**.
  - Chỉ số chính lệch so với cùng thứ tuần trước (`|WoW| > 15%`): **`+25đ`**.
  - Có cảnh báo mức `MEDIUM` hoặc vượt ngưỡng mềm (VD: tỷ lệ trợ giá Voucher vượt 8% GMV): **`+20đ`**.
  - Biến động trong dải bình thường: **`+0đ` đến `+10đ`**.

**Bảng 3. Minh họa cách hệ thống tự chọn Top 3 Section linh hoạt theo tình hình thực tế từng ngày (VnTaxi)**

| Section | Ngày 29/11 *(Sự cố thiếu tài xế & bot)* | Kết quả khi chọn `N = 3` | Ngày 30/11 *(Cung xe ổn, nhưng Voucher cháy ngân sách 12% GMV)* | Kết quả khi chọn `N = 3` |
|---|---:|---|---:|---|
| **S1: Toàn cảnh Kinh doanh** | **92đ** *(nền 70 + WoW -15%)* | ✅ **Hiển thị (#3)** | **78đ** *(nền 70 + bắt buộc)* | ✅ **Hiển thị (#3)** |
| **S2: Phễu & Trạng thái** | **96đ** *(`noDriverFound` 14,8%)* | ✅ **Hiển thị (#2)** | 62đ *(bình thường)* | ⬜ Ẩn |
| **S3: Cảnh báo bất thường** | **98đ** *(2 cảnh báo Cao)* | ✅ **Hiển thị (#1)** | **94đ** *(1 cảnh báo Cao về Promo)* | ✅ **Hiển thị (#2)** |
| **S4: Kênh & Đối tác** | 74đ *(biến động vừa)* | ⬜ Ẩn | 66đ *(bình thường)* | ⬜ Ẩn |
| **S5: Khách hàng & Voucher** | 65đ *(trợ giá 6,6% — an toàn)* | ⬜ Ẩn | **95đ** *(trợ giá 12% > ngưỡng 8%)* | ✅ **Hiển thị (#1)** |

*Cơ chế ghi đè cá nhân (User Preference):* Ngoài chế độ **Auto-Rank** theo điểm nóng ở trên, mỗi team/người dùng có thể khai báo hồ sơ nhận báo cáo riêng: `pinned_sections` (luôn luôn hiện dù không có bất thường, VD team Marketing luôn ghim **S5**), `excluded_sections` (ẩn hẳn), và `max_sections` (số lượng tối đa).

### 4.2. Cơ chế Người dùng Tự định nghĩa Section mới (Custom Section)

Để tính năng tự định nghĩa Section vừa **dễ dùng cho business user**, vừa **chạy ổn định, không sai số hay phá tải DB**, hệ thống hỗ trợ **2 cấp độ triển khai nối tiếp nhau**:

#### Cấp độ 1 — Khai báo theo khuôn chuẩn (*Declarative Custom Section* — Ưu tiên Phase 1, chính xác 100%)
Người dùng (hoặc Analyst) tự định nghĩa Section mới bằng cách điền 4 thông tin đơn giản trên giao diện cấu hình (lưu thành một block JSON/YAML gắn vào hồ sơ dịch vụ). Hệ thống biên dịch tự động 4 thông tin này sang câu SQL chuẩn chạy trên lớp dữ liệu của dịch vụ:

```yaml
custom_sections:
  - section_id: "custom_film_concession_by_vendor"
    title: "Hiệu quả bán kèm Combo bỏng nước theo cụm rạp"
    owner_team: "Film Business Team"
    metrics:
      - "concession_attach_rate"   # % đơn có NUMBER_OF_CONCESSIONS > 0
      - "aov_with_concession"      # AOV đơn kèm combo vs chỉ mua vé
    group_by: ["partner_name"]     # VENDOR_NAME: CGV, Lotte, BHD, Galaxy
    filters: "DAY_OF_WEEK(txn_time_vn) IN (6, 7)"  # Chỉ xét cuối tuần
    alert_threshold: "concession_attach_rate < 25.0"
    schedule: "daily"
```

*Ưu điểm:* Không cần sửa code lõi, không phụ thuộc rủi ro LLM sinh sai SQL mỗi ngày, tính toán chính xác 100%, kiểm soát được thời gian chạy.

#### Cấp độ 2 — Tự định nghĩa bằng Ngôn ngữ tự nhiên (*NL-to-Section* — Phase 2, tích hợp Skill Text-to-SQL của Task 4)
Khi người dùng muốn tạo góc phân tích hoàn toàn mới bằng tiếng Việt *(VD: "Thêm 1 section so sánh tỷ lệ hủy chuyến giữa đơn trả tiền mặt và đơn online theo từng thành phố")*, luồng xử lý chạy qua **5 bước có kiểm soát**:

```mermaid
flowchart LR
    U["1. User gõ yêu cầu<br/>tiếng Việt tự nhiên"] --> V["2. Schema Check<br/>Kiểm tra các cột cần thiết<br/>có tồn tại trong Metadata?"]
    V -- "Thiếu cột" --> R["Từ chối minh bạch:<br/>Báo rõ DB không lưu cột này"]
    V -- "Đủ cột" --> G["3. Sinh SQL Read-Only<br/>+ Dry-run kiểm tra lỗi<br/>& ước lượng chi phí query"]
    G --> P["4. Hiển thị bản Xem trước<br/>(Bảng số + Nhận xét mẫu)<br/>cho User xác nhận"]
    P -- "User duyệt" --> S["5. Lưu thành Section cố định<br/>(SQL đã khóa, không cần<br/>sinh lại SQL mỗi ngày)"]
```

### 4.3. Các hàng rào an toàn bắt buộc (Guardrails cho Custom Section)
1. **Chỉ đọc (Strict Read-Only):** Tài khoản DB của Agent chỉ có quyền `SELECT`; bộ phân tích cú pháp SQL chặn tuyệt đối mọi lệnh sửa/xóa (`INSERT`, `UPDATE`, `DELETE`, `DROP`) hoặc `SELECT *` không có `LIMIT`/`GROUP BY`.
2. **Chống hỏi ngoài dữ liệu:** Bắt buộc đối chiếu yêu cầu với danh sách cột đã đăng ký trong Metadata; nếu không có cột tương ứng, trả lời thẳng là không có dữ liệu thay vì tự suy diễn.
3. **Giới hạn tài nguyên & chống phình báo cáo:** Mỗi Custom Section chịu giới hạn `query_timeout = 30s`, bắt buộc có điều kiện lọc ngày (`txn_time_vn`), và giới hạn tối đa **3–5 Custom Section** trên một báo cáo Daily để tránh quá tải DB Trino và giữ báo cáo súc tích.
4. **Cơ chế "Sinh 1 lần – Dùng nhiều lần" (Compile-Once, Run-Many):** Với Cấp độ 2, AI chỉ sinh SQL **một lần duy nhất** lúc người dùng tạo và bấm duyệt Section; từ các ngày sau, báo cáo Daily chỉ chạy lại đúng câu SQL đã duyệt để đảm bảo tính ổn định tuyệt đối.

---

## Phần 5. Giải đáp các câu hỏi phản biện trọng tâm của Team Lead

**Bảng 4. Tổng hợp các câu hỏi khó Team Lead có thể đặt ra cho Phần 1 và phương án trả lời**

| # | Câu hỏi phản biện của Team Lead | Phương án trả lời chắc chắn & khả thi |
|---|---|---|
| **1** | *Đã có Apache Superset vẽ biểu đồ và lọc ngày rồi, tại sao còn cần AI Agent viết báo cáo EDA?* | Superset rất giỏi **hiển thị trực quan và lọc tương tác**, nhưng người vận hành vẫn phải tự mở 5–10 biểu đồ mỗi sáng, tự đối chiếu từng bộ lọc để tìm nguyên nhân. AI Agent **không thay thế Superset** mà đứng ngay phía trên: tự động quét toàn bộ 5 khối vào 8h sáng, nối câu chuyện nhân–quả đa chiều *(VD: nhu cầu tăng +7% nhưng đơn giảm -15% do EMDDI thiếu xe 17h–20h)* thành 3–5 dòng đọc trong 1 phút kèm link mở thẳng Superset. |
| **2** | *Làm sao đảm bảo LLM không bịa số hoặc đổ lỗi sai nguyên nhân?* | Áp dụng **3 lớp khóa**: (1) LLM không bao giờ được tính toán — 100% số liệu và bảng khoanh vùng thủ phạm đều do **SQL/Trino** tính ra gói `Fact JSON`; (2) Prompt ép LLM chỉ được trích dẫn từ `Fact JSON`; (3) Lớp **Fact-Check Guardrail** quét tự động mọi con số trong văn bản trả ra, sai lệch so với `Fact JSON` sẽ bị chặn/viết lại ngay. |
| **3** | *Nếu user chọn `N = 3` Section nhưng hôm đó cả 4 Section đều có cảnh báo đỏ thì có bị giấu mất cảnh báo không?* | **Không.** Thứ nhất, **Section 3 (Cảnh báo bất thường)** luôn tổng hợp tất cả các cảnh báo mức `HIGH` của mọi khía cạnh vào cùng 1 bảng ưu tiên cao nhất. Thứ hai, nếu có trên `N` Section cùng vượt ngưỡng cảnh báo đỏ, hệ thống vẫn tôn trọng số lượng `N` nhưng chèn **1 dòng cờ cảnh báo ở chân báo cáo** *(VD: "Còn 1 cảnh báo mức Cao ở Section 5 — bấm để mở rộng")* để không bao giờ bỏ lọt sự cố nghiêm trọng. |
| **4** | *User tự định nghĩa 1 Section hỏi thông tin DB không có (VD: độ tuổi hoặc giới tính khách đặt taxi) thì Agent làm gì?* | Ở bước **Schema Check**, hệ thống kiểm tra yêu cầu với từ điển dữ liệu (Metadata) của dịch vụ. Khi không tìm thấy cột tương ứng, Agent **dừng ngay và phản hồi minh bạch** *(nêu rõ DB VnTaxi hiện chỉ có `customerMobileNo_HASH`, không lưu ngày sinh/giới tính)* đồng thời gợi ý các chiều phân tích thay thế có sẵn (VD: nhóm Khách mới vs Quay lại, Khu vực đặt xe). |
| **5** | *Nếu nhiều team cùng tự tạo hàng chục Custom Section nặng chạy lúc 8h sáng, DB Trino có bị nghẽn không?* | Kiểm soát bằng **4 cơ chế**: (1) Giới hạn tối đa 3–5 Custom Section/dịch vụ; (2) Mọi truy vấn bắt buộc phải có điều kiện phân vùng ngày (`partition filter`) và `timeout <= 30s`; (3) Áp dụng cơ chế **Cache kết quả theo ngày** (nhiều người trong cùng team xem chung 1 kết quả đã chạy, không query lại DB); (4) Lên lịch chạy lệch khung giờ (staggered batch từ 06:00–07:30 sáng trước giờ cao điểm). |
| **6** | *Công ty chưa có sẵn Data Mart trung gian giữa các DB dịch vụ, vậy bộ SQL của 5 Section này chạy vào đâu để không phải sửa code khi thêm dịch vụ mới?* | Đây chính là cầu nối sang **Phần 2 (Scale đa dịch vụ)** và **Task 4**: Thay vì sửa code lõi, mỗi dịch vụ khi onboard chỉ cần 1 hồ sơ khai báo (`service_config.yaml`) + bộ View/SQL ánh xạ về khuôn 5 Section chuẩn (được hỗ trợ sinh bán tự động qua **AI Skill đọc Data Dictionary / ERD ở Task 4** và có người duyệt 1 lần). Phần 2 sẽ trình bày chi tiết cơ chế này. |
