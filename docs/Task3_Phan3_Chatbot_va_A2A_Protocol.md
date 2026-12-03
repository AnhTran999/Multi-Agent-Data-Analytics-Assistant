# TASK 3 — PHẦN 3: THIẾT KẾ CHATBOT HỎI ĐÁP DỊCH VỤ & GIAO THỨC A2A PROTOCOL

**Phạm vi:** Tài liệu thiết kế kiến trúc mức cao (*High-Level Architecture*) cho **Thẻ con 3 của Task 3** — xây dựng **Chatbot hỏi đáp dịch vụ VNPAY** sử dụng **A2A Protocol (Agent-to-Agent)** làm chuẩn giao tiếp Input/Output mặc định, tái sử dụng chung bộ stack **LangGraph + Langfuse (Self-hosted)** từ Phần 2, nối liền mạch với **Phần 1** (5 Section chuẩn, Fact-Check Guardrail, Custom Section Cấp độ 2) và mở cửa cắm trực tiếp **AI Skill Text-to-SQL của Task 4**.  
*Ghi chú: Toàn bộ thiết kế đồng bộ trực tiếp với [Phần 1 (Quy chuẩn 5 Section & Tùy chỉnh)](file:///f:/HA/task%201/Task3/Task3_Phan1_BaoCao_EDA_va_TuyChinh_Section.md) và [Phần 2 (Scale Đa dịch vụ & Superset)](file:///f:/HA/task%201/Task3/Task3_Phan2_Scale_DaDichVu_va_Superset.md), minh họa xuyên suốt trên hai dịch vụ thật tại VNPAY là **VnTaxi** và **Vé Phim** (ngày báo cáo `29/11/2026`).*

---

## Tóm tắt điều hành (Executive Summary)

Báo cáo Daily 8h sáng (Phần 1–2) giúp đội ngũ Vận hành, PO và Lãnh đạo nắm nhanh bức tranh sức khỏe dịch vụ trong 1 phút. Tuy nhiên, ngay sau khi đọc báo cáo, người dùng luôn phát sinh nhu cầu **hỏi đáp tương tác (follow-up)**: hỏi sâu vào nguyên nhân tụt đơn, đào xuống lát cắt mới ngoài báo cáo sáng (quận/huyện, hình thức thanh toán, khung giờ lẻ), hoặc yêu cầu tạo thêm một Custom Section mới ngay trong khung chat.

Để giải quyết trọn vẹn yêu cầu *"phục vụ như một chatbot sử dụng A2A protocol như mặc định cho input/output"* mà vẫn đảm bảo **nhanh, đúng số 100%, an toàn bảo mật và dễ mở rộng Multi-Agent**, Phần 3 chốt **3 trụ cột thiết kế**:

1. **Chuẩn hóa Input/Output bằng A2A Protocol & Phân tách hộp đen 3 tầng (`A2A` — `Agent Skill` — `MCP/Tool`):**
   - Mọi tương tác vào/ra Chatbot tuân thủ chuẩn **A2A (HTTP + JSON-RPC 2.0 + SSE Streaming)** với đầy đủ `Agent Card`, vòng đời `Task` (`submitted → working → input-required | completed | rejected | failed`), phân biệt rõ `contextId` vs `taskId`, và bảo mật RBAC xác thực qua **HTTP Auth Header** (tuyệt đối không tin quyền gửi trong payload).
   - Áp dụng nguyên tắc đóng gói 3 tầng: **A2A** (kết nối ngang giữa các Agent qua `Agent Card`), **Agent Skill** (bộ não nghiệp vụ & quy trình `SKILL.md` + lazy-loading `OpenMetadata`/`ERD.md`/`Verified SQL` nằm trong Specialist), và **MCP / Tool** (lớp thực thi Read-Only chạm vào DB ở tầng đáy).
2. **Tách bạch Thế giới Offline (Admin Onboarding) vs Online (1 Host Orchestrator + 2 Specialist Sub-agents):**
   - Toàn bộ khâu chuẩn hóa Excel Data Dictionary sang `OpenMetadata`/`ERD.md`/`Service Pack` (vai trò #1 của Task 4) nằm ở **luồng Offline của Dev/DA** — không trộn vào luồng chat người dùng.
   - Ở **luồng Online**, **Host Agent** chạy trên **LangGraph** (có `Checkpointer` & `interrupt()`) đọc `Agent Card` để điều phối **3 nhánh thông minh** qua **2 Specialist Sub-agents**:
     - **Nhánh 1 — Fast-Path (~80% câu hỏi buổi sáng):** Qua **Sub-agent 1** đọc thẳng `Fact JSON` & 2 bảng chuẩn hóa (`agent_daily_metrics_unified`, `agent_alert_logs`) bằng `message/send` → trả lời trong **1–2 giây**, 0 tải Trino, khớp **100%** báo cáo sáng.
     - **Nhánh 2 — Deep-Dive Ad-hoc (~20% câu hỏi điều tra sâu):** Ủy quyền qua A2A **`message/stream` (SSE)** sang **Sub-agent 2** (tích hợp **AI Skill Text-to-SQL của Task 4**) → cập nhật tiến độ trực tiếp từng bước, ép `LIMIT 50` và chạy **Fact-Check Guardrail** trước khi trả kết quả kèm câu SQL kiểm chứng.
     - **Nhánh 3 — Report Action & Custom Section:** Đổi cấu hình báo cáo (`max_sections`, ngày cũ) hoặc tạo **Custom Section Cấp độ 2** tận dụng trạng thái **`input-required`** để hiển thị Preview chờ user duyệt 1 lần.
3. **Phòng thủ chặt 5 Edge-cases & Nhược điểm thực tế của MCP/Skill:** Xử lý triệt để hỏi mơ hồ đa lượt (`input-required`), hỏi cột không tồn tại trong DB (*Anti-Hallucination*), phân quyền dịch vụ (`RBAC → rejected`), ranh giới dữ liệu `T-1` vs `T-0`, chống phình Token (*Context Bloat*) và chống định tuyến nhầm Skill (*Skill Routing Error*, nối thẳng sang bộ đánh giá **Phần 4**).

---

## Phần 1. Chuẩn A2A Protocol & Ranh giới 3 tầng (`A2A` — `Skill` — `MCP/Tool`)

### 1.1. Bốn khái niệm cốt lõi của A2A Protocol trong Chatbot VNPAY

**A2A (Agent-to-Agent Protocol)** là chuẩn giao tiếp mở trên nền **HTTP + JSON-RPC 2.0** (hỗ trợ cả gọi đồng bộ `message/send` và luồng sự kiện thời gian thực `message/stream` qua SSE), giúp các AI Agent phát hiện và giao việc cho nhau bất kể bên trong mỗi Agent được viết bằng framework nào.

Trong thiết kế Chatbot dịch vụ VNPAY, 4 thành phần chuẩn của A2A được áp dụng trực tiếp như sau:

1. **Agent Card (`/.well-known/agent-card.json`**, *tương thích ngược `/.well-known/agent.json`*):
   - Là "danh thiếp điện tử" công bố định danh Agent, URL endpoint, cơ chế xác thực (`securitySchemes` — Bearer JWT/SSO nội bộ), năng lực kỹ thuật (`capabilities.streaming: true`), và danh sách `skills` nghiệp vụ mà Agent đảm nhiệm (kèm mô tả **khi nào DÙNG / KHÔNG DÙNG** để Orchestrator định tuyến chính xác).
2. **Task Lifecycle & Quản lý ngữ cảnh (`contextId` vs `taskId`):**
   - Mọi yêu cầu được theo dõi như một `Task` đi qua các trạng thái chuẩn:
     - `submitted` → `working` → `completed` *(trả lời xong đầy đủ)*.
     - **`input-required`** *(điểm ăn tiền cho UX đa lượt)*: Khi user hỏi thiếu thông tin *(VD: "Hôm qua giảm bao nhiêu %?" mà chưa nói VnTaxi hay Vé Phim)* hoặc cần người dùng xác nhận duyệt Preview khi tạo **Custom Section Cấp độ 2**, LangGraph gọi `interrupt()` và A2A tạm dừng ở trạng thái `input-required` để hỏi lại mà giữ nguyên toàn bộ ngữ cảnh.
     - **`rejected`** *(tách bạch với `failed`)*: Dùng khi Agent từ chối hợp lệ theo chính sách bảo mật/phân quyền (VD: nhân viên chỉ có quyền Vé Phim nhưng hỏi doanh thu VnTaxi) — giúp hệ thống giám sát **Langfuse (Phần 4)** không đếm nhầm việc chặn quyền thành lỗi hệ thống.
     - **`failed` / `canceled`**: Dành riêng cho lỗi kỹ thuật thực sự (Trino timeout, LLM lỗi sau khi retry) hoặc người dùng chủ động hủy.
   - **Phân biệt rõ `contextId` và `taskId` trong hội thoại đa lượt:**
     - `contextId` đại diện cho **toàn bộ phiên trò chuyện** (ánh xạ 1–1 với `thread_id` trong LangGraph Checkpointer — lưu lịch sử dịch vụ/ngày đang trao đổi).
     - `taskId` đại diện cho **một nhiệm vụ cụ thể** trong phiên đó:
       - Khi Task đang ở trạng thái `input-required`, lượt bổ sung của user gửi kèm **cùng `taskId` và `contextId`** để resume đúng điểm `interrupt()`.
       - Khi Task trước đã `completed` *(VD: vừa hỏi VnTaxi ngày 29/11)* và user hỏi nối tiếp *(VD: "Thế riêng hãng EMDDI thì sao?")*, hệ thống mở một **`taskId` mới trong cùng `contextId`** để tự động kế thừa ngữ cảnh `service=vntaxi, date=2026-11-29` mà không phải hỏi lại.
3. **Message & Parts (Input chuẩn — Tách biệt dữ liệu nghiệp vụ và xác thực):**
   - Input gửi vào Agent gồm `TextPart` (câu hỏi tiếng Việt) và tùy chọn `DataPart` (tham số ngữ cảnh không nhạy cảm như `service_id`, `date_range`, `report_action`).
   - **Nguyên tắc bảo mật bắt buộc:** Tuyệt đối **không** đặt `user_role` hay `allowed_services` trong `DataPart` (tránh nguy cơ client giả mạo payload). Toàn bộ thông tin danh tính được gửi qua **HTTP Header (`Authorization: Bearer <JWT>`)**, tầng Server xác thực chữ ký token để suy ra `allowed_services` rồi tiêm ngầm vào ngữ cảnh thực thi (`RunnableConfig`) của LangGraph.
4. **Artifacts (Output chuẩn có cấu trúc):**
   - Kết quả trả về đóng gói thành `Artifact` gồm nhiều Parts để cả **giao diện người dùng (Web/Chat UI)** lẫn **Agent cấp trên (VNPAY Super-Assistant)** đều đọc được sạch sẽ:
     - `TextPart`: Câu trả lời tiếng Việt đã đi qua **Fact-Check Guardrail**.
     - `DataPart`: Bảng số liệu JSON, cấu hình biểu đồ gợi ý, đường dẫn mở thẳng **Apache Superset** đúng dịch vụ/ngày, thẻ nguồn dữ liệu (`source: "daily_fact" | "adhoc_sql"`), và câu `executed_sql` để kiểm chứng (với Nhánh 2).

### 1.2. Ranh giới đóng gói 3 tầng (`A2A` — `Agent Skill` — `MCP/Tool`) & Đối chiếu A2A vs MCP

Để tránh nhầm lẫn phổ biến giữa **A2A**, **Agent Skill** và **MCP**, hệ thống chốt nguyên tắc **Đóng gói hộp đen 3 tầng (Encapsulation)** trong **Bảng 1**.

**Bảng 1. Phân định ranh giới tầm nhìn 3 tầng kiến trúc (`A2A` — `Agent Skill` — `MCP / Tool`)**

| Tầng kiến trúc | Chiều kết nối & Phạm vi tầm nhìn | Vai trò cốt lõi trong hệ thống VNPAY | Ai nhìn thấy tầng này? |
|---|---|---|---|
| **Tầng 1: A2A Protocol** *(Cổng giao tiếp Agent)* | **Chiều ngang: Agent ↔ Agent** (và Client ↔ Host Agent) | Chuẩn hóa việc phát hiện năng lực (`Agent Card`), giao việc, streaming tiến độ (`SSE`), tạm dừng hỏi lại (`input-required`) và trả `Artifact` giữa **Host Chatbot** và các **Specialist Sub-agents**. | **Host Agent** & các hệ thống bên ngoài (CHỈ đọc `Agent Card`, hoàn toàn không biết bên trong Sub-agent dùng Skill hay MCP gì). |
| **Tầng 2: Agent Skill** *(Phần hồn của Task 4)* | **Nội bộ bên trong Specialist Sub-agent** | Đóng gói tri thức nghiệp vụ & quy trình bắt buộc (**SOP**): `SKILL.md` + cơ chế **Lazy-loading** mở đúng ngăn kéo tài liệu dịch vụ (`OpenMetadata` + `ERD_<service>.md` + `Verified SQL`) để dẫn đường cho Sub-agent viết SQL đúng luật nghiệp vụ và gọi đúng thứ tự tool. | **Chỉ Specialist Sub-agent** (Sub-agent 2: Text-to-SQL Analyst) đọc và thực thi. |
| **Tầng 3: MCP / Tool** *(Lớp thực thi ở đáy)* | **Chiều dọc: Agent ↔ DB / Dữ liệu** | Cung cấp các hàm kỹ thuật đã khóa quyền **Read-Only** (`check_schema`, `dry_run_trino`, `run_read_only_sql LIMIT 50`) để chạm vào Trino / OpenMetadata. | **Chỉ Specialist Sub-agent** được gọi theo đúng quy trình mà `SKILL.md` quy định (không lộ ra Host Agent). |

> [!IMPORTANT]
> **Vì sao có DB MCP Server rồi vẫn BẮT BUỘC phải có Task 4 (`OpenMetadata` + `ERD.md` + `SKILL.md`)?**  
> **MCP chỉ là "tay chân kỹ thuật"** giúp Agent kết nối và chạy lệnh trên Trino, còn schema bảng vật lý hoàn toàn **không chứa luật nghiệp vụ ẩn của VNPAY**: `createdAt` của VnTaxi là giờ UTC phải `+7h`, đơn thành công phải tách riêng hãng `GSM`, `serviceType = 1` là Bike cần lọc bỏ, Vé Phim V2 phải đồng thời `STATUS='payment'` **và** `ISSUE_STATUS='issued'`, hay `session_trackings` không được `INNER JOIN` với `trips`. Toàn bộ tri thức nghiệp vụ sống còn này nằm ở **Tầng 2 (Task 4 — Agent Skill & Knowledge Pack)** để dẫn đường cho Agent gọi đúng **Tầng 3 (MCP/Tool)**.

#### Chốt phương án triển khai Tầng 3 (Lớp thực thi DB & OpenMetadata ở đáy)
Toàn bộ kiến trúc **Phần 3 (Chatbot A2A)**, **Phần 4 (Evaluation)** và phần lõi **Task 4 (`OpenMetadata` + `ERD.md` + `Verified SQL` + `SKILL.md`)** đều **giữ nguyên 100%** — chỉ khác đúng lớp "ổ cắm" ở tầng đáy:

- **✅ Chốt triển khai Phase 1 MVP / Probation PoC — Phương án 2 (`SKILL.md` + Tool Python thuần cố định trong Sub-agent):** Không cần dựng MCP Server ở giai đoạn đầu; `SKILL.md` dẫn đường cho Sub-agent 2 gọi đúng **4 hàm Python Read-Only cố định** (`search_openmetadata`, `check_schema`, `dry_run_sql`, `run_read_only_sql LIMIT 50`) đặt ngay trong Sub-agent — gọi trực tiếp REST API của **OpenMetadata (Docker `localhost:8585/api/v1/...`)** và **Mock DB / Trino** qua Pydantic Schema, Connection Pool dùng chung trong RAM và `allowed_services` do Server tiêm ngầm qua `RunnableConfig`.
- **Lộ trình nâng cấp Phase 2 Production — Phương án 1 (`SKILL.md` + MCP Server):** Khi mở rộng dùng chung cho nhiều Agent toàn VNPAY, chỉ cần bóc đúng 4 hàm `@tool` trên sang `@mcp.tool()` trong **MCP Server dùng chung** (`trino-mcp`, `openmetadata-mcp`) theo cơ chế **1-đổi-1** mà không sửa phần lõi.
- *Lưu ý loại trừ:* Phương án **Skill kèm chạy CLI/Bash/Terminal thực thi script Python** (phổ biến trên Coding Agent máy cá nhân) **không được ưu tiên đề xuất** cho Chatbot đa người dùng trên server do rủi ro bảo mật (*Prompt/Command Injection*) và khó cách ly quyền/kết nối song song.

---

## Phần 2. Kiến trúc Chatbot High-Level (Tách Offline Onboarding vs Online Multi-Agent)

### 2.1. Tách rạch ròi 2 thế giới: Offline Onboarding vs Online Chatbot (1 Host + 2 Sub-agents)

Một nguyên tắc thiết kế cốt lõi là **không trộn luồng Admin Onboarding vào luồng Chatbot của người dùng cuối**:
- **Thế giới 1 — Offline / Admin Onboarding (Vai trò #1 của Task 4 — Dev/DA chạy 1 lần khi thêm dịch vụ mới):** Chuyển đổi Excel Data Dictionary + SQL mẫu thành 2 kho chuẩn hóa đã qua DA/PO duyệt: (1) **`Service Pack`** (`service_config.yaml` + 5 SQL chuẩn cho báo cáo 6h sáng) và (2) **`Knowledge Pack`** (`OpenMetadata` + `ERD_<service>.md` + `Verified SQL`).
- **Thế giới 2 — Online / Runtime Chatbot (Phục vụ người dùng hằng ngày qua A2A):** Gồm **1 Host Agent** và **2 Specialist Sub-agents** đều phục vụ trực tiếp câu hỏi nghiệp vụ của người dùng:
  1. **Host Agent (`Service Chatbot Orchestrator`):** Cổng A2A Server chính; xác thực Bearer Token & nạp RBAC (`allowed_services`); quản lý phiên đa lượt (`LangGraph Checkpointer` + `interrupt()`); đọc `Agent Card` của 2 Sub-agent để định tuyến và hợp nhất kết quả.
  2. **Sub-agent 1 (`Report & Fast-Path Agent`):** Chuyên gia Báo cáo EDA chuẩn — chỉ đọc **Fact JSON** & **2 bảng tổng hợp đã tính lúc 6h sáng** (`agent_daily_metrics_unified`, `agent_alert_logs`) và phục vụ thao tác cấu hình báo cáo (`max_sections`, xem lại ngày cũ).
  3. **Sub-agent 2 (`Text-to-SQL Analyst Agent` — Vai trò #2 của Task 4):** Chuyên gia Điều tra sâu (Ad-hoc) & Tạo Custom Section Cấp độ 2 — sở hữu **Agent Skill (`SKILL.md` + Lazy-loading `Knowledge Pack`)**, lớp Tool/MCP ở đáy (`check_schema`, `dry_run_trino`, `run_read_only_sql LIMIT 50`) và **Fact-Check Guardrail** đối chiếu bảng kết quả Trino.

```mermaid
flowchart TB
    subgraph OFF["THẾ GIỚI 1: OFFLINE / ADMIN ONBOARDING (Dev & DA chạy 1 lần khi thêm dịch vụ mới)"]
        X["Excel Data Dictionary + SQL mẫu"] --> OB["Task 4: Onboarding Pipeline<br/>Chuẩn hóa tài liệu & Sinh nháp"]
        OB -->|"DA/PO duyệt 1 lần"| SP["Service Pack (YAML + 5 SQL)<br/>→ Chạy 6h sáng ghi 2 bảng Unified"]
        OB -->|"DA/PO duyệt 1 lần"| KP["Knowledge Pack theo dịch vụ<br/>(OpenMetadata + ERD.md + Verified SQL)"]
    end

    subgraph ON["THẾ GIỚI 2: ONLINE / RUNTIME CHATBOT (LangGraph + A2A Server + Langfuse)"]
        U["User / Web UI / VNPAY Super-Assistant"] -->|"A2A (HTTP + Bearer JWT Header)"| AUTH["Auth & RBAC Middleware<br/>Verify JWT → Nạp allowed_services<br/>(Sai quyền → A2A rejected)"]
        AUTH --> HOST["Host Agent: Service Chatbot Orchestrator<br/>• LangGraph Checkpointer (contextId / taskId)<br/>• interrupt() ↔ A2A input-required<br/>• Router đọc Agent Card (Positive/Negative Triggers)"]

        HOST -->|"Nhánh 1: A2A message/send (1-2s)<br/>80% câu hỏi trong 5 Section (≤ T-1)"| SA1["Sub-agent 1: Report & Fast-Path Agent<br/>• Đọc Fact JSON & 2 bảng Unified<br/>• Report Action (đổi Top N, xem ngày cũ)<br/>• Fact-Check Guardrail"]
        SA1 -. "Thiếu lát cắt (insufficient_data)<br/>→ Escalate sang Nhánh 2" .-> SA2

        HOST -->|"Nhánh 2 & 3: A2A message/stream SSE (5-15s)<br/>20% câu hỏi sâu / T-0 / Custom Section Cấp 2"| SA2["Sub-agent 2: Text-to-SQL Analyst Agent<br/>• Agent Skill (SKILL.md + Lazy-load Knowledge)<br/>• Custom Section Preview (→ input-required)<br/>• Fact-Check Guardrail (TextPart vs Trino DataPart)"]

        SA2 -->|"Gọi theo SOP của SKILL.md"| TOOLS["Tầng đáy (Chốt PA2 Phase 1): Python @tool cố định<br/>(search_openmetadata · check_schema · dry_run · run_read_only_sql LIMIT 50)<br/>[Phase 2 nâng 1-đổi-1 lên MCP Server]"]
        TOOLS --> TRINO[("OpenMetadata REST API + Mock DB / Trino")]

        HOST -. "Mở rộng tương lai qua A2A<br/>(Cắm ngang không sửa kiến trúc)" .-> EXT["Sub-agent mở rộng:<br/>Marketing Campaign Agent (Task 1-2)<br/>Risk / Fraud Agent"]
    end

    SP -.->|"Cấp số liệu đã chốt 6h sáng"| SA1
    KP -.->|"Lazy-load đúng ngăn kéo dịch vụ"| SA2
    HOST -. "Langfuse CallbackHandler<br/>(Trace end-to-end, Latency, Routing, Cost)" .-> LF["Langfuse (Self-hosted nội bộ VNPAY)"]
```

*Ghi chú triển khai thực dụng (Tránh Over-engineering):* Giao tiếp cổng ngoài của Chatbot bắt buộc chuẩn **A2A Server**. Đối với giao tiếp A2A nội bộ giữa Host và 2 Sub-agents, cả 2 đều tuân thủ đúng hợp đồng `Agent Card` + JSON-RPC/SSE chuẩn: **Phase 1 MVP** có thể đóng gói deploy gọn trên cùng cụm dịch vụ (internal loopback A2A) để giảm độ trễ mạng và dễ debug; **Phase 2** tách thành microservice độc lập hoặc cắm thêm **Marketing Campaign Agent (Task 1–2)**, **Risk Agent** mà **không cần sửa logic điều phối**.

### 2.2. Ba nhánh xử lý thông minh & Luật định tuyến (`T-1` vs `T-0`, Escalation, SSE Streaming)

**Bảng 2. Đặc tả 3 nhánh điều phối cốt lõi của Chatbot VNPAY**

| Nhánh xử lý | Tỷ trọng & Tác nhân xử lý | Phương thức A2A & Độ trễ mục tiêu | Phạm vi câu hỏi & Luật kiểm soát bắt buộc |
|---|---|---|---|
| **Nhánh 1: Fast-Path** *(Báo cáo & KPI chuẩn)* | **~80%** câu hỏi buổi sáng<br>→ **Sub-agent 1** | `message/send` *(đồng bộ)*<br>**1 – 2 giây** | • Câu hỏi về ngày đã chốt (`<= T-1`) nằm trong 5 Section chuẩn (GMV, đơn, phễu, cảnh báo, kênh Bank, top Đối tác, Voucher).<br>• **0 tốn tải Trino**, số liệu **khớp 100%** báo cáo 8h sáng.<br>• **Fallback Escalation:** Nếu tra Fact JSON/2 bảng Unified thấy thiếu lát cắt → phát tín hiệu `insufficient_data` tự động chuyển tiếp sang Nhánh 2, tuyệt đối không đoán bừa. |
| **Nhánh 2: Deep-Dive Ad-hoc** *(Điều tra sâu ngoài báo cáo)* | **~20%** câu hỏi điều tra sâu<br>→ **Sub-agent 2** *(Skill Task 4)* | `message/stream` *(SSE Streaming)*<br>**5 – 15 giây** | • Câu hỏi có bộ lọc hạt mịn mới *(quận/huyện, khung giờ lẻ, tổ hợp chéo `paymentMethod × partner`, mã voucher cụ thể ngoài Top N)* hoặc số liệu trong ngày **`T-0` (intraday)**.<br>• **Luật `T-1` vs `T-0`:** Tuyệt đối không lấy số `T-1` trả lời cho câu hỏi `T-0`; nếu truy vấn `T-0` thành công phải gắn nhãn *"Số liệu tạm tính trong ngày, chưa chốt EOD"* (hoặc báo rõ độ trễ ETL nếu bảng nguồn chỉ đồng bộ theo ngày).<br>• Bắn `TaskStatusUpdateEvent` theo từng bước của Skill để UX mượt mà, ép `LIMIT 50` và chạy Fact-Check trên bảng Trino trả về. |
| **Nhánh 3: Report Action & Custom Section** *(Nối Phần 1)* | Thao tác cấu hình & tạo góc nhìn mới<br>→ **Sub-agent 1** / **Sub-agent 2** | `message/send` hoặc `message/stream` + **`input-required`** | • Đổi số lượng Section hiển thị (`max_sections = 3` / `5`), xem lại báo cáo ngày cũ (Sub-agent 1).<br>• Tạo **Custom Section Cấp độ 2** bằng tiếng Việt (Sub-agent 2): `check_schema` → sinh SQL Read-Only + `dry_run` → trả bản Xem trước ở trạng thái **`input-required`** chờ user bấm duyệt → lưu cố định (*Compile-Once, Run-Many*). |

### 2.3. Phòng thủ 2 nhược điểm thực tế của MCP & Agent Skill

1. **Chống phình Token (*Context Bloat*) khi mở rộng đa dịch vụ:**
   - Nhờ tách Specialist Sub-agent qua A2A, mỗi Sub-agent chỉ nối đúng 1–2 nguồn (3–4 tool gọn, tốn ~400–500 token định nghĩa tool) nên không bị phình ngữ cảnh ở Phase 1.
   - Bên trong Sub-agent 2, **Agent Skill áp dụng Context Engineering / Lazy-loading**: hỏi dịch vụ `vntaxi` thì chỉ nạp duy nhất thư mục `knowledge/vntaxi/` (`OpenMetadata` + `ERD_vntaxi.md` + `Verified_SQL_vntaxi.sql`), hoàn toàn không nhồi tài liệu Vé Phim hay Vé máy bay vào prompt.
   - *Lộ trình nâng cấp Phase sau:* Khi hệ sinh thái VNPAY mở rộng vượt mốc **50+ tools**, áp dụng cơ chế **Deferred Tool Loading / Tool Search** (Agent chỉ đọc mục lục tên tool rút gọn trước, cần tool nào mới tải JSON Schema chi tiết).
2. **Chống chọn nhầm Agent / Skill (*Skill Routing Error*):**
   - Mọi `skill` khai báo trên **Agent Card** (tầng Host) và mỗi quy trình trong **`SKILL.md`** (tầng Specialist) bắt buộc quy định tường minh **Positive Triggers (Khi nào DÙNG)** và **Negative Triggers (Khi nào KHÔNG DÙNG)**.
   - Giữ số lượng Skill trên mỗi Specialist ít và tách bạch ranh giới; đồng thời đưa chỉ số **`Routing Accuracy`** (tỷ lệ định tuyến đúng giữa Nhánh 1, Nhánh 2, Nhánh 3, `input-required`, `rejected`) vào bộ **Golden Test Set trên Langfuse ở Phần 4 (Evaluation)**.

### 2.4. Fact-Check Guardrail & Truy vết Langfuse xuyên suốt

- **Fact-Check Guardrail 2 lớp:**
  - *Nhánh 1:* Đối chiếu 100% con số trong `TextPart` với `Fact JSON` (cơ chế đã khóa từ Phần 1).
  - *Nhánh 2 (Ad-hoc SQL):* Tầng thực thi SQL ép cứng `LIMIT 50` để bảng kết quả gọn sạch; ngay trước khi đóng gói A2A Artifact, **Fact-Check Guardrail** trích toàn bộ con số trong `TextPart` đối chiếu với `DataPart` (bảng kết quả Trino trả về, sai số làm tròn hiển thị ±0,1). Nếu lệch số → yêu cầu LLM viết lại tối đa 2 lần; lần 3 vẫn lỗi → Fallback trả nguyên bảng `DataPart` + tóm tắt khung cố định (0% bịa số) và gắn cờ `FALLBACK` lên Langfuse.
- **Giám sát kỹ thuật trên Langfuse (Self-hosted):** Mọi request đi qua Host và Sub-agents được gắn chung mã `contextId`, `taskId`, `service_id`, `route_branch` để AI Engineer đo riêng độ trễ P50/P95 của Fast-Path (< 2s) vs Deep-Dive (< 15s), tỷ lệ `Routing Accuracy`, tỷ lệ `Fact-Check Retry/Fallback` và chi phí token theo từng dịch vụ.

---

## Phần 3. Năm tình huống vận hành chuẩn & Edge-Cases bắt buộc

**Bảng 3. Đặc tả chi tiết 5 tình huống trọng tâm (Cases & Edge-Cases) của Chatbot A2A**

| Case | Kịch bản người dùng (Ví dụ thật VNPAY) | Nhánh & Cơ chế LangGraph / A2A | Trạng thái A2A & Kết quả đầu ra |
|---|---|---|---|
| **Case 1**<br>*Hỏi nhanh 1 lượt* | *"Tại sao hôm qua VnTaxi giảm 15%?"* | **Nhánh 1 (Fast-Path)** — `message/send`<br>Host verify RBAC (`vntaxi` OK) → gọi **Sub-agent 1** đọc `Fact JSON` & `agent_alert_logs` ngày `29/11` → Fact-Check Guardrail. | **`completed`** *(1–2s)*<br>• `TextPart`: Nhu cầu mở app vẫn `+7,0%`, nhưng `noDriverFound` vọt `14,8%` và tài xế hủy `8,9%` tại **EMDDI** & **Agribank** (17h–20h).<br>• `DataPart`: Bảng số + `source: "daily_fact"` + link mở thẳng Superset. |
| **Case 2**<br>*Điều tra sâu ngoài báo cáo* | *"So sánh tỷ lệ hủy chuyến tiền mặt vs online của hãng EMDDI riêng quận Cầu Giấy tối qua?"* | **Nhánh 2 (Deep-Dive A2A → Task 4 Skill)** — `message/stream` (SSE)<br>Host đẩy sang **Sub-agent 2** → SSE bắn tiến độ: *(1) Nạp Skill & lazy-load `vntaxi`* → *(2) `check_schema`* → *(3) Sinh SQL đúng `+7h` & `serviceType != 1`, chạy `dry_run_trino`* → *(4) `run_read_only_sql LIMIT 50`* → *(5) Fact-Check*. | `working` (SSE progress) → **`completed`** *(6–12s)*<br>• `TextPart`: So sánh tỷ lệ hủy tiền mặt vs online của EMDDI tại Cầu Giấy.<br>• `DataPart`: Bảng kết quả JSON + **`executed_sql` kiểm chứng** + `source: "adhoc_sql"`. |
| **Case 3**<br>*Hỏi mơ hồ / Đa lượt & Kế thừa ngữ cảnh* | **3a (Mơ hồ):** *"Hôm qua doanh thu giảm bao nhiêu %?"* *(không nêu dịch vụ)*<br>**3b (Nối tiếp):** Sau khi xong Case 1, hỏi tiếp *"Thế riêng hãng EMDDI thì sao?"* | **3a:** LangGraph gọi `interrupt()`, lưu checkpoint theo `(contextId, taskId)` → user trả lời *"Vé Phim"* gửi kèm **cùng `taskId` + `contextId`** để resume.<br>*(Cơ chế tương tự dùng cho bước chờ user bấm duyệt Preview khi tạo Custom Section Cấp độ 2.)*<br>**3b:** Mở **`taskId` mới trong cùng `contextId`**, tự kế thừa `service=vntaxi, date=2026-11-29`. | **3a:** Lượt 1 trả **`input-required`** (*"Bạn muốn hỏi dịch vụ VnTaxi hay Vé Phim?"*) → Lượt 2 resume trả **`completed`**.<br>**3b:** Trả thẳng **`completed`** cho EMDDI mà không phải hỏi lại dịch vụ/ngày. |
| **Case 4**<br>*Hỏi cột DB không tồn tại (Anti-Hallucination)* | *"Độ tuổi và giới tính khách đặt VnTaxi hôm qua thế nào?"* | Host đẩy sang **Sub-agent 2** → Bước 1 của `SKILL.md` chạy `check_schema` đối chiếu với `OpenMetadata` của VnTaxi → phát hiện không có cột ngày sinh/giới tính → dừng ngay trước khi sinh SQL. | **`completed`** *(kèm cờ `data_available: false`)*<br>• `TextPart`: Từ chối minh bạch (*DB VnTaxi chỉ lưu `customerMobileNo_HASH`, không lưu độ tuổi/giới tính*) + gợi ý các chiều sẵn có (*Khách mới vs Quay lại, Kênh Ngân hàng, Hãng xe*). |
| **Case 5**<br>*Phân quyền dịch vụ (RBAC qua A2A Auth)* | Nhân viên chỉ có quyền xem **Vé Phim** (`allowed_services = ["film"]`) nhưng hỏi: *"Doanh thu VnTaxi hôm qua bao nhiêu?"* | Tầng **Auth & RBAC Middleware** giải mã `Authorization: Bearer <JWT>` (tuyệt đối không tin `DataPart`), xác định `vntaxi ∉ allowed_services` → chặn ngay trước khi chạm vào Fact JSON hay gọi Sub-agent. *(Khi hợp lệ và gọi Sub-agent 2, Server tiêm ngầm `allowed_services` đã xác thực để chống lỗi Confused Deputy).* | **`rejected`** *(tách biệt với `failed`)*<br>• Thông báo rõ lý do không đủ quyền truy cập dịch vụ `vntaxi` và liệt kê dịch vụ tài khoản được phép tra cứu (`film`). |

---

## Phần 4. Minh họa Chuẩn A2A Payload (Agent Card & 2 Luồng mẫu)

### 4.1. Agent Card rút gọn của Service Chatbot (`GET /.well-known/agent-card.json`)

```json
{
  "name": "vnpay-service-report-agent",
  "description": "Agent báo cáo sức khỏe EDA và hỏi đáp dữ liệu vận hành các dịch vụ VNPAY (VnTaxi, Vé Phim...).",
  "url": "https://service-agent.internal.vnpay/a2a",
  "version": "1.0.0",
  "capabilities": {
    "streaming": true,
    "pushNotifications": false,
    "stateTransitionHistory": true
  },
  "securitySchemes": {
    "vnpayBearerAuth": {
      "type": "http",
      "scheme": "bearer",
      "bearerFormat": "JWT"
    }
  },
  "security": [{ "vnpayBearerAuth": [] }],
  "skills": [
    {
      "id": "service_eda_qa",
      "name": "Hỏi đáp Báo cáo EDA nhanh (Fast-Path)",
      "description": "DÙNG KHI hỏi KPI tổng quan, phễu, cảnh báo, kênh Ngân hàng, đối tác, voucher của ngày đã chốt (<= T-1). KHÔNG DÙNG cho bộ lọc sâu ngoài 5 Section hoặc số trong ngày T-0."
    },
    {
      "id": "service_deep_dive_sql",
      "name": "Điều tra dữ liệu sâu Ad-hoc (Text-to-SQL Skill)",
      "description": "DÙNG KHI hỏi lát cắt sâu ngoài báo cáo sáng (quận/huyện, khung giờ lẻ, tổ hợp chéo) hoặc dữ liệu T-0. KHÔNG DÙNG cho câu hỏi đã có sẵn trong 5 Section chuẩn."
    },
    {
      "id": "custom_section_builder",
      "name": "Tùy chỉnh & Tạo Custom Section báo cáo",
      "description": "DÙNG KHI người dùng muốn đổi số lượng Section hiển thị hoặc tạo/duyệt Custom Section Cấp độ 2."
    }
  ]
}
```

### 4.2. Payload Mẫu 1 — Hội thoại đa lượt `input-required` (Case 3)

**Lượt 1 — Host Agent tạm dừng hỏi làm rõ (`LangGraph interrupt()` → A2A `input-required`):**
```json
{
  "jsonrpc": "2.0",
  "id": "req-301",
  "result": {
    "id": "task-9921",
    "contextId": "ctx-ops-20261130-01",
    "status": {
      "state": "input-required",
      "message": {
        "role": "agent",
        "parts": [
          {
            "kind": "text",
            "text": "Bạn muốn xem mức tăng giảm doanh thu ngày 29/11 của dịch vụ nào trong quyền truy cập của bạn (VnTaxi hay Vé Phim)?"
          }
        ]
      }
    }
  }
}
```

**Lượt 2 — Client gửi câu trả lời bổ sung kèm CÙNG `taskId` và `contextId` để resume:**
```json
{
  "jsonrpc": "2.0",
  "id": "req-302",
  "method": "message/send",
  "params": {
    "message": {
      "role": "user",
      "contextId": "ctx-ops-20261130-01",
      "taskId": "task-9921",
      "parts": [
        { "kind": "text", "text": "Vé Phim nhé" },
        { "kind": "data", "data": { "service_id": "film" } }
      ]
    }
  }
}
```

### 4.3. Payload Mẫu 2 — Deep-Dive Ad-hoc qua SSE Streaming & Artifact (Case 2)

**Sự kiện tiến độ trung gian (`TaskStatusUpdateEvent` qua `message/stream`):**
```json
{
  "jsonrpc": "2.0",
  "id": "req-205",
  "result": {
    "kind": "status-update",
    "taskId": "task-8840",
    "contextId": "ctx-ops-20261130-02",
    "status": {
      "state": "working",
      "message": {
        "role": "agent",
        "parts": [{ "kind": "text", "text": "Đang sinh SQL (áp dụng +7h, bỏ Bike) & chạy dry-run kiểm thử trên Trino..." }]
      }
    },
    "final": false
  }
}
```

**Sự kiện trả kết quả cuối cùng (`TaskArtifactUpdateEvent` + `completed` sau khi qua Fact-Check Guardrail):**
```json
{
  "jsonrpc": "2.0",
  "id": "req-205",
  "result": {
    "kind": "artifact-update",
    "taskId": "task-8840",
    "contextId": "ctx-ops-20261130-02",
    "artifact": {
      "artifactId": "art-adhoc-emddi-caugiay",
      "parts": [
        {
          "kind": "text",
          "text": "Tối 29/11 (17h–22h) tại quận Cầu Giấy, hãng EMDDI có tỷ lệ hủy chuyến thanh toán tiền mặt đạt 21,4% (118/551 cuốc), cao gấp 1,9 lần so với đơn thanh toán online (11,2% — 94/839 cuốc)."
        },
        {
          "kind": "data",
          "data": {
            "source": "adhoc_sql",
            "service_id": "vntaxi",
            "report_date": "2026-11-29",
            "fact_check_passed": true,
            "rows": [
              { "payment_method": "CASH", "total_trips": 551, "canceled_trips": 118, "cancel_rate_pct": 21.4 },
              { "payment_method": "ONLINE", "total_trips": 839, "canceled_trips": 94, "cancel_rate_pct": 11.2 }
            ],
            "executed_sql": "SELECT paymentMethod AS payment_method, COUNT(*) AS total_trips, ... FROM lakehouse.lh_vntaxi.trips WHERE DATE(createdAt + INTERVAL '7' HOUR) = DATE '2026-11-29' AND COALESCE(serviceType, 0) <> 1 AND companyCode = 'EMDDI' ... LIMIT 50",
            "superset_url": "https://superset.internal.vnpay/superset/dashboard/service-eda/?service_id=vntaxi&date=2026-11-29"
          }
        }
      ]
    }
  }
}
```

---

## Phần 5. Giải đáp các câu hỏi phản biện trọng tâm của Team Lead (Phần 3)

**Bảng 4. Các câu hỏi phản biện khó cho Phần 3 và phương án trả lời thuyết phục**

| # | Câu hỏi phản biện của Team Lead | Phương án trả lời chắc chắn & khả thi |
|---|---|---|
| **1** | *Đã dùng A2A rồi sao còn nhắc tới MCP? Có bị thừa giao thức không?* | **Không thừa mà bổ trợ nhau theo 2 trục vuông góc:** **A2A** là kết nối *chiều ngang* (`Agent ↔ Agent`) để Host Chatbot hoặc VNPAY Super-Assistant giao việc cho các Specialist Agent mà không phụ thuộc code nội bộ; **MCP** là kết nối *chiều dọc* (`Agent ↔ DB/Tool`) để Specialist chạm vào Trino/OpenMetadata một cách an toàn. A2A không thay thế MCP và ngược lại. |
| **2** | *Nếu VNPAY có sẵn Trino MCP Server rồi, sao không cắm thẳng vào Agent luôn mà còn phải làm Task 4 (`OpenMetadata`, `ERD.md`, `SKILL.md`)?* | **Trino MCP chỉ là ống nối kỹ thuật**, gọi `describe_table` chỉ ra tên cột thô chứ hoàn toàn không biết các luật nghiệp vụ ẩn của VNPAY (`+7h` giờ VN ở Taxi, quy tắc hãng `GSM`, lọc bỏ `serviceType = 1` Bike, Vé Phim phải `STATUS='payment' AND ISSUE_STATUS='issued'`, rule voucher mới...). **Task 4 (`Agent Skill + Knowledge Pack`)** chính là bộ não nghiệp vụ dạy Agent viết SQL đúng và gọi đúng thứ tự tool trên MCP. |
| **3** | *Sao phải chia 2 Sub-agent (Fast-Path vs Text-to-SQL), không cho 1 Chatbot sinh SQL trả lời hết cho gọn?* | Nếu mọi câu hỏi buổi sáng đều sinh SQL động sẽ gặp **3 vấn đề chí mạng**: (1) chậm (6–15s thay vì 1–2s), (2) tốn tải Trino và chi phí token gấp nhiều lần, và (3) rủi ro lớn nhất là **số chat ra bị lệch với báo cáo sáng** do LLM viết điều kiện hơi khác. Tách **Fast-Path (80%)** giúp số khớp **100%** báo cáo sáng trong 1–2s; chỉ 20% câu hỏi đào sâu mới gọi **Text-to-SQL**. |
| **4** | *Ở Phase 1 MVP, dựng Host + 2 Sub-agent nói chuyện qua A2A có bị over-engineering và khó debug không?* | Cổng ngoài của Chatbot bắt buộc chuẩn A2A theo yêu cầu bài toán. Với giao tiếp A2A nội bộ giữa Host và 2 Sub-agents, ta giữ nguyên hợp đồng `Agent Card` + JSON-RPC/SSE chuẩn nhưng **Phase 1 MVP** có thể đóng gói chạy gọn trên cùng cụm dịch vụ (internal loopback) kèm trace hợp nhất trên **Langfuse** để debug cực dễ; sang **Phase 2** tách microservice độc lập hoặc cắm thêm **Marketing/Risk Agent** mà không sửa code điều phối. |
| **5** | *Làm sao đảm bảo user không tự sửa payload A2A để xem trộm doanh thu dịch vụ không thuộc quyền quản lý?* | **Tuyệt đối không đọc quyền (`allowed_services`) từ `DataPart` của client.** Quyền chỉ được trích xuất từ **Bearer JWT trên HTTP Header** sau khi Auth Middleware xác thực chữ ký token, sau đó tiêm ngầm vào `RunnableConfig` của LangGraph (và kiểm tra lại một lần nữa ngay trong hàm thực thi SQL ở Sub-agent 2 để chống lỗi *Confused Deputy*). Câu hỏi vượt quyền bị chặn ngay với trạng thái `rejected`. |
| **6** | *Khi mở rộng lên 15–20 dịch vụ và gắn nhiều tool, Chatbot có bị phình token (*Context Bloat*) hoặc định tuyến nhầm Skill không?* | Khống chế bằng **3 cơ chế**: (1) Tách Specialist qua A2A nên mỗi Sub-agent chỉ có 3–4 tool (~400–500 token); (2) Áp dụng **Lazy-loading** trong Skill (chỉ mở đúng ngăn kéo tài liệu của dịch vụ được hỏi) và dự phòng *Deferred Tool Loading* khi vượt 50+ tools; (3) Khai báo rõ **Positive/Negative Triggers** trên Agent Card & `SKILL.md` và đo chỉ số **`Routing Accuracy`** tự động bằng Golden Test Set trên **Langfuse (Phần 4)**. |
| **7** | *10h sáng Ops hỏi tình hình hôm nay (`T-0`), bot có lấy nhầm bảng đã chốt hôm qua (`T-1`) trả lời không?* | **Không.** Router kiểm tra tường minh `date_range` của câu hỏi: chỉ các câu hỏi ngày đã chốt `<= T-1` nằm trong 5 Section mới vào Nhánh 1 (Fast-Path). Câu hỏi số trong ngày `T-0` được đẩy sang Nhánh 2 (kèm nhãn cảnh báo *"Số liệu tạm tính chưa chốt EOD"*) hoặc thông báo rõ độ trễ đồng bộ nếu bảng Lakehouse nguồn chỉ ETL cuối ngày. |

---

> [!NOTE]
> **Chốt môi trường triển khai Phase 1 PoC (sau khi trao đổi với Team Lead):**  
> - Do giai đoạn thử việc chưa truy cập hạ tầng/DB nội bộ thật, toàn bộ luồng chuẩn hóa và Chatbot sẽ được kiểm chứng end-to-end trên **Docker local** gồm **OpenMetadata (`localhost:8585`) + Mock DB (Film & VnTaxi)**.  
> - **Chốt Phương án 2 (`SKILL.md` + Tool Python thuần cố định trong Sub-agent)** gọi thẳng REST API OpenMetadata & Mock DB cho Phase 1 MVP; giữ **Phương án 1 (MCP Server)** làm lộ trình mở rộng 1-đổi-1 cho Phase 2 Production.  
> *(Bước tiếp theo — **Phần 4 (`Task3_Phan4_DanhGia_ChatLuong_Agent.md`)** sẽ thiết kế bộ khung đánh giá chất lượng Agent trên Langfuse đo đầy đủ: `Routing Accuracy`, `SQL Execution Accuracy`, `Fact-Check Pass Rate`, `Anti-Hallucination`, `RBAC Enforcement` và Latency/Cost cho cả Daily Report lẫn Chatbot A2A).*
