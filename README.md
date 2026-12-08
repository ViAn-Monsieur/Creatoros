# CreatorOS – AI News & Content Production Studio (Module 1: News Creator)

Nền tảng ứng dụng **Multi-Agent AI & Agentic Automation** theo triết lý **No-code First – Low-code Second – Pro-code Only When Necessary**, tự động hóa trọn gói quy trình từ thu thập tin tức đa nguồn, nghiên cứu đối chiếu, biên tập nội dung, sản xuất video `.mp4` (Ken Burns zoom + banner tiêu đề + phụ đề `.srt`), podcast `.mp3` tổng hợp, kiểm duyệt Human-in-the-loop trên Streamlit Studio và xuất bản đa kênh (Telegram thật, Discord, Social Packages).

> **Nguyên tắc kiến trúc cốt lõi:**  
> **n8n điều phối trung tâm & vận hành AI Agent – LLM suy luận – Python chỉ cung cấp Tool chuyên biệt (FastAPI) – Con người kiểm duyệt trước khi xuất bản.**

---

## 🏛 Kiến trúc Tổng thể & Chuỗi Workflow

```mermaid
flowchart TB
    subgraph UI_Layer ["Human-in-the-loop Studio (Streamlit :8501)"]
        ST["dashboard/app.py\nMaster-Detail Review • Storyboard Video\nPodcast Studio • QA Check • Analytics"]
    end

    subgraph N8N_Layer ["Điều phối & AI Agent (n8n Docker :5678)"]
        WF1["WF-01: News Collection\n(RSS Feed Read: VnExpress, Tuổi Trẻ, Dân Trí)"]
        WF2["WF-02: Research Agent\n(n8n AI Agent + Tool extract_article_detail)"]
        WF3["WF-03: Content Agent\n(n8n AI Agent + Retry 503 + Quality Check)"]
        WF4["WF-04: Media Production\n(Loop Batch=1 -> Video MP4 + Podcast MP3)"]
        WF5["WF-05: Review & Approval\n(Kiểm tra PENDING_REVIEW + Báo Telegram)"]
        WF6["WF-06: Social Publishing\n(Webhook -> Switch: Telegram / Discord / Export)"]
    end

    subgraph LLM_Layer ["Tầng Suy luận"]
        LLM["Gemini Chat Model (models/gemini-3.5-flash-lite)\nhoặc Ollama Local (qwen3:4b)\n+ Structured Output Parser"]
    end

    subgraph Tool_Layer ["Python FastAPI Tool Server (:8001)"]
        T_RES["research_router.py\n(/tools/extract, /dedup, /tavily/search, /db/raw, /selected)"]
        T_CON["content_router.py\n(/tools/db/selected, /db/contents)"]
        T_MED["media_router.py\n(/tools/media/tts [Edge-TTS+gTTS], /srt, /video, /podcast)"]
        T_PUB["publish_router.py\n(/tools/db/review-queue, /review, /publish/telegram, /discord, /export, /db/publish-log)"]
        T_QA["qa_router.py & security.py\n(/tools/qa/verify-content, /inspect-media, SSRF Guard)"]
    end

    subgraph Storage ["Lưu trữ Local-first (./data/)"]
        DB[("SQLite (WAL Mode)\ncreatoros.db")]
        FS["data/media/ (audio, video, subtitles, images)\ndata/published/ (facebook, tiktok, youtube_shorts...)"]
    end

    WF1 -->|"Execute Workflow"| WF2 -->|"Execute Workflow"| WF3 -->|"Loop Done"| WF4 -->|"Execute Workflow"| WF5
    WF5 -.->|"Thông báo duyệt"| ST
    ST <-->|"Đọc / Sửa / Duyệt / QA / Tạo Podcast"| Tool_Layer
    ST -->|"Webhook /webhook/creatoros-publish"| WF6
    WF2 & WF3 <--> LLM
    WF1 & WF2 & WF3 & WF4 & WF5 & WF6 <--> Tool_Layer
    Tool_Layer <--> DB
    T_MED & T_PUB <--> FS
```

---

## 📂 Cấu trúc Thư mục Dự án

```text
CreatorOS/
├── creatoros-tools/                 # Python FastAPI Tool Server (:8001)
│   ├── app/
│   │   ├── core/
│   │   │   ├── config.py            # Cấu hình ứng dụng & nạp .env
│   │   │   ├── logging_config.py    # Cấu hình logging chuẩn
│   │   │   ├── security.py          # Chống SSRF (chặn IP nội bộ / localhost / non-HTTP)
│   │   │   └── utils.py
│   │   ├── db/
│   │   │   └── database.py          # Schema SQLite 6 bảng (chế độ WAL)
│   │   └── tools/
│   │       ├── research_router.py   # Extract (Trafilatura), Dedup (URL + title), Tavily Search
│   │       ├── content_router.py    # Đọc articles_selected & lưu contents
│   │       ├── media_router.py      # Edge-TTS + gTTS fallback, faster-whisper SRT, FFmpeg Video/Podcast
│   │       ├── publish_router.py    # Review Queue, Approval Guard, Telegram/Discord/Social Export
│   │       ├── qa_router.py         # Verify citations/content & ffprobe media inspection
│   │       └── test_*_router.py     # Bộ 10 unit tests tự động
│   ├── crawler/                     # article_extractor.py, image_downloader.py, rss_reader.py
│   ├── tool_server.py               # FastAPI entrypoint (23 endpoints)
│   ├── run_all_tests.py             # Chạy toàn bộ bộ test tự động
│   └── requirements.txt
│
├── n8n/
│   ├── docker-compose.yml           # n8n (:5678), mount ../data:/data, host.docker.internal
│   ├── .env.example                 # Mẫu biến TELEGRAM_CHAT_ID cho container n8n
│   ├── import_all_workflows.ps1     # Script import/cập nhật 1 lệnh cả 6 workflow
│   └── workflows/
│       ├── WF-01_news_collection.json    # ID: WrPBGyyVOrrEWS9b
│       ├── WF-02_research_agent.json     # ID: CHUqOaVlEfWKs5nd
│       ├── WF-03_content_agent.json      # ID: QQVozyqZLjvmgBGs
│       ├── WF-04_media_production.json   # ID: creatorosWF04Med
│       ├── WF-05_review_approval.json    # ID: creatorosWF05Rev
│       └── WF-06_social_publishing.json  # ID: creatorosWF06Pub
│
├── dashboard/
│   └── app.py                       # Giao diện Streamlit Studio (:8501)
│
├── data/
│   ├── creatoros.db                 # SQLite Database
│   ├── media/                       # audio/, video/, subtitles/, images/ (+ tùy chọn bgm.mp3)
│   └── published/                   # Gói xuất bản theo từng nền tảng (facebook, tiktok, youtube_shorts...)
│
├── start_creatoros.ps1              # Script khởi chạy nhanh (n8n + FastAPI + Streamlit)
└── README.md
```

---

## ✨ Các tính năng nổi bật đã hoàn thiện

### 1. Hệ thống 6 Workflow n8n nối chuỗi hoàn chỉnh
- **`WF-01 News Collection`:** Hỗ trợ cả `Manual Trigger` và `Schedule Trigger (6h)`, dùng node chuẩn `RSS Feed Read` (VnExpress Số Hóa, Tuổi Trẻ Công Nghệ, Dân Trí Công Nghệ) với `retryOnFail` + `continueRegularOutput`, gọi `/tools/extract` và `/tools/dedup` lưu `articles_raw`, sau đó tự gọi **`WF-02`**.
- **`WF-02 Research Agent`:** Dùng **n8n AI Agent** gắn tool `extract_article_detail` (tự chủ động đọc sâu bài báo khi cần xác minh), chọn tối đa 5 tin nổi bật nhất lưu vào `articles_selected`, sau đó tự gọi **`WF-03`**.
- **`WF-03 Content Agent`:** Xử lý tuần tự từng bài (`batchSize = 1`), bật `retryOnFail: 3` (nghỉ 5s) chống lỗi 503 Gemini, biên tập đồng bộ bài viết (350–500 chữ), caption, kịch bản video 4–5 scene (45–60s), đoạn podcast (180–250 chữ không lặp câu chào) và `citations`, sau khi xong vòng lặp tự gọi **`WF-04`**.
- **`WF-04 Media Production`:** Chạy tuần tự (`batchSize = 1`) bảo vệ RAM 16GB: tạo giọng đọc `.mp3` $\rightarrow$ tạo phụ đề `.srt` (`faster-whisper`, tự giải phóng RAM ngay sau mỗi bài) $\rightarrow$ render video `.mp4` dọc `720x1280` (có **Ken Burns zoom**, **banner tiêu đề tiếng Việt** bằng Pillow, khớp trọn vẹn thời lượng giọng đọc) $\rightarrow$ ghép Podcast tổng hợp `.mp3` $\rightarrow$ tự gọi **`WF-05`**.
- **`WF-05 Review & Approval`:** Kiểm tra hàng đợi `PENDING_REVIEW` và gửi thông báo qua **Telegram** mời người dùng vào duyệt trên Streamlit.
- **`WF-06 Social Publishing`:** Nhận Webhook từ Streamlit, kiểm tra chốt chặn `APPROVED` (Human-in-the-loop Guard), rẽ nhánh theo kênh (`Switch`):
  - **`telegram`**: Gửi bài viết + đọc file video `/data/media/video/*.mp4` gửi thẳng lên **Telegram thật** bằng node Telegram chuẩn của n8n, sau đó ghi log vào SQLite (`/tools/db/publish-log`).
  - **`discord`**: Đăng bài + video `.mp4` qua Discord Webhook.
  - **`facebook` / `youtube_shorts` / `tiktok` / `social_package`**: Xuất gói nội dung chuẩn hóa + file `_caption.txt` copy-ready vào `data/published/<platform>/`.

### 2. Bộ Python FastAPI Tools chuyên biệt (`creatoros-tools`, 23 endpoints)
- **Bảo mật SSRF (`security.py`):** Chặn toàn bộ URL nội bộ/loopback (`127.0.0.1`, `192.168.x`, `file://`...) trước khi tải trang hoặc ảnh.
- **Lọc ảnh chất lượng:** Loại ảnh nhỏ/logo/quảng cáo (`< 300x200` px) và chống trùng bằng **SHA-256 hash**.
- **TTS không bao giờ treo:** Ưu tiên `edge-tts` (`12s` timeout), **tự động chuyển sang `gTTS`** nếu Microsoft Edge-TTS bị giới hạn kết nối.
- **Podcast thông minh:** Tự động cắt câu chào/kết lặp giữa các tin, lọc trùng tiêu đề, bù nội dung từ `article_post` nếu đoạn dẫn quá ngắn, và hỗ trợ trộn nhạc nền `data/media/bgm.mp3` (-20dB).
- **Quality Assurance (`qa_router.py`):** Kiểm tra độ dài, scene, trích dẫn nguồn (`/tools/qa/verify-content`) và kiểm tra stream/dung lượng/thời lượng media thật qua `ffprobe` (`/tools/qa/inspect-media`).

### 3. Giao diện Streamlit Studio (`dashboard/app.py`)
- **Sidebar điều khiển:** Trạng thái dịch vụ realtime (`/health`), bộ lọc trạng thái, tìm kiếm tiêu đề/hashtag, link nhanh n8n & Swagger.
- **Tab 1 – Kiểm duyệt & Xuất bản (Master-Detail 2 cột):** Danh sách cuộn độc lập bên trái + nút `◀ Bài trước` / `Bài sau ▶` (giữ nguyên vị trí bài đang chọn, không bị nhảy trang); bên phải có **Storyboard Card từng cảnh video**, chỉnh sửa bài viết, chạy **🔍 QA Check**, xem Video `.mp4` / Audio `.mp3` / Phụ đề `.srt`, duyệt & xuất bản đa kênh.
- **Tab 2 – Podcast Studio (2 cột):** Chọn từng bài muốn ghép, chọn giọng đọc, đặt tên tập, tải về `.mp3` hoặc xóa tập cũ.
- **Tab 3 – Lịch sử & Thống kê:** Biểu đồ phân bổ trạng thái duyệt (`st.bar_chart`), bảng `workflow_runs` và `publish_logs`.

---

## 🚀 Hướng dẫn Cài đặt & Vận hành (Windows 11)

### 1. Yêu cầu môi trường
- **Windows 11**, **RAM 16GB** (khuyên cấu hình `C:\Users\<User>\.wslconfig` với `memory=4GB`, `processors=4`, `swap=2GB`).
- **Docker Desktop** (đang chạy), **Python 3.11+**, **FFmpeg** (trong `PATH`).
- **Gemini API Key** (hoặc **Ollama** `ollama pull qwen3:4b`).

### 2. Cài đặt lần đầu
```powershell
cd creatoros-tools
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Cấu hình biến môi trường (`.env`)
- **`n8n/.env`** (copy từ `n8n/.env.example`): điền `TELEGRAM_CHAT_ID=@ten_kenh_hoac_chat_id`.
- **`creatoros-tools/.env`** (tùy chọn bổ sung):
  ```env
  TELEGRAM_BOT_TOKEN=...
  TELEGRAM_CHAT_ID=...
  DISCORD_WEBHOOK_URL=...
  TAVILY_API_KEY=...
  ```

### 4. Khởi chạy toàn bộ hệ thống & nạp Workflows
```powershell
# 1. Bật n8n (:5678) + FastAPI (:8001) + Streamlit (:8501)
.\start_creatoros.ps1

# 2. Import/cập nhật toàn bộ 6 workflow đã nối chuỗi vào n8n
.\n8n\import_all_workflows.ps1
```
- Mở **`http://localhost:5678`**: gắn **Telegram API Credential** cho `WF-05` & `WF-06`, sau đó bật **Active** cho `WF-06 Social Publishing`.
- Mở **`http://localhost:8501`**: duyệt bài, xem video/podcast và bấm **🚀 Xuất bản (WF-06)**.

---

## 🧪 Kiểm thử Tự động (Unit Tests)
```powershell
cd creatoros-tools
.\.venv\Scripts\python.exe run_all_tests.py
```
Kết quả chuẩn: **`Ran 10 tests — OK`** (bao phủ `research`, `content`, `media` [FFmpeg MP4 + độ dài + lọc lặp podcast], `publish` [Approval Guard + Duplicate Guard + Telegram/Discord/Export/Log], và `qa` [SSRF + Citation Verify]).

---

## 📋 Bảng Đối chiếu Minh chứng (NV13 – NV16)

> *Lưu ý: Bảng tổng hợp phục vụ đối chiếu với rubric/đề bài nguyên văn của từng nhiệm vụ.*

| Nhiệm vụ | Yêu cầu cốt lõi | Thành phần đáp ứng & Minh chứng trong Repo |
|---|---|---|
| **NV13 – Multi-Agent AI** | $\ge 2$ AI Agent có vai trò riêng, trao đổi dữ liệu & phối hợp | `WF-02_research_agent.json` (**Research Agent**) $\rightarrow$ SQLite `articles_selected` $\rightarrow$ `WF-03_content_agent.json` (**Content Agent**) |
| **NV14 – Automation** | Workflow tự động, Manual & Schedule Trigger, retry, xử lý lỗi, lịch sử | Chuỗi tự động `WF-01 → WF-02 → WF-03 → WF-04 → WF-05` (`Schedule Trigger 6h`, `retryOnFail`, `continueRegularOutput`), bảng `workflow_runs` & n8n Execution Logs |
| **NV15 – Agentic AI** | Lập kế hoạch, chọn Tool, đánh giá & điều chỉnh | **Research Agent** tự gọi tool `extract_article_detail` (`toolHttpRequest`) khi cần xác minh thêm; **Content Agent** kết hợp `Structured Output Parser`, `Normalize & Quality Check` và `/tools/qa/verify-content` |
| **NV16 – News Bot** | Chọn tin, nghiên cứu, viết bài/kịch bản, xuất Video `.mp4` & Podcast `.mp3`, kiểm duyệt & xuất bản | Video `.mp4` (Ken Burns + tiêu đề + phụ đề `.srt`) tại `data/media/video/`, Podcast `.mp3` tại `data/media/audio/`, giao diện duyệt `dashboard/app.py`, đăng Telegram thật qua `WF-06` & gói xuất bản tại `data/published/` |
