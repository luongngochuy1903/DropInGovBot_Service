# DropInGovBot_Service — GovBot (widget + gateway)

**GovBot** là trợ lý ảo dạng "cắm vào là chạy" (drop-in): một ứng dụng chủ (host app) cài gói GovBot, khởi tạo một lần,
và biểu tượng GovBot xuất hiện trong ứng dụng để giúp người dùng điền biểu mẫu và được hướng dẫn đến bước nộp hồ sơ.

## Repo này là gì — và không phải là gì

Repo này là **ứng dụng GovBot**, gồm hai phần:

| Phần | Vai trò |
|---|---|
| **GovBot FE** (widget JavaScript thuần, đóng gói trong gói pip) | Widget giao diện, được phục vụ từ chính gói pip (không cần npm hay bước build). Hiển thị khung chat và chỉ hiển thị các *block* đã định nghĩa sẵn (text, field_proposal, question, confirm, ...). Thực hiện hành động (điền trường, chuyển bước, nộp) thông qua *adapter* của ứng dụng chủ. |
| **GovBot BE** (gateway) | Dịch vụ backend riêng: kiểm tra API key/token, nguồn gốc (origin), hạn mức, bảo mật (che dữ liệu nhạy cảm, chống prompt injection, nhật ký), dựng `requiredOutputSchema`, kiểm tra lại kết quả trả về rồi mới gửi cho widget. |

**Repo này KHÔNG chứa LLM.** Ứng dụng LLM là một **repo riêng**. GovBot BE chỉ gọi LLM qua hai API bắt buộc:

- `POST /api/v1/init`: tạo `sessionId` cùng thông tin khởi tạo và các luật (rules) nếu cần.
- `POST /api/v1/chat`: gửi lượt hội thoại (`input` của người dùng + `requiredOutputSchema`) và nhận JSON đúng schema.

Ứng dụng chủ **không bao giờ** gọi LLM trực tiếp và không giữ khóa LLM.

```
Ứng dụng chủ (mockapp) ── pip install dropin-govbot ──►  GovBot FE ──►  GovBot BE (repo này) ──►  LLM app (repo riêng)
  + adapter (formBridge)                           (render block)   (bảo mật, schema)        /api/v1/init, /api/v1/chat
```

Ứng dụng chủ mẫu dùng để thử nghiệm: repo `MockAppForGovBot_Service` (thư mục `app/`).

## Đóng gói và phân phối: pip (Python)

Ứng dụng chủ mẫu viết bằng Python, nên GovBot được phát hành thành **một gói pip**: `dropin-govbot` (tên import: `govbot`).
Gói chứa mô hình dữ liệu (Pydantic), gateway (FastAPI, từ M2) và tệp widget JavaScript dưới dạng dữ liệu tĩnh.
Ứng dụng chủ chỉ cần `pip install dropin-govbot`, gắn router của GovBot vào ứng dụng, và thêm một thẻ `<script>`.
Nguồn chân lý của hợp đồng là các **mô hình Pydantic**; JSON Schema được xuất ra từ đó.

## Cài đặt và chạy (phát triển)

Yêu cầu Python 3.12 trở lên. Các lệnh dưới đây cho Windows; trên macOS/Linux dùng `.venv/bin/python`.

```
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"

.venv\Scripts\python -m pytest                    # kiểm thử hợp đồng + gói host + gateway (77 test)
node --test tests/js/core.test.mjs                # kiểm thử widget bằng Node >= 22 (44 test, gồm đối chiếu với fixtures của Python)
node --test tests/js/http-transport.test.mjs      # kiểm thử kênh HTTP của widget (12 test: làm mới token/phiên, giới hạn tần suất)
.venv\Scripts\python -m govbot.schema.export      # xuất lại JSON Schema vào src/govbot/schema/json/
.venv\Scripts\python -m govbot.gallery            # mở thư viện block tại http://127.0.0.1:8765/web/gallery.html
```

### Gắn GovBot vào một ứng dụng chủ Python (FastAPI)

```
pip install dropin-govbot            # trong lúc phát triển: pip install -e C:\test\1jack\govbot
```

```python
from govbot.host import mount
mount(app)                           # phục vụ widget tại /govbot/ — gọi TRƯỚC khi mount static "/" của ứng dụng
```

Phía trình duyệt, ứng dụng chủ viết một *adapter* (cách đọc/ghi biểu mẫu của chính nó) rồi khởi tạo widget:

```js
import { init } from '/govbot/widget.js';
const bot = init({ adapter, container: document.getElementById('phone') });
addEventListener('app:render', () => bot.refresh());   // ẩn/hiện nút GovBot theo màn hình (adapter.isActive)
```

Hợp đồng adapter được mô tả ở đầu `src/govbot/web/core.js`. Ví dụ hoàn chỉnh: `app/web/js/govbot.js` của ứng dụng mẫu.

Kiểm thử trình duyệt trên ứng dụng mẫu thật (Playwright + Edge; ứng dụng mẫu cần cài `pip install -e ../govbot`):

```
cd C:\test\1jack\app
set APP_DB_URL=sqlite:///data/e2e.db & .venv\Scripts\python -m uvicorn backend.main:app --port 8001
C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_widget.py shots
```

Kiểm thử trình duyệt với **gateway thật** (cổng 8100 cho gateway, 8011 cho ứng dụng mẫu; tenant phải có origin `http://127.0.0.1:8011`):

```
cd C:\test\1jack\govbot
set GOVBOT_DB=data\e2e.db & set GOVBOT_SIGNING_KEY=<chuỗi ≥ 32 ký tự>
.venv\Scripts\python -m govbot.gateway tenant add Mock --origin http://127.0.0.1:8011
.venv\Scripts\python -m govbot.gateway key new <tenant_id>                       # ghi lại khóa bí mật
.venv\Scripts\python -m govbot.gateway serve --port 8100                          # cửa sổ 1

cd C:\test\1jack\app                                                              # cửa sổ 2
set APP_DB_URL=sqlite:///data/e2e-gw.db & set GOVBOT_GATEWAY_URL=http://127.0.0.1:8100 & set GOVBOT_SECRET_KEY=<khóa bí mật>
.venv\Scripts\python -m uvicorn backend.main:app --port 8011

C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_gateway.py <khóa bí mật> shots   # cửa sổ 3
```

## Gateway (GovBot BE) — M2

Dịch vụ riêng mà widget gọi tới (FastAPI). Với mỗi yêu cầu nó kiểm tra: khóa/token → tenant còn hoạt động → origin → giới hạn tần suất → hạn mức ngày → kích thước → quyền sở hữu phiên.
Phản hồi của LLM **không bao giờ được tin**: phải khớp schema của lượt đó (chỉ các block tenant được phép), nếu không widget nhận một block lỗi an toàn.
Hiện LLM là `StubLlm` (trả lời có sẵn); M3 thay bằng lời gọi thật tới `/api/v1/init` và `/api/v1/chat`.

```
backend ứng dụng chủ ──(khóa bí mật)──► POST /v1/token     cấp token ngắn hạn cho MỘT người dùng đã đăng nhập
widget (trình duyệt)  ──(token)───────► POST /v1/session   gửi mô tả biểu mẫu, tạo phiên LLM
widget (trình duyệt)  ──(token)───────► POST /v1/chat      một lượt hội thoại → envelope đã kiểm tra
```

Khóa bí mật chỉ nằm ở backend ứng dụng chủ; trình duyệt chỉ thấy token (mặc định sống 30 phút, hết hạn thì widget xin token mới qua ứng dụng chủ rồi thử lại một lần).

### Chạy thử

```
set GOVBOT_SIGNING_KEY=<chuỗi ngẫu nhiên, ít nhất 32 ký tự>
set GOVBOT_DB=data\gateway.db
.venv\Scripts\python -m govbot.gateway tenant add "Sổ tay Đảng viên" --origin http://localhost:8000
.venv\Scripts\python -m govbot.gateway key new <tenant_id>        # in khóa bí mật MỘT lần, DB chỉ lưu bản băm
.venv\Scripts\python -m govbot.gateway serve --port 8100
```

Rồi chạy ứng dụng chủ với hai biến môi trường (ứng dụng mẫu: xem README của nó):

```
set GOVBOT_GATEWAY_URL=http://127.0.0.1:8100
set GOVBOT_SECRET_KEY=gb_sk_...
```

Không đặt hai biến này thì widget chạy bằng "gateway giả" trong trình duyệt (như M1), nên ứng dụng chủ dùng được cả khi chưa có gateway.
Các lệnh quản trị khác: `tenant list | enable | disable | origin`, `key list | revoke`, `audit` (xem `python -m govbot.gateway --help`).

### Biến môi trường

| Biến | Ý nghĩa | Mặc định |
|---|---|---|
| `GOVBOT_SIGNING_KEY` | Khóa ký token (≥ 32 ký tự). Không đặt thì dùng khóa ngẫu nhiên và mọi token mất hiệu lực khi khởi động lại | — |
| `GOVBOT_DB` | Tệp SQLite (tenant, khóa, phiên, nhật ký) | `data/gateway.db` |
| `GOVBOT_TOKEN_TTL` / `GOVBOT_SESSION_TTL` | Thời gian sống của token / phiên (giây) | 1800 / 28800 |
| `GOVBOT_SESSION_RATE` | Số lượt chat mỗi phút cho một phiên | 30 |
| `GOVBOT_LLM_URL` | Địa chỉ LLM app (M3; M2 chưa hỗ trợ, đặt vào sẽ báo lỗi rõ ràng) | để trống = stub |

Mỗi tenant có thêm: danh sách origin được phép, danh sách block được phép, giới hạn yêu cầu/phút và hạn mức lượt chat/ngày.

### Mã lỗi (`{"error": {"code", "message", "retryAfter"?}}`)

| HTTP | `code` |
|---|---|
| 401 | `unauthorized`, `invalid_api_key`, `token_invalid`, `token_expired` |
| 403 | `tenant_disabled`, `origin_required`, `origin_not_allowed` |
| 404 | `session_not_found` (không tồn tại, hết hạn, hoặc thuộc người dùng/tenant/origin khác) |
| 413 / 422 | `payload_too_large` / `invalid_request` (có thuộc tính lạ, quá dài, sai kiểu) |
| 429 | `rate_limited` (kèm `Retry-After`), `quota_exceeded` |
| 502 | `llm_unavailable` khi tạo phiên. Khi đang chat, lỗi LLM trả về **block `error` có thể thử lại** (HTTP 200) |

### Đã có và chưa có

- Đã có: khóa lưu dạng băm; token ký HMAC; kiểm tra origin theo tenant và CORS chỉ cho origin đã đăng ký; giới hạn theo tenant và theo phiên; hạn mức ngày; giới hạn kích thước; chặn dò khóa; không cache; tắt `/docs`; phiên gắn với đúng một người dùng/tenant/origin; kiểm tra đầu ra LLM; nhật ký **không lưu nội dung tin nhắn** (chỉ độ dài, cờ nghi ngờ injection, loại block, thời gian), PII bị che nếu có trong thông báo lỗi.
- Chưa có (kế hoạch): thử lại một lần khi đầu ra sai và đối chiếu khóa/giá trị với biểu mẫu thật (M3); che PII trước khi gửi cho LLM và bộ kiểm thử injection (M6); giới hạn tần suất dùng chung nhiều tiến trình (hiện trong bộ nhớ, chạy một tiến trình).
- Lưu ý: kiểm tra origin chỉ chặn trình duyệt; client không phải trình duyệt có thể tự đặt header `Origin`. Lớp bảo vệ thật là token ngắn hạn do backend ứng dụng chủ cấp.

## Cấu trúc

```
src/govbot/
  schema/    blocks.py actions.py envelope.py llm_contract.py export.py   <- hợp đồng (nguồn chân lý)
             json/*.schema.json                                           <- JSON Schema xuất ra (có kiểm tra "lỗi thời" trong test)
  fixtures/  valid.json invalid.json                                      <- ví dụ phản hồi hợp lệ / phải bị từ chối
  web/       widget.js        <- <govbot-widget> (Shadow DOM), điểm vào: init({ adapter, transport, container })
             core.js          <- logic thuần (không DOM): kiểm tra phản hồi, thực thi action, phiên hội thoại, cổng xác nhận
             blocks.js        <- bộ hiển thị block (escape mọi chuỗi) · styles.js: CSS · gallery.html: thư viện block
             mock-transport.js<- "gateway giả" chạy ngay trong trình duyệt (dùng khi chưa cấu hình gateway)
             http-transport.js<- kênh HTTP tới gateway thật: xin token từ ứng dụng chủ, tạo phiên, gửi từng lượt, làm mới khi hết hạn
  gateway/   app.py config.py store.py security.py llm.py __main__.py     <- GovBot BE (M2): /v1/token /v1/session /v1/chat + dòng lệnh quản trị
  host.py                                                                 <- mount(app) phục vụ widget; fetch_token(...) lấy token từ gateway (chạy ở backend ứng dụng chủ)
  gallery.py                                                              <- chạy thư viện block
tests/       test_contract.py test_host.py test_gateway.py  js/core.test.mjs js/http-transport.test.mjs  e2e_widget.py e2e_gateway.py
docs/        sequence-diagram.md
```

## Hợp đồng M0 (đã xong)

- **Phong bì phản hồi** `Envelope`: `{ v, turn_id, blocks[], actions[], meta }`. Phần LLM trả về là `LlmOutput` (`blocks` + `actions`); gateway tự thêm `v`, `turn_id`, `meta`.
- **11 block:** `text`, `field_proposal`, `question`, `confirm`, `choice`, `validation_issues`, `progress`, `guide_step`, `info_card`, `status`, `error`.
- **6 action:** `fill_fields`, `goto_step`, `focus_field`, `submit_form`, `navigate`, `open_url`.
- Quy tắc an toàn nằm ngay trong schema: không có thuộc tính lạ; `fill_fields`, `submit_form`, `open_url` luôn phải có `confirm` đi kèm và không thể tắt `requires_confirm`; chỉ cho phép liên kết `https`; mã action không trùng; `confirm` không được trỏ tới action không tồn tại.
- `output_json_schema(allowed_blocks)` dựng `requiredOutputSchema` cho từng lượt, giới hạn các loại block được phép.
- Hợp đồng GovBot BE ↔ LLM (`InitRequest/Response`, `ChatRequest/Response`) dùng camelCase (`sessionId`, `requiredOutputSchema`, ...).

## Tài liệu

- [`docs/sequence-diagram.md`](docs/sequence-diagram.md): sơ đồ tuần tự giữa Mock App, GovBot FE/BE và LLM; hợp đồng `init` và `chat`; phân chia trách nhiệm.

## Trạng thái và kế hoạch

Các bước xây dựng:

1. **M0 — Hợp đồng: ĐÃ XONG.** Mô hình Pydantic + JSON Schema của phong bì phản hồi và các block (có `v` để quản lý phiên bản), fixtures hợp lệ và không hợp lệ, kiểm thử hợp đồng (32 test), thư viện block hiển thị mọi block (chưa cần LLM).
2. **M1 — Widget: ĐÃ XONG** (chạy với "gateway giả", chưa có LLM). Khung chat trong Shadow DOM, hợp đồng adapter, bộ thực thi action với **cổng xác nhận**, tích hợp thử vào ứng dụng mẫu.
   - Widget kiểm tra mọi phản hồi trước khi hiển thị (cùng luật với Python, có test đối chiếu) và đối chiếu với biểu mẫu thật của ứng dụng chủ: trường lạ hoặc giá trị ngoài danh sách chọn → từ chối, không action nào chạy.
   - `fill_fields`, `submit_form`, `open_url` chỉ chạy sau khi người dùng bấm nút xác nhận của đúng khối `confirm`; nhấn lại hoặc giả mạo mã action đều bị bỏ qua.
   - Chưa có: giọng nói/ảnh (M4), gateway thật (M2).
3. **M2 — Gateway: ĐÃ XONG** (LLM vẫn là stub). Tenant và API key (lưu băm), token ngắn hạn, kiểm tra origin + CORS, giới hạn tần suất/hạn mức, nhật ký không chứa nội dung, kiểm tra đầu ra LLM theo schema từng lượt, kênh HTTP của widget (tự làm mới token/phiên), `fetch_token` cho backend ứng dụng chủ, dòng lệnh quản trị. Kiểm thử: 41 test gateway (Python) + 12 test kênh HTTP (JS) + kiểm thử trình duyệt thật `tests/e2e_gateway.py` (widget → ứng dụng mẫu → gateway thật; chứng minh khóa bí mật không lọt ra trình duyệt).
4. **M3 — Nối LLM (văn bản):** gọi `/api/v1/init` và `/api/v1/chat`, kiểm tra kết quả theo schema + thử lại một lần, văn bản → `field_proposal` → xác nhận → điền biểu mẫu.
5. **M4 — Ảnh và giọng nói.**
6. **M5 — Hướng dẫn đến bước nộp** (tiến độ, lỗi theo trường, bước tiếp theo).
7. **M6 — Củng cố bảo mật** (che PII, kiểm thử injection, xoay vòng khóa, bộ đánh giá tiếng Việt).

Về sau: cơ sở tri thức (`info_card`) và tách nhiều agent; hợp đồng phản hồi giữ nguyên nên widget không phải sửa.
