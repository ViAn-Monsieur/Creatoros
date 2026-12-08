# Python News Crawler & NexusAI Intelligence Agent

Module thu thập tin tức tự động kết hợp AI Agent: **Đọc RSS -> Trích xuất toàn văn/metadata/media (Trafilatura, BS4, lxml) -> Phân tích & Điều phối bằng Gemini AI Agent -> Lưu trữ JSON -> Gửi Batch lên Spring Boot Backend**.

---

## 1. Yêu cầu Hệ thống

- Hệ điều hành: Windows 10/11, Linux hoặc macOS
- Python 3.10 trở lên (khuyến nghị Python 3.11 hoặc 3.12)
- Kết nối Internet

Kiểm tra phiên bản Python:

```powershell
python --version
```

---

## 2. Cài đặt trên Windows

Mở PowerShell tại thư mục `news-crawler`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Nếu PowerShell báo lỗi `ExecutionPolicy`:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Tạo file cấu hình `.env` từ `.env.example`:

```powershell
Copy-Item .env.example .env
```

---

## 3. Kiến trúc Module

```text
frontend/                    # React SPA (Vite + React Router + Recharts)
├── src/
│   ├── api.js               # API client + JWT session handling
│   ├── AuthContext.jsx      # Auth provider + protected routes
│   ├── Layout.jsx           # Sidebar + router outlet
│   ├── main.jsx             # Router setup
│   ├── styles.css           # Global CSS
│   └── pages/               # Overview, News, Analysis, Topics, Contents, Pipeline, Login
└── vite.config.js           # base=/api/ + dev proxy → Spring Boot

news-api/                   # + SpaWebConfig (SPA fallback về index.html)
```

### Kiến trúc Module `news-crawler` (Python)

```text
news-crawler/
├── app/
│   ├── agents/              # Kiến trúc Agentic ReAct (Planner, Executor, Evaluator, RetryController)
│   ├── core/                # Quản lý config, logging UTF-8, utils
│   ├── llm/                 # Gemini Client, Tool Calling Loop, Tool Schema & Registry
│   ├── models/              # Pydantic models (RSS item, Agent State, Plan, Tool Call)
│   ├── processors/          # Article batch processor (xử lý danh sách bài viết)
│   └── tools/               # ArticleTool, RSSTool, ImageDownloaderTool
├── crawler/                 # Pipeline trích xuất tin tức
│   ├── article_extractor.py # Bóc tách toàn văn, metadata, ảnh, video
│   ├── image_downloader.py  # Quản lý tải và băm hình ảnh
│   ├── rss_reader.py        # Đọc và chuẩn hóa RSS Feeds
│   └── spring_client.py     # Gửi batch dữ liệu sang Spring Boot
├── output/                  # Chứa file kết quả JSON và thư mục images/
├── logs/                    # crawler.log
├── main.py                  # Entry point chạy crawler truyền thống
├── ui.py                    # Web Agent UI tương tác trực tiếp qua prompt
├── run_all_tests.py         # Chạy toàn bộ bộ test tự động
└── test_import.ps1          # Kịch bản PowerShell test gửi dữ liệu mẫu lên API
```

---

## 4. Hướng dẫn Khởi chạy

### Cách 1: Giao diện Web Agent UI (Khuyến nghị tương tác bằng AI)

Khởi chạy giao diện chat thông minh với NexusAI Agent:

```powershell
python ui.py
```

Mở trình duyệt tại: **http://localhost:8000**

- Gõ prompt bằng ngôn ngữ tự nhiên (ví dụ: _"Thu thập 3 bài báo mới nhất về công nghệ từ VnExpress"_).
- Theo dõi quá trình Agent lập kế hoạch (Plan), thực thi công cụ (Tool Execution), đánh giá (Evaluation) và tổng hợp kết quả trực tiếp với Markdown.

### Cách 2: Chạy Crawler hàng loạt truyền thống (CLI)

```powershell
python main.py
```

Dữ liệu đầu ra:

- `output/articles_<timestamp>.json`: Dữ liệu bài báo đã trích xuất đầy đủ.
- `output/errors.json`: Danh sách URL gặp sự cố và nguyên nhân chi tiết.
- `logs/crawler.log`: Toàn bộ log tiến trình.
- `output/images/`: Lưu trữ ảnh tải về (chỉ tạo khi `DOWNLOAD_IMAGES=true`).

### Cách 3: Chạy Kiểm thử Tự động (Unit Tests)

Chạy toàn bộ 130 unit tests (không cần API key hay kết nối mạng):

```powershell
python -m unittest discover -s app -p "test_*.py" -t .
```

Hoặc qua runner (lưu ý: runner còn chạy demo Agent gọi LLM thật):

```powershell
python run_all_tests.py
```

Phạm vi kiểm thử bao gồm:

- Khớp chuẩn schema các Tool (`test_tool_schema.py`, `test_image_tool.py`)
- Định dạng phản hồi của LLM (`test_llm_response.py`, `test_gemini_generate.py`)
- Bộ điều khiển thử lại (`test_retry_controller.py`)
- Khởi tạo Agent Factory & Runner (`test_agent_factory.py`, `test_agent_runner.py`)
- Xử lý mẻ dữ liệu (`test_article_batch_processor.py`)
- Đăng ký Tool trong Executor (`test_executor_registry.py`, `test_executor_url.py`)

### Cách 4: Kiểm thử gửi dữ liệu mẫu sang Backend Spring Boot

```powershell
powershell -ExecutionPolicy Bypass -File test_import.ps1
```

---

## 5. Cấu hình Chi tiết (`.env`)

```ini
# --- CẤU HÌNH CRAWLER ---
# Số bài tối đa lấy từ mỗi nguồn trong một lần chạy
MAX_ARTICLES_PER_SOURCE=2

# Ngưỡng ký tự tối thiểu để phân loại SUCCESS/PARTIAL
MIN_CONTENT_LENGTH=500

# Thời gian chờ (giây) và kích thước HTML tối đa (MB)
REQUEST_TIMEOUT=25
MAX_HTML_MB=8

# Tải ảnh về máy (false: chỉ trích xuất URL và metadata ảnh)
DOWNLOAD_IMAGES=false
MAX_IMAGES_PER_ARTICLE=20

# --- BẬT / TẮT NGUỒN RSS ---
ENABLE_VNEXPRESS=true
ENABLE_TUOITRE=true
ENABLE_THANHNIEN=true
ENABLE_DANTRI=true

# --- KẾT NỐI SPRING BOOT BACKEND ---
PUSH_TO_SPRING=true
SPRING_API_URL=http://localhost:8080/api/news/import
SPRING_API_TOKEN=

# --- CẤU HÌNH GOOGLE GEMINI AI AGENT ---
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash
GEMINI_FALLBACK_MODELS=gemini-3.5-flash-lite,gemini-3.7-flash,gemini-3.8-flash
GEMINI_TEMPERATURE=0.2
GEMINI_MAX_OUTPUT_TOKENS=4096
```

---

## 6. Kết nối & Đồng bộ với Spring Boot Backend

Khi bật `PUSH_TO_SPRING=true`:

1. Sau khi trích xuất danh sách bài viết, `spring_client.py` sẽ đóng gói dữ liệu và gọi `POST` tới:
   ```text
   http://localhost:8080/api/news/import
   ```
2. Phản hồi nhận được từ Backend sẽ trả về thống kê:
   - `totalReceived`: Tổng số bài crawler gửi đi.
   - `imported`: Số bài mới được thêm thành công vào cơ sở dữ liệu.
   - `duplicated`: Số bài bị trùng lặp URL (bỏ qua an toàn).
   - `failed`: Số bài lỗi validation hoặc cấu trúc.

---

## 8. Tiến trình Dự án NexusAI (Project Roadmap)

Dự án NexusAI được chia thành 10 phase. Bảng dưới cập nhật trạng thái hiện tại:

| Phase                      | Nội dung                                                    | Tiến độ  | Trạng thái                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| -------------------------- | ----------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1 — News Crawler           | RSS, extractor, image downloader, dedup, tích hợp vào Agent | **95%**  | ✅ ImageDownloaderTool đã được đăng ký vào Executor, 130/130 tests PASS                                                                                                                                                                                                                                                                                                                                                                                 |
| 2 — News API (Spring Boot) | DB schema, CRUD, JWT, Import API, Docker                    | **60%**  | 🟡 Import API + dedup + JWT chạy thật. Còn thiếu: Flyway, image storage, integration test                                                                                                                                                                                                                                                                                                                                                               |
| 3 — AI Agent Framework     | Tool Schema, LLM Client, Planner, Retry                     | **80%**  | 🟢 130 tests pass, Gemini/OpenAI clients, ToolCallLoop, AgentRunner                                                                                                                                                                                                                                                                                                                                                                                     |
| 4 — News Collection Agent  | Tích hợp Tool vào Agent, chạy thật                          | **85%**  | 🟢 RSS Tool + Article Tool + Image Tool hoạt động, Agent chạy được end-to-end                                                                                                                                                                                                                                                                                                                                                                           |
| 5 — News Analysis Agent    | Classification, Summarization, Entity                       | **90%**  | 🟢 Hoàn chỉnh: Gemini phân tích thật, push lên Spring Boot (upsert), GET bằng JWT. Còn thiếu: related-articles detection (dời sang Phase 6)                                                                                                                                                                                                                                                                                                             |
| 6 — Topic Discovery Agent  | Trend analysis, Topic ranking                               | **100%** | ✅ Hoàn chỉnh: DiscoveryService + LLM recommendation cho top-3 + lưu topics vào DB (upsert) + GET /topics bằng JWT. 154/154 tests PASS                                                                                                                                                                                                                                                                                                                  |
| 7 — Content Creation Agent | Text, Image, TTS, FFmpeg                                    | **95%**  | 🟢 Text + `ContentTool` + lưu DB + multimodal pipeline với **AI image generation** (`AIImageGenerator`, Gemini native image modality, fallback placeholder khi lỗi/quota, giới hạn N scene đầu để kiểm soát chi phí). 42 tests Phase-7 PASS. Còn thiếu: JWT push auth                                                                                                                                                                                   |
| 8 — Multi-Agent System     | Orchestrator, LangGraph                                     | **95%**  | 🟢 ĐẦY ĐỦ: `MultiAgentOrchestrator` (deterministic, fail-fast) + `LangGraphOrchestrator` (StateGraph + conditional retry) — cả hai chạy end-to-end với Gemini thật (110 bài → analyses → topics → FB posts). 18 orchestrator tests. Còn thiếu: checkpointer, LLM dynamic routing                                                                                                                                                                        |
| 9 — Frontend / Dashboard   | UI quản trị                                                 | **95%**  | 🟢 **React SPA hoàn chỉnh** (Vite + React Router v6 + Recharts) build nhúng vào news-api static: 7 trang (Overview charts, News pagination+search, Analysis filter+modal, Topics rank+expand, Contents format filter, Pipeline trigger+poll, Login), JWT context + protected routes + session persist, SPA fallback trên Spring Boot. QA headless browser PASS (login, deep-route refresh, charts). Còn thiếu: user management, pipeline auth hardening |
| 10 — Deployment            | Docker, monitoring, backup                                  | **30%**  | 🟡 MySQL compose có, thiếu API service + monitoring                                                                                                                                                                                                                                                                                                                                                                                                     |

**Tiến độ tổng thể dự án: ~73%.** Các nền móng kiến trúc (crawler ↔ API ↔ Agent framework) đã kết nối và kiểm chứng hoạt động end-to-end. Phase 5 gần hoàn tất, Phase 6 đã chạy end-to-end.

### 8.1. Việc đã hoàn thành gần đây

- **Phase 5 — News Analysis Agent**: phân tích bài báo bằng Gemini thật (structured output + retry), push kết quả lên `POST /api/analysis/import` (upsert theo sourceUrl), đọc lại bằng `GET /api/analysis` (JWT).
- **Phase 7 — Content Creation Agent**: `ContentCreationService` tạo FacebookPost + YouTubeScript (structured output, grounding theo nguồn); `ContentTool` đăng ký vào Executor (optional injection, `state.contents` mới); backend feature `content` lưu GeneratedContent (upsert theo topic+format) qua `POST /api/contents/import`; **multimodal pipeline**: `media_pipeline.py` render YouTubeScript → video MP4 thật (Pillow placeholder card → gTTS tiếng Việt → FFmpeg concat), scene lỗi bị skip, integration test render MP4 hợp lệ; pipeline `run_content_pipeline.py` chạy đủ: topics → content → video → push DB.
- **Phase 8 — Multi-Agent Orchestrator**: `MultiAgentOrchestrator` điều phối 4 Agent nghiệp vụ (Collection → Analysis → Discovery → Content) theo pipeline deterministic, DI-friendly (services inject được), fail-fast từng bước với status tracking, push optional. Chạy end-to-end thật: 110 bài → 4 analyses → topic → Facebook post (95s).
- Tích hợp **ImageDownloaderTool** vào Agent Framework.
- Sửa lỗi chính tả và chuẩn hóa naming trong Spring Boot.
- Kết nối Crawler → Spring Boot tự động với dedup giữa các lần chạy.
- Sửa 4 test đỏ cũ — toàn bộ tests hiện PASS.

### 8.2. Nợ kỹ thuật cần xử lý (Technical Debt)

| Mức độ   | Vấn đề                                            | Ghi chú                                                   |
| -------- | ------------------------------------------------- | --------------------------------------------------------- |
| 🔴 Cao   | `POST /news/import` đang permitAll                | Cần JWT service-account hoặc API key trước khi deploy     |
| 🟠 Trung | `ddl-auto=update`                                 | Chuyển sang Flyway migration để schema có version control |
| 🟠 Trung | Integration test cần MySQL thật                   | Nên dùng H2 in-memory hoặc Testcontainers                 |
| 🟠 Trung | Crawler chưa retry khi Spring API trả 5xx         | `spring_client.send_batch_to_spring` chỉ log và bỏ qua    |
| 🟡 Thấp  | SSRF protection + rate limit cho image downloader | Đã ghi nhận trong mục bản quyền, cần trước production     |

### 8.3. Bước tiếp theo đề xuất

1. Thêm auth (JWT service-account hoặc API key) cho `/news/import`, `/analysis/import`, `/topics/import`, `/contents/import`.
2. Cấu hình Flyway migration đầu tiên, thay thế `ddl-auto=update`.
3. Hoàn nốt Phase 8: LLM-based dynamic planning (goal phức tạp có nhánh/điều kiện), LangGraph integration, shared state store.

---

## 9. Đánh giá Chất lượng & Bản quyền

- **Chất lượng trích xuất**:
  - `SUCCESS`: Nội dung bóc tách vượt ngưỡng `MIN_CONTENT_LENGTH` và đủ thông tin cơ bản.
  - `PARTIAL`: Thiếu một số trường dữ liệu hoặc độ dài ngắn hơn ngưỡng cấu hình.
  - `ERROR`: Lỗi tải trang, mạng hoặc cấu trúc trang không nhận diện được.
- **Bản quyền & Tôn trọng Nguồn**:
  - Chỉ thu thập nội dung từ các RSS công khai và phạm vi được cấp phép.
  - Tôn trọng giới hạn tần suất truy vấn (`robots.txt`), không gửi dồn dập làm quá tải máy chủ nguồn.
