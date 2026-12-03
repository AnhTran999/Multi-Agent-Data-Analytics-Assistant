# TASK 3 — PHẦN 2: KIẾN TRÚC SCALE ĐA DỊCH VỤ & HỆ THỐNG GIÁM SÁT TRÊN SUPERSET

**Phạm vi:** Tài liệu thiết kế kiến trúc mức cao (*High-Level Architecture*) cho **Thẻ con 2 của Task 3** — giải quyết bài toán **mở rộng hệ thống báo cáo EDA cho nhiều dịch vụ tại VNPAY (VnTaxi, Vé Phim, Vé máy bay, Xe khách...) mà không phải sửa code lõi**, trong điều kiện **chưa có sẵn lớp Data Mart vật lý đồng nhất**, đồng thời thiết kế **hệ thống giám sát (Monitoring)** kết hợp chặt chẽ giữa **Apache Superset** và bộ stack **LangChain / LangGraph / Langfuse (Self-hosted)**.  
*Ghi chú: Toàn bộ thiết kế đồng bộ trực tiếp với [Phần 1 (Quy chuẩn 5 Section & Tùy chỉnh)](file:///f:/HA/task%201/Task3/Task3_Phan1_BaoCao_EDA_va_TuyChinh_Section.md), liên kết chặt với **Vai trò số 1 của Task 4 (Nền móng Onboard)**, và được minh họa trực quan tại Tab 2 của [Task3_Service_EDA_Superset_Demo.html](file:///f:/HA/task%201/Task3/Task3_Service_EDA_Superset_Demo.html).*

---

## Tóm tắt điều hành (Executive Summary)

Tại VNPAY, mỗi dịch vụ có cấu trúc cơ sở dữ liệu, múi giờ, luật nghiệm thu đơn thành công và tiêu chí cảnh báo hoàn toàn khác nhau — trong khi công ty **chưa có sẵn tầng Data Mart vật lý chuẩn hóa chung** cho toàn bộ hệ sinh thái. Nếu xây Agent theo kiểu viết cứng (hardcode) cho từng dịch vụ, mỗi lần mở rộng sẽ phải sửa code lõi, sửa prompt và dựng lại dashboard mới.

Để đạt mục tiêu **Scale với 0 dòng sửa code lõi** và **Monitor toàn diện cả Kinh doanh lẫn Vận hành AI**, Phần 2 chốt **3 trụ cột kiến trúc**:

1. **Kiến trúc Scale 2 Pha (`Config-Driven + Logical Output Contract`):**
   - Tách cứng **1 Core Engine duy nhất (LangGraph)** dùng chung 80% quy trình xử lý, và **N Service Pack cắm ngoài** (`services/<service_id>/`) chứa 20% đặc thù (`service_config.yaml` + bộ 5 SQL chuẩn).
   - Thay vì phải chờ DE xây Data Mart vật lý, mỗi file SQL đọc thẳng bảng nguồn trên Trino/Lakehouse nhưng bắt buộc trả ra **đúng khuôn cột đầu ra chuẩn (*Logical Output Contract*)**.
   - Khâu khởi tạo Service Pack 1 lần ban đầu được **Task 4 (OpenMetadata + `ERD.md` + Skill Text-to-SQL)** tự động sinh nháp ~80% và DA/PO duyệt khóa cứng.
2. **Phân vai rạch ròi Tech Stack (`Single Source of Truth` — 0% chồng chéo):**
   - **LangGraph (+ LangChain):** Bộ não điều phối đồ thị có trạng thái (*StateGraph*) dùng chung cho mọi dịch vụ, tự động xử lý vòng lặp `Fact-Check Fail → Retry tối đa 2 lần → Fallback`.
   - **Langfuse (Self-hosted nội bộ VNPAY) — `AI & Pipeline Technical Monitor`:** Nơi duy nhất AI Engineer giám sát kỹ thuật (Trace từng node, latency SQL/LLM, tỷ lệ Fact-Check Pass/Retry/Fallback, chi phí token theo tag `service_id`, Prompt Versioning và nền tảng Evaluation ở Phần 4) — dữ liệu tài chính hoàn toàn nằm trong hạ tầng nội bộ VNPAY.
   - **Apache Superset (2 Lớp Dashboard) — `Business & Multi-Service Scale Monitor`:** Giao diện BI quen thuộc dành riêng cho Lãnh đạo/PO/Ops theo dõi **sức khỏe kinh doanh đa dịch vụ** và **lịch sử cảnh báo kinh doanh**, chỉ dùng đúng **2 bảng DB tổng hợp** (không sao chép thông số kỹ thuật AI từ Langfuse sang Superset).
3. **Chủ động phòng thủ các tình huống lỗi vận hành (*Operational Resilience*):** Thiết kế sẵn cơ chế ứng phó cho 5 tình huống thực tế nhất tại VNPAY: bảng nguồn đổ dữ liệu trễ (`DATA_DELAY`), nghẽn Trino giờ cao điểm sáng, LLM vượt quá số lần sửa Fact-Check, thay đổi luật nghiệp vụ/ngưỡng SLA, và kiểm soát chi phí token khi mở rộng sang 10–20 dịch vụ.

---

## Phần 1. Bài toán thực tế & Kiến trúc Scale 2 Pha (Zero Core-Code Change)

### 1.1. Hai rào cản lớn khi mở rộng từ 1 dịch vụ lên toàn hệ sinh thái VNPAY
1. **Rào cản dữ liệu phân mảnh:** VnTaxi lưu trên Lakehouse từ MongoDB (`createdAt` theo UTC cần `+7h`, đơn thành công xét `statusNew` tách riêng GSM), trong khi Vé Phim gộp 2 phiên bản V1/V2 (`CREATED_DATE` giờ VN, thành công phải đồng thời `STATUS='payment'` và `ISSUE_STATUS='issued'`). Vé máy bay hay Xe khách lại có các bảng trạng thái xuất vé/nhà xe khác nữa.
2. **Rào cản chưa có Data Mart chuẩn sẵn:** Nếu thiết kế phụ thuộc cứng vào việc đội Data Engineering phải dựng trước một bảng Data Mart vật lý chung (`dm_all_services`) cho mọi dịch vụ thì tiến độ sẽ bị tắc nghẽn ngay từ bước đầu.

### 1.2. Kiến trúc 2 Pha & Vai trò nền móng của Task 4
Để tháo gỡ đồng thời cả 2 rào cản trên, hệ thống vận hành theo **2 pha tách biệt**:

```mermaid
flowchart TB
    subgraph P1["PHA 1: ONBOARD DỊCH VỤ MỚI (Làm 1 lần duy nhất — Vai trò #1 của Task 4)"]
        A1["Tài liệu thô dịch vụ mới<br/>Excel Data Dictionary + SQL mẫu"] --> A2["Task 4: AI Agent Chuẩn hóa<br/>→ OpenMetadata + ERD.md"]
        A2 --> A3["Skill Text-to-SQL sinh nháp:<br/>1) service_config.yaml<br/>2) Bộ 5 SQL chuẩn (Logical Contract)"]
        A3 --> A4["DA / PO duyệt 1 lần<br/>Chạy validate_service (Dry-run)<br/>→ Khóa cứng & lưu vào Verified SQL"]
    end

    subgraph P2["PHA 2: VẬN HÀNH HẰNG NGÀY (1 Core Engine LangGraph — 0 sửa code lõi)"]
        B1["Scheduler chạy lệch giờ<br/>(06:00 – 07:30 sáng)"] --> B2["LangGraph Core Engine<br/>Đọc thư mục services/<service_id>/"]
        B2 --> B3["Data Readiness Check<br/>Kiểm tra dữ liệu ngày T-1 đã đổ đủ?"]
        B3 -- "Đủ dữ liệu" --> B4["Chạy 5 SQL chuẩn + Custom SQL đã khóa<br/>(Tool thuần trên Trino, 0 LLM sinh SQL)"]
        B4 --> B5["Nén Fact JSON + Chấm Importance Score<br/>(Chọn Top N Section theo User Profile)"]
        B5 --> B6["LLM Analyst (LangChain)<br/>Viết nhận định nhân–quả"]
        B6 --> B7{"Fact-Check Guardrail<br/>(Code đối chiếu 100% số)"}
        B7 -- "Sai số (≤ 2 lần)" --> B6
        B7 -- "Khớp 100%<br/>(hoặc Fallback an toàn)" --> B8["Gửi Báo cáo Daily (Chat/Email)<br/>& Ghi 2 bảng Business Unified cho Superset"]
    end

    A4 -. "Commit thư mục<br/>services/<service_id>/" .-> B2
    B2 -. "Langfuse CallbackHandler<br/>(Tự động đẩy toàn bộ AI Ops & Trace)" .-> LF["Langfuse (Self-hosted)<br/>AI Ops · Trace · Cost · Prompt Ops"]
```

### 1.3. Nguyên tắc "Logical Output Contract" (Không cần chờ Data Mart vật lý)
Thay vì yêu cầu Data Mart vật lý ở đầu vào, hệ thống chuẩn hóa ở **đầu ra của bộ 5 câu SQL** trong mỗi Service Pack:
- Mỗi dịch vụ tự khai báo câu SQL đọc trực tiếp từ bảng nguồn thực tế của mình trên Trino/Iceberg (tự nhúng sẵn múi giờ `+7h`, rule `GSM`, rule `ISSUE_STATUS='issued'`...).
- Bắt buộc mọi file SQL phải `SELECT ... AS` về **đúng bộ tên cột chuẩn** mà Core Engine hiểu (**Bảng 1**).
- *Tính sẵn sàng cho tương lai:* Khi nào DE xây xong Data Mart vật lý cho một dịch vụ, ta chỉ đổi mệnh đề `FROM` trong file SQL của dịch vụ đó — **Core Engine, Prompt LLM và Dashboard Superset không phải sửa 1 dòng nào**.

**Bảng 1. Khuôn đầu ra chuẩn (*Logical Output Contract*) giúp 1 Core Engine đọc được mọi dịch vụ**

| Nhóm SQL trong Service Pack | Cột đầu ra bắt buộc (*Output Contract*) | Ý nghĩa khi Scale đa dịch vụ |
|---|---|---|
| `s1_overview.sql` | `report_date`, `service_id`, `fulfilled_orders`, `gross_gmv`, `net_gmv`, `active_users`, `completion_rate` | Core Engine tự động tính `DoD`, `WoW`, `TB 7 ngày` và phát hiện thủng ngưỡng giống hệt nhau cho mọi dịch vụ. |
| `s2_funnel_status.sql` | `report_date`, `service_id`, `step_order`, `step_name`, `step_count`, `drop_reason`, `drop_count`, `drop_pct` | Vẽ chung 1 loại biểu đồ phễu 4 bước và bảng lý do mất đơn dù tên bước ở Taxi khác Phim. |
| `s3_anomalies.sql` | `report_date`, `service_id`, `severity`, `alert_group`, `issue_title`, `hotspot`, `metric_value`, `threshold`, `suggested_action` | Quét sẵn cả cảnh báo chung (thủng KPI) lẫn cảnh báo đặc thù (bot Taxi, lỗi xuất vé Phim) về chung 1 bảng cảnh báo. |
| `s4_channel_partner.sql` | `report_date`, `service_id`, `dim_type` (`BANK`/`PARTNER`), `dim_name`, `orders`, `gmv`, `wow_pct`, `cr_pct` | Phần `BANK` (Ví/Big4) đồng nhất 100%; phần `PARTNER` tự nạp hãng xe / cụm rạp / hãng bay theo từng dịch vụ. |
| `s5_customer_promo.sql` | `report_date`, `service_id`, `new_user_pct`, `returning_user_pct`, `voucher_order_pct`, `subsidy_gmv_pct`, `top_vouchers_json` | Đồng nhất định nghĩa Khách mới (24 tháng từ Task 2) và kiểm soát trần ngân sách trợ giá. |

---

## Phần 2. Cấu trúc Service Pack (`taxi.yaml` vs `film.yaml`) & Quy trình Onboard Dịch vụ mới

### 2.1. Tổ chức thư mục theo kiểu Plug-in
Mỗi dịch vụ là một thư mục độc lập cắm vào Core Engine:

```text
report-agent-core/                     # CODE LÕI (Không sửa khi thêm dịch vụ mới)
├── graph/                             # LangGraph StateGraph (Daily Report Workflow)
├── tools/                             # Tool thuần: trino_runner, data_readiness, fact_checker, notifier
└── services/                          # THƯ MỤC PLUG-IN DỊCH VỤ
    ├── vntaxi/                        # Service Pack 1
    │   ├── service_config.yaml        # Khai báo cấu hình, SLA, người nhận, Custom Sections
    │   └── sql/ (s1..s5 + custom/)    # Bộ SQL đã duyệt theo Output Contract
    ├── film/                          # Service Pack 2
    │   ├── service_config.yaml
    │   └── sql/ (s1..s5 + custom/)
    └── flight/                        # Service Pack 3 (Thêm mới chỉ cần tạo thêm thư mục này)
```

### 2.2. Đối chiếu cấu hình `service_config.yaml` giữa VnTaxi và Vé Phim

**Bảng 2. So sánh phần khai báo cấu hình riêng (20% đặc thù) giữa 2 dịch vụ thật tại VNPAY**

| Khối cấu hình | `services/vntaxi/service_config.yaml` | `services/film/service_config.yaml` |
|---|---|---|
| **Định danh & Lịch chạy** | `service_id: "vntaxi"`<br>`unit_label: "cuốc"`<br>`schedule_cron: "0 6 * * *"` *(06:00 sáng)* | `service_id: "film"`<br>`unit_label: "đơn vé"`<br>`schedule_cron: "15 6 * * *"` *(06:15 sáng — lệch giờ)* |
| **Kiểm tra dữ liệu sẵn sàng** | Kiểm tra bảng `lh_vntaxi.trips` có bản ghi `createdAt + 7h` tới `23:55` ngày `T-1` và sản lượng ≥ 30% TB 7 ngày | Kiểm tra `FILMV2_ORDERS` có bản ghi tới `23:55` ngày `T-1` và hoàn tất job đồng bộ V1+V2 |
| **Ngưỡng cảnh báo SLA (S3)** | • `wow_drop_pct: -12.0`<br>• `no_driver_found_max: 8.0%`<br>• `bot_stage_max_sec: 15` *(stages 0→6)*<br>• `low_rating_max: 4.0%` | • `wow_drop_pct: -12.0`<br>• `paid_issue_failed_max: 2.0%`<br>• `notify_ott_sms_fail_max: 1.5%`<br>• `promo_timeout_max: 2.0%` |
| **Ngưỡng Voucher (S5)** | `subsidy_gmv_cap: 8.0%` | `subsidy_gmv_cap: 8.0%` *(kèm phân rã nguồn VNPAY/Vendor/Bank)* |
| **Hồ sơ người nhận & Top N** | • **Ban GĐ:** `max_sections: 3` *(Auto-Rank)*<br>• **Ops Taxi:** `max_sections: 5`, `pinned: [S2, S3]` | • **Ban GĐ:** `max_sections: 3` *(Auto-Rank)*<br>• **Film Biz:** `max_sections: 5`, `custom: [concession_by_vendor]` |
| **Ngữ cảnh Prompt ngắn** | *"Đơn vị là cuốc xe; chú ý tách rõ nguyên nhân thiếu tài xế vs khách hủy; tách riêng GSM và EMDDI."* | *"Đơn vị là đơn vé; cuối tuần sản lượng tăng mạnh nên ưu tiên so WoW; lưu ý lỗi đã trừ tiền nhưng không xuất được vé."* |

### 2.3. Quy trình 3 bước Onboard dịch vụ thứ 3 (VD: Vé máy bay `flight`) — 0 dòng sửa code lõi
1. **Bước 1 — Chuẩn hóa Metadata & Sinh nháp (nhờ Task 4):** Đưa Excel Data Dictionary + vài SQL mẫu của Vé máy bay vào **Task 4** để sinh OpenMetadata + `ERD.md`, rồi dùng Skill Text-to-SQL sinh nháp `services/flight/service_config.yaml` và 5 file `sql/s1..s5.sql`.
2. **Bước 2 — Duyệt nghiệp vụ & Chạy kiểm định tự động (1 lần):** DA/PO kiểm tra lại rule đặc thù *(VD: vé xuất thành công vs hoàn/đổi vé, hãng bay VNA/Vietjet/Bamboo)*. Chạy công cụ kiểm định tự động (`validate_service --service flight`) để xác nhận: (a) YAML đúng chuẩn, (b) SQL chỉ đọc Read-Only & chạy dưới `30s`, (c) Tên cột đầu ra khớp **100% Logical Output Contract**.
3. **Bước 3 — Kích hoạt (Zero Downtime):** Commit thư mục `services/flight/` vào Git. Sáng hôm sau Scheduler tự quét thấy dịch vụ mới → LangGraph tự chạy → Báo cáo gửi ra → Superset tự xuất hiện thêm lựa chọn **"Vé máy bay"** trên cả Lớp 1 và Lớp 2 mà **không cần sửa code hay sửa giao diện dashboard**.

---

## Phần 3. Phân vai Tech Stack: Langfuse (AI Ops) vs Apache Superset (Business Scale)

Một câu hỏi phản biện rất sắc từ Team Lead là: *"Đã dùng Langfuse để monitor Agent rồi thì Apache Superset còn làm nhiệm vụ gì, nhét log vận hành AI lên Superset có bị thừa và nhân đôi công cụ không?"*

Để tránh hoàn toàn tình trạng chồng chéo, kiến trúc áp dụng nguyên tắc **Single Source of Truth — tách bạch 100% theo đối tượng và bài toán**:
- **Langfuse (Self-hosted):** Độc quyền chịu trách nhiệm **AI & Pipeline Technical Monitoring** (Trace từng node, thời gian chạy SQL/LLM, tỷ lệ Fact-Check Retry/Fallback, chi phí Token theo dịch vụ, Prompt Version, Evaluation) — dành cho **AI Engineer / Dev**.
- **Apache Superset:** Tập trung 100% vào **Business Health & Multi-Service Scale Monitoring** (KPI, phễu, đối tác, ma trận sức khỏe N dịch vụ và xu hướng cảnh báo kinh doanh) — dành cho **Lãnh đạo, PO, Ops, Team Lead**. Không nhân đôi bất kỳ bảng log AI kỹ thuật nào sang Superset.

```mermaid
flowchart LR
    subgraph CORE["LÕI XỬ LÝ (AI Backend)"]
        LG["LangGraph StateGraph<br/>(+ LangChain Tools & Prompts)<br/>• Chạy chung cho mọi YAML<br/>• Retry Fact-Check / Fallback"]
    end

    subgraph OBS["AI & PIPELINE TECHNICAL MONITOR (Dành cho AI Eng / Dev)"]
        LF["Langfuse (Self-hosted nội bộ VNPAY)<br/>• Trace chi tiết từng node & retry<br/>• Latency SQL/LLM & Fact-Check Rate<br/>• Token & Cost theo tag service_id<br/>• Prompt Ops & Evaluation (Phần 4)"]
    end

    subgraph BI["BUSINESS & MULTI-SERVICE SCALE MONITOR (Dành cho Lãnh đạo / PO / Ops)"]
        DB["Đúng 2 Bảng DB Kinh doanh chuẩn<br/>1) agent_daily_metrics_unified<br/>2) agent_alert_logs"]
        SS["Apache Superset (2 Lớp)<br/>• Lớp 1: EDA 5 Section (1 template / N dịch vụ)<br/>• Lớp 2: Ma trận Sức khỏe Đa dịch vụ<br/>  & Lịch sử Cảnh báo Kinh doanh"]
    end

    LG -->|"CallbackHandler tự động<br/>(0 bảng log tự dựng thêm)"| LF
    LG -->|"Ghi Fact chuẩn hóa & Alert"| DB
    DB --> SS
```

**Bảng 3. Phân định rạch ròi trách nhiệm từng công nghệ trong hệ thống (0% giẫm chân nhau)**

| Công nghệ | Vai trò cốt lõi | Đối tượng dùng chính | Phạm vi độc quyền (không làm thay công cụ khác) |
|---|---|---|---|
| **LangChain** | Lớp giao tiếp LLM, Prompt Template & Tool chuẩn | Backend hệ thống | Chuẩn hóa cách gọi model (dễ đổi giữa GPT / Gemini / Qwen nội bộ mà không sửa logic lõi) và bọc các hàm SQL/Guardrail thành Tool. |
| **LangGraph** | Bộ điều phối luồng có trạng thái (*Stateful Orchestrator*) | Backend hệ thống | Mô hình hóa vòng lặp có điều kiện (`Data Readiness → SQL → LLM → Fact-Check Retry → Fallback`); đồng thời tái sử dụng trực tiếp cho hội thoại multi-turn & `input-required` của Chatbot A2A ở Phần 3. |
| **Langfuse** *(Self-hosted)* | **AI & Pipeline Technical Monitor + Prompt Ops + Eval** | **AI Engineer / DevOps** | • Nơi **duy nhất** theo dõi kỹ thuật AI: Trace từng bước, thời gian SQL/LLM, tỷ lệ pass/retry/fallback của Fact-Check, chi phí token theo tag `service_id`.<br>• Triển khai **Self-hosted nội bộ VNPAY** → 100% dữ liệu doanh thu không đi ra cloud ngoài. |
| **Apache Superset** | **Business Health & Multi-Service Scale Monitor** | **Lãnh đạo, PO, Ops, Team Lead** | • Nơi **duy nhất** vẽ biểu đồ kinh doanh tương tác (phễu, xu hướng 30 ngày, kênh Bank/Đối tác) và theo dõi sức khỏe + cảnh báo kinh doanh ngang toàn bộ các dịch vụ đã onboard trên công cụ BI quen thuộc của VNPAY. |

---

## Phần 4. Thiết kế 2 Lớp Dashboard Monitor trên Superset & 2 Bảng DB nghiệp vụ

Để chứng minh trọn vẹn yêu cầu *"hỗ trợ monitor và đưa ra dashboard thể hiện yếu tố scale trên Superset"* mà vẫn tinh gọn (không đẻ thừa hạ tầng log), Superset triển khai **2 lớp Dashboard** đọc từ **đúng 2 bảng DB chuẩn hóa**.

### 4.1. Lớp 1 — Dashboard Sức khỏe Dịch vụ 5 Section (*1 Template phục vụ N dịch vụ*)
- Chính là giao diện **Tab 1** trong bản mẫu [Task3_Service_EDA_Superset_Demo.html](file:///f:/HA/task%201/Task3/Task3_Service_EDA_Superset_Demo.html).
- Sử dụng **Native Filter `service_id`** (`VnTaxi`, `Vé Phim`, `Vé máy bay`, `Xe khách`...) và bộ lọc mốc thời gian (`7N / 30N / tùy chọn`).
- **Giá trị Scale:** Thay vì đội BI phải dựng 15 Dashboard riêng lẻ cho 15 dịch vụ, toàn hệ sinh thái dùng chung **1 template Superset chuẩn 5 Section**. Dịch vụ mới chỉ cần đẩy kết quả chuẩn hóa vào bảng chung là tự động hiển thị trên Superset.

### 4.2. Lớp 2 — Dashboard Toàn cảnh Đa dịch vụ (*Multi-Service Executive & Alert Monitor*)
Dành cho Ban Lãnh đạo, PO và Trưởng khối vận hành giám sát toàn hệ sinh thái trên **1 màn hình duy nhất** (minh họa tại **Tab 2** của bản demo HTML), gồm **2 khối kinh doanh trọng tâm**:
1. **Khối 1 — Ma trận Sức khỏe Đa dịch vụ (*Multi-Service Health Matrix*):**
   - Thẻ KPI tổng hợp toàn hệ sinh thái (*Số dịch vụ đang Scale · Tổng GMV hôm nay · Tổng số cảnh báo Cao · Tình trạng cập nhật dữ liệu*).
   - Bảng so sánh ngang mọi dịch vụ đã onboard (`VnTaxi`, `Vé Phim`, `Vé máy bay`, `Xe khách`...): *Gói Service Pack (`YAML + 5 SQL`, 0 dòng sửa code lõi) · Số đơn & % WoW · GMV · Số cảnh báo Cao · Trạng thái dữ liệu (`Đã cập nhật` / `Đang chờ dữ liệu nguồn`)*.
2. **Khối 2 — Giám sát Cảnh báo Kinh doanh Đa dịch vụ (*Cross-Service Alert Monitor*):**
   - Bảng tổng hợp các cảnh báo kinh doanh/vận hành mức `Cao`/`Trung bình` đang mở xuyên suốt các dịch vụ *(VD: thiếu tài xế EMDDI, bot TAXI50K, lỗi xuất vé CGV)* cùng người/team phụ trách xử lý.
   - Xu hướng số cảnh báo 7–30 ngày theo từng dịch vụ để PO phát hiện điểm nóng lặp lại hoặc ngưỡng SLA đặt quá nhạy (gây "nhờn" cảnh báo) → tinh chỉnh lại trong file YAML.

### 4.3. Hai bảng DB chuẩn hóa nuôi toàn bộ Superset (không nhân đôi dữ liệu với Langfuse)

**Bảng 4. Thiết kế đúng 2 bảng DB gọn nhẹ phục vụ cả Superset Lớp 1 & Lớp 2**

| Tên bảng | Hạt dữ liệu (Grain) | Các trường cốt lõi | Phục vụ khối nào trên Superset? |
|---|---|---|---|
| **1. `agent_daily_metrics_unified`** | 1 dịch vụ × 1 ngày × 1 chỉ số / chiều phân rã | `report_date`, `service_id`, `section_id`, `dim_type`, `dim_name`, `metric_key`, `metric_value`, `wow_pct`, `importance_score`, `data_status` (`READY`/`DELAY`) | Nuôi toàn bộ **Lớp 1 (5 Section)** & **Ma trận Sức khỏe Đa dịch vụ (Lớp 2)**. |
| **2. `agent_alert_logs`** | 1 cảnh báo kinh doanh phát hiện được | `report_date`, `service_id`, `severity`, `alert_group`, `issue_title`, `hotspot`, `suggested_action`, `owner_team`, `ack_status` | Nuôi **Section 3 (Lớp 1)** & **Giám sát Cảnh báo Đa dịch vụ (Lớp 2)**. |

*(Toàn bộ nhật ký kỹ thuật của AI Agent như Trace LangGraph, thời gian chạy SQL/LLM, số lần retry Fact-Check và chi phí Token được lưu và xem trực tiếp tại **Langfuse Self-hosted** — không cần tạo thêm bảng DB thứ 3 hay dựng lại biểu đồ AI Ops trên Superset.)*

---

## Phần 5. Xử lý các Tình huống Lỗi Vận hành thực tế (Operational Resilience)

Để hệ thống không chỉ đẹp trên sơ đồ mà chạy ổn định mỗi sáng tại VNPAY, kiến trúc xử lý sẵn **5 edge-case trọng yếu**:

**Bảng 5. Phương án xử lý 5 sự cố vận hành thực tế khi Scale đa dịch vụ**

| # | Tình huống sự cố thực tế | Hậu quả nếu không xử lý | Cơ chế phòng thủ trong thiết kế |
|---|---|---|---|
| **1** | **Dữ liệu nguồn đổ trễ (`DATA_DELAY`)**<br>*Job ETL đồng bộ MongoDB/Oracle sang Trino bị chậm lúc 6h sáng* | Agent chạy SQL ra số thiếu (tụt ảo -60%), bắn cảnh báo giả làm náo loạn ban lãnh đạo. | Node `Data Readiness Check` ở đầu đồ thị LangGraph kiểm tra timestamp mới nhất (`>= 23:55` ngày `T-1`) và ngưỡng tối thiểu. Nếu thiếu: tự động **tạm dừng và retry sau mỗi 15 phút** (tối đa 3 lần). Quá 07:45 vẫn chưa đủ → gửi thông báo *"Báo cáo tạm hoãn do dữ liệu nguồn chậm"* & đánh cờ `DATA_DELAY` lên Superset, **tuyệt đối không gửi số sai**. |
| **2** | **Nghẽn tài nguyên Trino khi chạy 10–20 dịch vụ cùng lúc** | Hàng chục câu SQL nặng quét cùng thời điểm 07:30 làm chậm cả hệ thống BI chung. | (1) **Chạy lệch giờ (`Staggered Schedule`)** trải từ 06:00–07:30 sáng; (2) Mỗi câu SQL bắt buộc lọc phân vùng ngày & giới hạn `timeout <= 30s`; (3) **Cache kết quả theo ngày** trong bảng `agent_daily_metrics_unified` để nhiều nhóm người đọc cùng dịch vụ (Ban GĐ 3 Section, Ops 5 Section) dùng chung 1 lần chạy SQL duy nhất. |
| **3** | **LLM viết sai số hoặc vượt quá 2 lần sửa Fact-Check** | Báo cáo bị tắc không gửi được hoặc gửi nhầm số liệu ảo giác ra ngoài. | LangGraph sử dụng nhánh rẽ có điều kiện (*Conditional Edge*): nếu lần 1 sai số → trả đúng danh sách số sai cho LLM viết lại (tối đa 2 lần). Nếu lần 3 vẫn không khớp → **kích hoạt nhánh Fallback an toàn** (render mẫu bản tin chuẩn hóa trực tiếp từ `Fact JSON` bằng template cố định, 0% sai số), đồng thời gắn tag `FALLBACK` & bắn cảnh báo kỹ thuật cho Dev trên **Langfuse**. |
| **4** | **Thay đổi luật nghiệp vụ hoặc ngưỡng cảnh báo** *(VD: Taxi đổi luật tính Voucher)* | Phải sửa code, build lại container và deploy lại toàn bộ hệ thống cho mọi dịch vụ. | Tách biệt hoàn toàn: đổi luật tính số chỉ sửa đúng 1 file SQL trong `services/vntaxi/sql/`; đổi ngưỡng cảnh báo chỉ sửa `service_config.yaml`; đổi văn phong nhận xét chỉ tạo version mới trên **Langfuse Prompt Management**. Không ảnh hưởng bất kỳ dịch vụ nào khác. |
| **5** | **Đội chi phí LLM khi mở rộng 20 dịch vụ & hàng chục Custom Section** | Chi phí API tăng vọt ngoài kiểm soát. | (1) Mọi phép tính số liệu do SQL làm, LLM chỉ nhận gói `Fact JSON` nén ~500–800 tokens nên chi phí cực thấp (~vài cent/dịch vụ/ngày); (2) Giới hạn tối đa 3–5 Custom Section/dịch vụ; (3) **Langfuse** theo dõi cost theo thẻ `service_id` và cảnh báo ngay nếu ngân sách ngày vượt ngưỡng. |

---

## Phần 6. Giải đáp các câu hỏi phản biện trọng tâm của Team Lead (Phần 2)

**Bảng 6. Các câu hỏi phản biện khó cho Phần 2 và phương án trả lời thuyết phục**

| # | Câu hỏi phản biện của Team Lead | Phương án trả lời chắc chắn & khả thi |
|---|---|---|
| **1** | *Công ty chưa có sẵn Data Mart chung, giờ mỗi dịch vụ tự viết 5 câu SQL đọc thẳng bảng thô thì khi có 20 dịch vụ có bị khó bảo trì không?* | **Không bị rối vì có 3 lớp kỷ luật:** (1) Mỗi dịch vụ đóng gói độc lập trong thư mục riêng và bắt buộc tuân thủ **Logical Output Contract** — thay đổi ở dịch vụ này không bao giờ làm vỡ dịch vụ khác; (2) Khâu sinh nháp SQL & chuẩn hóa bảng nguồn được **Task 4 (OpenMetadata + `ERD.md`)** gánh ~80% công sức; (3) Sau này nếu DE xây Data Mart vật lý cho dịch vụ nào, chỉ cần trỏ lại `FROM` trong file SQL của dịch vụ đó, toàn bộ Core Engine & Superset giữ nguyên. |
| **2** | *Đã dùng Langfuse để theo dõi Agent rồi, sao còn phải làm thêm Lớp 2 Monitor trên Superset cho thừa?* | Hai công cụ giải quyết **2 bài toán hoàn toàn khác nhau, 0% trùng lặp**: **Langfuse** dành độc quyền cho *AI Engineer* theo dõi kỹ thuật AI (trace từng node, latency SQL/LLM, Fact-Check retry, chi phí token, eval); **Superset Lớp 2** dành độc quyền cho *Lãnh đạo/PO/Ops* xem **sức khỏe kinh doanh & lịch sử cảnh báo ngang toàn bộ 10–20 dịch vụ** trên công cụ BI quen thuộc của VNPAY. Hệ thống **không** sao chép bất kỳ chỉ số AI kỹ thuật nào sang Superset. |
| **3** | *Đưa số liệu doanh thu GMV của VNPAY vào Langfuse có vi phạm bảo mật dữ liệu nội bộ không?* | **An toàn 100%** vì Langfuse có phiên bản mã nguồn mở hỗ trợ triển khai **Self-hosted hoàn toàn trên hạ tầng nội bộ (On-premise / Private VPC) của VNPAY**, tương tự cách VNPAY tự vận hành Trino và Superset. Ngoài ra, hệ thống chỉ đẩy số tổng hợp (`Fact JSON`), tuyệt đối không chứa PII khách hàng (SĐT, họ tên). |
| **4** | *Nói "0 dòng sửa code lõi", vậy nếu dịch vụ thứ 5 (VD: Vé máy bay) có 1 loại biểu đồ hoặc cảnh báo hoàn toàn mới chưa từng có ở Taxi/Phim thì sao?* | Với **80% chỉ số cốt lõi** (doanh thu, phễu, kênh Bank, đối tác, voucher), dịch vụ mới chạy ngay 0 sửa code. Với **20% đặc thù riêng** (VD: tỷ lệ trễ chuyến bay hay tỷ lệ hoàn đổi vé), hệ thống xử lý qua **2 cửa mở không cần sửa code lõi**: (1) Nhét thẳng vào `s3_anomalies.sql` theo Output Contract của Section 3 để tự hiện lên bảng Cảnh báo; và (2) Khai báo thành **Custom Section** trong `service_config.yaml` (cơ chế đã chốt ở Phần 1). |
| **5** | *Tại sao chọn LangGraph thay vì viết một script Python tuyến tính chạy theo Cron đơn giản?* | Ở Phần 2 (báo cáo Daily), LangGraph đã có lợi thế rõ ở việc quản lý **vòng lặp có điều kiện** (`Data Readiness → SQL → LLM → Fact-Check Retry → Fallback`) và tự động bắn trace có cấu trúc sang Langfuse. Quan trọng hơn, dùng chung 1 khung **LangGraph** giúp ta **tái sử dụng thẳng sang Phần 3 (Chatbot A2A)** — nơi bắt buộc cần quản lý trạng thái hội thoại nhiều lượt (`checkpointer`), tạm dừng hỏi lại user (`input-required`) và điều phối gọi Sub-agent. |
| **6** | *Trên Superset Lớp 1 dùng chung 1 template cho cả Taxi và Vé Phim, vậy lúc lọc sang Vé Phim thì đơn vị ("cuốc" vs "đơn vé") hay tên hãng xe/cụm rạp có bị lẫn không?* | **Không bị lẫn.** Các bảng tổng hợp chuẩn (`agent_daily_metrics_unified`) lưu rõ `service_id`, `dim_name` và nhãn hiển thị theo từng dịch vụ (`step_name`, `drop_reason`, `hotspot`). Khi người dùng chọn bộ lọc `service_id = 'film'`, toàn bộ KPI, các bước phễu (`PRE_ORDER → issued`), bảng đối tác (`CGV, Lotte...`) và bảng cảnh báo tự động chuyển sang ngữ cảnh Vé Phim — đúng như bản mẫu trực quan đang trình bày. |
