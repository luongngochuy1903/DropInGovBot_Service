# DropInGovBot_Service — GovBot (widget + gateway)

**GovBot** là trợ lý ảo dạng "cắm vào là chạy" (drop-in): một ứng dụng chủ (host app) cài gói GovBot, khởi tạo một lần,
và biểu tượng GovBot xuất hiện trong ứng dụng để người dùng trò chuyện với trợ lý AI.

**Nguyên tắc chính: widget chỉ là giao diện.** Nó gửi những gì người dùng đưa vào và hiển thị câu trả lời. Nó **không bao giờ** đọc,
sửa hay thực hiện bất cứ việc gì trên ứng dụng chủ. Mọi việc thực hiện do phía LLM đảm nhận (dựa trên cơ sở tri thức của nó về
ứng dụng: API, request, payload; phần đó không thuộc repo này).

## Repo này là gì — và không phải là gì

Repo này là **ứng dụng GovBot**, gồm hai phần:

| Phần | Vai trò |
|---|---|
| **GovBot FE** (widget JavaScript thuần, đóng gói trong gói pip) | Khung chat được phục vụ từ chính gói pip (không cần npm hay bước build). Gửi nội dung người dùng đưa vào dưới dạng các *phần gắn nhãn* (`{type:"text", text:"..."}`, `{type:"image", fileId}`, `{type:"file", fileId}`; giọng nói sẽ thêm sau) và chỉ hiển thị các *block* đã định nghĩa sẵn (hiện là `text` và `table`). Không có adapter, không có hành động, không có nút xác nhận. |
| **GovBot BE** (gateway) | Dịch vụ backend riêng: kiểm tra API key/token, nguồn gốc (origin), hạn mức, bảo mật (chống prompt injection, nhật ký), dựng `requiredOutputSchema` cho từng lượt, kiểm tra lại kết quả trả về rồi mới gửi cho widget. |

**Repo này KHÔNG chứa LLM.** Ứng dụng LLM là một **repo riêng**. GovBot BE chỉ gọi LLM qua hai API bắt buộc:

- `POST /api/v1/init`: tạo `sessionId` cùng thông tin khởi tạo và các luật (rules) nếu cần.
- `POST /api/v1/chat`: gửi lượt hội thoại (`inputs` gắn nhãn + `requiredOutputSchema`) và nhận JSON đúng schema.

Ứng dụng chủ **không bao giờ** gọi LLM trực tiếp và không giữ khóa LLM.

```
Người dùng nhập / tải tệp / nói
  └► widget (khung chat)  ──inputs: [{type:"text", text}]──►  GovBot BE (gateway)  ──►  LLM app (repo riêng)
       ▲ hiển thị text / table                                  kiểm tra token, origin,      hiểu ý định, dùng cơ sở tri thức
       │ + phát sự kiện govbot:changed                          hạn mức, schema từng lượt     về ứng dụng, TỰ thực hiện
       └────────────── blocks hợp lệ ◄────────────────────────  kiểm tra lại đầu ra  ◄──────  trả về theo requiredOutputSchema
```

Ứng dụng chủ mẫu dùng để thử nghiệm: repo `MockAppForGovBot_Service` (thư mục `app/`).

## Đóng gói và phân phối: pip (Python)

Ứng dụng chủ mẫu viết bằng Python, nên GovBot được phát hành thành **một gói pip**: `dropin-govbot` (tên import: `govbot`).
Gói chứa mô hình dữ liệu (Pydantic), gateway (FastAPI) và tệp widget JavaScript dưới dạng dữ liệu tĩnh.
Ứng dụng chủ chỉ cần `pip install dropin-govbot`, gắn router của GovBot vào ứng dụng, và thêm một thẻ `<script>`.
Nguồn chân lý của hợp đồng là các **mô hình Pydantic**; JSON Schema được xuất ra từ đó.

## Cài đặt và chạy (phát triển)

Yêu cầu Python 3.12 trở lên. Các lệnh dưới đây cho Windows; trên macOS/Linux dùng `.venv/bin/python`.

```
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"

.venv\Scripts\python -m pytest                    # kiểm thử hợp đồng + gói host + gateway + nối LLM (138 test)
node --test tests/js/core.test.mjs                # kiểm thử widget bằng Node >= 22 (34 test, gồm đối chiếu với fixtures của Python)
node --test tests/js/http-transport.test.mjs      # kiểm thử kênh HTTP của widget (13 test: làm mới token/phiên, giới hạn tần suất)
node --test tests/js/files.test.mjs               # kiểm thử gửi ảnh/tệp của widget (12 test: tải lên trước, chat chỉ mang id)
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

Phía trình duyệt chỉ cần khởi tạo widget, không viết adapter nào:

```js
import { init } from '/govbot/widget.js';
const bot = init({
  gateway: { url: 'https://gateway.example', getToken: async () => (await fetch('/api/govbot/token').then(r => r.json())).token },
  container: document.getElementById('phone'),
  isActive: () => userIsLoggedIn(),                      // tùy chọn: ẩn widget khi chưa đăng nhập
});
addEventListener('app:render', () => bot.refresh());     // tính lại isActive khi màn hình đổi
bot.element.addEventListener('govbot:changed', () => reloadMyData());   // tùy chọn: ứng dụng chủ tự tải lại dữ liệu của nó
```

- Không truyền `gateway` thì widget chạy chế độ **demo** cục bộ, chỉ nhắc lại những gì người dùng gõ (để xem giao diện khi chưa có gateway).
- `govbot:changed` là sự kiện nổi bọt, phát sau mỗi câu trả lời **hợp lệ** (không phát cho lời chào hay khối lỗi). Widget không làm gì khác với ứng dụng chủ; việc có tải lại dữ liệu hay không là do ứng dụng chủ quyết định. Ví dụ: `app/web/js/govbot.js` và `window.hostApp` trong `app/web/js/main.js`.

Kiểm thử trình duyệt (Playwright + Edge, chạy bằng Python của ứng dụng mẫu có `pip install -e ../govbot`). Có ba mức:

| Kiểm thử | Chạy với | Chứng minh |
|---|---|---|
| `tests/e2e_widget.py` | ứng dụng mẫu **không** có gateway (chế độ demo) | khung chat hiển thị text/bảng, escape mọi chuỗi (không chạy mã), phát `govbot:changed`, không đụng biểu mẫu của ứng dụng chủ |
| `tests/e2e_gateway.py <khóa>` | gateway thật + LLM giả (stub) | widget chỉ gửi `{govbotSessionId, inputs}` và `{locale}`; khóa bí mật không lọt ra trình duyệt |
| `tests/e2e_files.py <khóa>` | gateway thật + LLM giả, tenant bật `--inputs text,image,file` | nút 📎 chỉ hiện khi tenant cho phép; tệp lên dạng byte thô rồi chat chỉ mang id; loại sai bị từ chối ngay trên trình duyệt |
| `tests/e2e_full.py` | gateway + **LLM app thật** + mô hình thật | `bash scripts/full_flow.sh` chạy cả chuỗi: trình duyệt → ứng dụng mẫu → gateway → LLM app → mô hình |

```
cd C:\test\1jack\app
set GOVBOT_GATEWAY_URL= & set GOVBOT_SECRET_KEY= & set APP_DB_URL=sqlite:///data/e2e.db & .venv\Scripts\python -m uvicorn backend.main:app --port 8001
C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_widget.py shots
```

## Chạy toàn bộ luồng với 3 repo

Luồng đầy đủ cần ba ứng dụng chạy cùng lúc, mỗi cái một cửa sổ terminal:

| Repo | Vai trò | Cổng |
|---|---|---|
| [`CoreGovBotLlm_Service`](https://github.com/luongngochuy1903/CoreGovBotLlm_Service) | LLM app (gọi mô hình qua OpenRouter) | 8010 |
| `DropInGovBot_Service` (repo này) | Gateway GovBot (BE) và widget (FE) | 8100 |
| [`MockAppForGovBot_Service`](https://github.com/luongngochuy1903/MockAppForGovBot_Service) | Ứng dụng chủ mẫu (thư mục `app/`) | 8000 |

Giả định ba repo nằm cạnh nhau, ví dụ `C:\test\1jack\{CoreGovBotLlm_Service, govbot, app}`. Dòng chảy: trình duyệt → ứng dụng chủ (xin token) → gateway → LLM app → mô hình.
Chỉ có gateway biết khóa của LLM app, chỉ có backend ứng dụng chủ biết khóa bí mật của GovBot; trình duyệt không thấy khóa nào.

### Bước 0 — Tạo các khóa

Cần bốn giá trị. Ba khóa tự tạo là chuỗi ngẫu nhiên (đừng dùng lại chuỗi mẫu):

```
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

| Khóa | Dùng ở | Lấy từ đâu |
|---|---|---|
| `GOVBOT_LLM_API_KEY` | LLM app | khóa OpenRouter của bạn |
| `GOVBOT_SERVICE_KEY` (LLM app) = `GOVBOT_LLM_SERVICE_KEY` (gateway) | LLM app và gateway, **cùng một giá trị** | tự tạo |
| `GOVBOT_SIGNING_KEY` | gateway (ký token, ≥ 32 ký tự) | tự tạo |
| `GOVBOT_SECRET_KEY` | ứng dụng chủ | bước 3 bên dưới (`key new`) |

### Bước 1 — LLM app (cửa sổ 1)

```
cd C:\test\1jack\CoreGovBotLlm_Service
python -m venv .venv
.venv\Scripts\python -m pip install -e .
copy .env.example .env                 # rồi điền GOVBOT_LLM_API_KEY và GOVBOT_SERVICE_KEY
.venv\Scripts\python -m uvicorn govbot.app:app --host 127.0.0.1 --port 8010
```

Kiểm tra: `curl http://127.0.0.1:8010/health` trả `{"status":"ok"}`.

### Bước 2 — Gateway (cửa sổ 2)

```
cd C:\test\1jack\govbot
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env                 # điền GOVBOT_SIGNING_KEY và GOVBOT_LLM_SERVICE_KEY (trùng GOVBOT_SERVICE_KEY của LLM app)
```

Tạo tenant (một ứng dụng chủ = một tenant) với origin của ứng dụng chủ và mô tả biểu mẫu (hiện LLM app còn bắt buộc, xem mục "Mô tả ứng dụng cho LLM"), rồi tạo khóa bí mật cho ứng dụng chủ:

```
.venv\Scripts\python -m govbot.gateway tenant add "Sổ tay Đảng viên" --origin http://127.0.0.1:8000 --origin http://localhost:8000 --form examples\mockapp-form.json
.venv\Scripts\python -m govbot.gateway key new <tenant_id>             # in khóa MỘT lần: chép vào GOVBOT_SECRET_KEY của ứng dụng chủ
.venv\Scripts\python -m govbot.gateway serve --port 8100
```

Dòng đầu khi chạy phải là `[database: …]  [llm: http://127.0.0.1:8010]`. Nếu thấy `[llm: built-in stub]` thì `GOVBOT_LLM_URL` chưa được đặt.
Tenant đã tạo từ phiên bản cũ: dùng `tenant blocks <tenant_id> text,table` (cho phép khối bảng) và `tenant form <tenant_id> examples\mockapp-form.json`; kiểm tra bằng `tenant list`.

### Bước 3 — Ứng dụng chủ (cửa sổ 3)

```
cd C:\test\1jack\app
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip install -e ..\govbot                       # gói GovBot: phục vụ widget và lấy token
copy .env.example .env                 # điền GOVBOT_GATEWAY_URL=http://127.0.0.1:8100 và GOVBOT_SECRET_KEY (khóa từ bước 2)
.venv\Scripts\python -m uvicorn backend.main:app --port 8000
```

### Bước 4 — Thử

1. Mở `http://127.0.0.1:8000`, đăng nhập, mở một biểu mẫu và bấm nút GovBot.
2. Gõ `toi ten la Luong ngoc huy, toi sinh nam 2005`.
3. Kết quả mong đợi: bảng "Thông tin tôi đọc được" (cột Trường · Giá trị). Biểu mẫu của ứng dụng chủ **không** bị thay đổi: widget chỉ hiển thị, việc thực hiện thuộc về phía LLM.

Lưu ý về LLM app hiện tại: nó chỉ trích xuất giá trị cho các trường của biểu mẫu đã đăng ký, nên tin nhắn không chứa giá trị nào (chào hỏi, "ok?") nhận một câu cố định "Đồng chí có thể xem lại phiếu…". Đây là giới hạn của LLM app, không phải lỗi của GovBot.

Chạy nhanh toàn bộ với dữ liệu tạm (tự khởi động cả ba, chạy kiểm thử trình duyệt, rồi dọn dẹp; đọc khóa của LLM app lúc chạy, không in ra):

```
bash scripts/full_flow.sh
```

### Lỗi thường gặp

| Hiện tượng | Nguyên nhân và cách xử lý |
|---|---|
| `502` ở `/api/govbot/token` của ứng dụng chủ | gateway chưa chạy, `GOVBOT_GATEWAY_URL` sai, hoặc `GOVBOT_SECRET_KEY` không thuộc tenant nào (kiểm tra DB mà gateway in ra ở dòng `[database: …]`) |
| `502` ở `/v1/session` của gateway | gateway không tạo được phiên với LLM app: LLM app chưa chạy, `GOVBOT_LLM_SERVICE_KEY` không khớp, hoặc tenant chưa đăng ký biểu mẫu (`tenant list` phải cho `form=5 fields`) |
| `403 origin_not_allowed` | origin của ứng dụng chủ chưa nằm trong tenant: `tenant origin <tenant_id> http://127.0.0.1:8000` |
| Kết quả hiện chữ thay vì bảng | tenant chưa cho phép khối `table`: `tenant blocks <tenant_id> text,table` |
| `[Errno 10048]` khi chạy | cổng đã có tiến trình khác dùng (thường là bản chạy trước chưa tắt) |

## Gateway (GovBot BE)

Dịch vụ riêng mà widget gọi tới (FastAPI). Với mỗi yêu cầu nó kiểm tra: khóa/token → tenant còn hoạt động → origin → giới hạn tần suất → hạn mức ngày → kích thước → quyền sở hữu phiên.
Phản hồi của LLM **không bao giờ được tin**: phải khớp schema của lượt đó (chỉ các block tenant được phép), nếu không widget nhận một block lỗi an toàn.

```
backend ứng dụng chủ ──(khóa bí mật)──► POST /v1/token     cấp token ngắn hạn cho MỘT người dùng đã đăng nhập
widget (trình duyệt)  ──(token)───────► POST /v1/session   {locale} → tạo phiên LLM (widget không mô tả ứng dụng; nếu cần, tenant đăng ký tạm một mô tả)
widget (trình duyệt)  ──(token)───────► POST /v1/upload    MỘT ảnh/tệp (byte thô, mặc định tắt theo tenant) → {fileId}
widget (trình duyệt)  ──(token)───────► POST /v1/chat      {govbotSessionId, inputs:[{type:"text",text}, {type:"image",fileId}]} → envelope đã kiểm tra
```

Khóa bí mật chỉ nằm ở backend ứng dụng chủ; trình duyệt chỉ thấy token (mặc định sống 30 phút, hết hạn thì widget xin token mới qua ứng dụng chủ rồi thử lại một lần).

### Chạy thử

Có thể đặt cấu hình trong file `.env` (xem `.env.example`; biến đặt trong terminal luôn được ưu tiên; `GOVBOT_DB` tương đối được hiểu theo thư mục chứa `.env`, và mỗi lệnh in dòng `[database: ...]` để biết đang dùng cơ sở dữ liệu nào).

```
.venv\Scripts\python -m govbot.gateway tenant add "Sổ tay Đảng viên" --origin http://localhost:8000 --form examples\mockapp-form.json
.venv\Scripts\python -m govbot.gateway key new <tenant_id>        # in khóa bí mật MỘT lần, DB chỉ lưu bản băm
.venv\Scripts\python -m govbot.gateway serve --port 8100
```

Rồi chạy ứng dụng chủ với hai biến môi trường (ứng dụng mẫu: xem README của nó):

```
set GOVBOT_GATEWAY_URL=http://127.0.0.1:8100
set GOVBOT_SECRET_KEY=gb_sk_...
```

Các lệnh quản trị khác: `tenant list | enable | disable | origin | form | blocks | inputs`, `key list | revoke`, `audit` (xem `python -m govbot.gateway --help`).

### Mô tả ứng dụng cho LLM (tùy chọn)

Mặc định gateway **không gửi gì về ứng dụng chủ** cho LLM: kiến thức về ứng dụng (trường, API, request, payload) phải nằm trong cơ sở tri thức của LLM.
Widget cũng không gửi gì như vậy.

Riêng LLM app hiện tại (`CoreGovBotLlm_Service`) vẫn bắt buộc `init` có đúng một biểu mẫu. Chừng nào nó chưa sửa, người quản trị có thể đăng ký **tạm** một tệp
JSON cho tenant (ví dụ: [`examples/mockapp-form.json`](examples/mockapp-form.json)); gateway sẽ chuyển tiếp nó khi tạo phiên:

```
.venv\Scripts\python -m govbot.gateway tenant form <tenant_id> examples\mockapp-form.json
```

Không đăng ký thì `init` không có `formSchemaSummary`: LLM app mới (đã có cơ sở tri thức) chạy bình thường, LLM app hiện tại sẽ từ chối và chat báo `llm_unavailable`.
Có đăng ký thì bảng kết quả dùng nhãn trường và bỏ các trường không đăng ký; không đăng ký thì bảng hiển thị mọi trường LLM trả về (nhãn là khóa trường).

### Ảnh và tệp (tùy chọn, mặc định TẮT)

Một tenant chỉ gửi được chữ (`text`) cho đến khi người quản trị bật thêm `image` và/hoặc `file`:

```
.venv\Scripts\python -m govbot.gateway tenant inputs <tenant_id> text,image,file          # hoặc: tenant add ... --inputs text,image,file
```

Khi được bật, widget hiện nút 📎 (nó hỏi gateway tenant được gửi gì ngay khi mở khung chat) và luồng là:

1. **Tải lên trước:** `POST /v1/upload` với **byte thô** của tệp (không multipart, không base64) và các header `Authorization`, `X-Govbot-Session`, `X-Filename` (mã hóa %), `Content-Type`. Gateway trả `{fileId, kind, mime, name, size}`.
2. **Chat chỉ mang id:** `inputs: [{"type":"image","fileId":"up_..."}, {"type":"text","text":"đây là CCCD"}]`. Byte của tệp không bao giờ nằm trong yêu cầu chat.

Gateway kiểm tra: loại tệp theo **nội dung** (PNG, JPEG, PDF), không tin đuôi tệp; `Content-Type` khai báo phải khớp nội dung; tenant phải được phép loại đó; giới hạn kích thước một tệp (5 MB), số tệp và tổng dung lượng mỗi phiên (10 tệp, 20 MB), tần suất tải lên (10/phút/phiên). Tệp chỉ thuộc **đúng phiên đã tải lên** (người dùng/tenant khác dùng id đó đều bị từ chối) và bị xóa khi phiên hết hạn. Nhật ký chỉ ghi loại, MIME và kích thước, không ghi tên hay nội dung tệp.

**Gateway chuyển tệp cho LLM app nhúng thẳng (base64):** mỗi lượt có ảnh/tệp, gateway đọc byte từ bảng `uploads` của chính nó rồi gửi trong `attachments` (`{kind, mime, name, data}`); LLM app không đọc kho của gateway. LLM app (`CoreGovBotLlm_Service`) dùng mô hình thị giác chép nội dung ảnh/PDF thành chữ, rồi chạy cùng bước trích xuất và kiểm tra bằng chứng như với chữ gõ; giá trị lấy từ tệp có `source: "image"` hoặc `"file"`. Lượt chỉ có ảnh (không có chữ) vẫn hợp lệ. Nếu một LLM app khác không hỗ trợ `attachments` (`supports_attachments = False`), gateway trả lời ngay "Trợ lý AI chưa đọc được ảnh hoặc tệp…" thay vì âm thầm bỏ tệp. Lưu ý: tệp chưa được mã hóa khi lưu và chưa che thông tin cá nhân trước khi gửi (M6); đọc ảnh có thể chậm hơn chữ, nên tăng `GOVBOT_LLM_TIMEOUT` nếu cần.

### Biến môi trường

| Biến | Ý nghĩa | Mặc định |
|---|---|---|
| `GOVBOT_SIGNING_KEY` | Khóa ký token (≥ 32 ký tự). Không đặt thì dùng khóa ngẫu nhiên và mọi token mất hiệu lực khi khởi động lại | — |
| `GOVBOT_DB` | Tệp SQLite (tenant, khóa, phiên, nhật ký) | `data/gateway.db` |
| `GOVBOT_ENV_FILE` | Đường dẫn file `.env` (mặc định tìm `.env` gần nhất từ thư mục hiện tại trở lên) | — |
| `GOVBOT_TOKEN_TTL` / `GOVBOT_SESSION_TTL` | Thời gian sống của token / phiên (giây) | 1800 / 28800 |
| `GOVBOT_SESSION_RATE` | Số lượt chat mỗi phút cho một phiên | 30 |
| `GOVBOT_LLM_URL` | Địa chỉ LLM app (`CoreGovBotLlm_Service`), ví dụ `http://127.0.0.1:8010` | để trống = LLM giả (stub) |
| `GOVBOT_LLM_SERVICE_KEY` | Giá trị `GOVBOT_SERVICE_KEY` của LLM app (gửi dạng `Authorization: Bearer`). Bắt buộc khi đặt `GOVBOT_LLM_URL` | — |
| `GOVBOT_MAX_UPLOAD` / `GOVBOT_UPLOAD_RATE` | Kích thước tối đa một tệp tải lên (byte) / số lượt tải lên mỗi phút cho một phiên | 5242880 / 10 |
| `GOVBOT_LLM_TIMEOUT` | Số giây chờ LLM app trước khi trả block lỗi có thể thử lại | 60 |

Mỗi tenant có thêm: danh sách origin được phép, danh sách block được phép (mặc định `text,table`), danh sách loại đầu vào được phép (mặc định `text`), mô tả ứng dụng cho LLM (tùy chọn), giới hạn yêu cầu/phút và hạn mức lượt chat/ngày.

### Nối với LLM app

Gateway gọi `POST /api/v1/init` và `POST /api/v1/chat` của `CoreGovBotLlm_Service` (`src/govbot/gateway/llm_http.py`). LLM app có hợp đồng riêng (một biểu mẫu mỗi phiên, tùy chọn là chuỗi, đầu vào `userMessage`, khối trả về chỉ có `text`/`items`, hành động `fill_fields` không có id/giá trị), nên gateway **dịch hai chiều** thay vì sửa LLM app. Kết quả sau khi dịch vẫn phải qua kiểm tra schema chặt của từng lượt.

Vì widget chỉ hiển thị, chỉ những gì **nhìn thấy được** mới đi tiếp:

| LLM app trả về | Widget nhận được |
|---|---|
| `text` | `text` |
| `question {text}` | `text` |
| `field_proposal {items[{field_key,value,source}]}` | `table` "Thông tin tôi đọc được" (cột Trường · Giá trị, nhãn lấy từ mô tả đã đăng ký; tenant không cho phép `table` thì nhận dạng `text`) |
| `confirm {text}` và mọi `actions` (`fill_fields`...) | **bị bỏ**: phía GovBot không áp dụng gì nên không có gì để xác nhận |
| Phiên LLM hết hạn / LLM app khởi động lại | gateway tạo lại phiên từ yêu cầu `init` đã lưu rồi thử lại một lần |

Ghi chú: LLM app hiện tại chỉ **đề xuất** (chưa tự thực hiện qua API của ứng dụng chủ), nên người dùng thấy những gì nó hiểu được trong bảng và ứng dụng chủ chưa thay đổi gì. Phần LLM tự thực hiện bằng cơ sở tri thức nằm ngoài repo này.

Chạy toàn bộ luồng bằng mô hình thật, cần `.env` của LLM app đã điền cả hai khóa (script đọc `GOVBOT_SERVICE_KEY` lúc chạy, không in ra, đăng ký mô tả ứng dụng mẫu cho tenant tạm và tự dọn dẹp):

```
bash scripts/full_flow.sh
```

### Mã lỗi (`{"error": {"code", "message", "retryAfter"?}}`)

| HTTP | `code` |
|---|---|
| 401 | `unauthorized`, `invalid_api_key`, `token_invalid`, `token_expired` |
| 403 | `tenant_disabled`, `origin_required`, `origin_not_allowed` |
| 404 | `session_not_found` (không tồn tại, hết hạn, hoặc thuộc người dùng/tenant/origin khác) |
| 403 | thêm `input_not_allowed` (tenant chưa được bật loại đầu vào đó) |
| 413 / 422 | `payload_too_large` / `invalid_request` (có thuộc tính lạ, quá dài, sai kiểu, thiếu `inputs`, nhãn đầu vào chưa tồn tại, `fileId` không thuộc phiên); `session_upload_limit` (413) |
| 415 | `unsupported_type` (không phải PNG/JPEG/PDF theo nội dung), `type_mismatch` (nội dung không khớp `Content-Type`) |
| 429 | `rate_limited` (kèm `Retry-After`), `quota_exceeded` |
| 502 | `llm_unavailable` khi tạo phiên. Khi đang chat, lỗi LLM trả về **block `error` có thể thử lại** (HTTP 200) |

### Đã có và chưa có

- Đã có: khóa lưu dạng băm; token ký HMAC; kiểm tra origin theo tenant và CORS chỉ cho origin đã đăng ký; giới hạn theo tenant và theo phiên; hạn mức ngày; giới hạn kích thước; chặn dò khóa; không cache; tắt `/docs`; phiên gắn với đúng một người dùng/tenant/origin; kiểm tra đầu ra LLM; nhật ký **không lưu nội dung tin nhắn** (chỉ độ dài, nhãn đầu vào, cờ nghi ngờ injection, loại block, thời gian), PII bị che nếu có trong thông báo lỗi; cơ sở dữ liệu của phiên bản cũ tự được nâng cấp.
- Chưa có (kế hoạch): nhãn đầu vào cho giọng nói; quét mã độc/che PII trong tệp (M6); thử lại một lần khi đầu ra sai; che PII trước khi gửi cho LLM và bộ kiểm thử injection (M6); giới hạn tần suất dùng chung nhiều tiến trình (hiện trong bộ nhớ, chạy một tiến trình).
- Lưu ý: kiểm tra origin chỉ chặn trình duyệt; client không phải trình duyệt có thể tự đặt header `Origin`. Lớp bảo vệ thật là token ngắn hạn do backend ứng dụng chủ cấp.

## Cấu trúc

```
src/govbot/
  schema/    blocks.py envelope.py llm_contract.py export.py                <- hợp đồng (nguồn chân lý)
             json/*.schema.json                                           <- JSON Schema xuất ra (có kiểm tra "lỗi thời" trong test)
  fixtures/  valid.json invalid.json                                      <- ví dụ phản hồi hợp lệ / phải bị từ chối
  web/       widget.js        <- <govbot-widget> (Shadow DOM), điểm vào: init({ gateway, transport, container, isActive })
             core.js          <- logic thuần (không DOM): kiểm tra phản hồi, phiên hội thoại
             blocks.js        <- bộ hiển thị block (escape mọi chuỗi) · styles.js: CSS · gallery.html: thư viện block
             demo-transport.js<- chế độ demo cục bộ (khi chưa cấu hình gateway): chỉ nhắc lại nội dung đã nhận
             http-transport.js<- kênh HTTP tới gateway thật: xin token từ ứng dụng chủ, tạo phiên, gửi từng lượt, làm mới khi hết hạn
  gateway/   app.py config.py store.py security.py llm.py llm_http.py __main__.py   <- GovBot BE: /v1/token /v1/session /v1/upload /v1/chat + dòng lệnh quản trị
  host.py                                                                 <- mount(app) phục vụ widget; fetch_token(...) lấy token từ gateway (chạy ở backend ứng dụng chủ)
  gallery.py                                                              <- chạy thư viện block
examples/    mockapp-form.json                                            <- ví dụ mô tả ứng dụng để đăng ký cho tenant
scripts/     full_flow.sh                                                 <- chạy toàn bộ chuỗi với LLM app và mô hình thật
tests/       test_contract.py test_host.py test_gateway.py test_llm_http.py test_uploads.py  js/core.test.mjs js/http-transport.test.mjs js/files.test.mjs  e2e_widget.py e2e_gateway.py e2e_files.py e2e_full.py
docs/        sequence-diagram.md
```

## Hợp đồng

- **Phong bì phản hồi** `Envelope`: `{ v, turn_id, blocks[], meta }`. Phần LLM trả về là `LlmOutput` (chỉ `blocks`); gateway tự thêm `v`, `turn_id`, `meta`. **Không có `actions`**: widget không thực hiện gì.
- **4 block:** `text`, `table` (LLM tạo ra), `status`, `error` (do GovBot tạo). `table`: `title?`, `columns` (1–12), `rows` (≤ 100 dòng, mỗi dòng đúng bằng số cột, ô là chuỗi ≤ 500 ký tự, không HTML). Thêm loại phản hồi mới = thêm một lớp vào `schema/blocks.py`.
- **Đầu vào gắn nhãn** (widget → gateway → LLM): `inputs: [{ "type": "text", "text": "..." }, { "type": "image", "fileId": "up_..." }, { "type": "file", "fileId": "up_..." }]` (1–5 phần). Ví dụ: `toi ten la Luong ngoc huy, toi sinh nam 2005`. `image`/`file` chỉ mang id của tệp đã tải lên phiên (`POST /v1/upload`). Giọng nói sẽ thêm nhãn mới vào cùng danh sách này.
- Quy tắc an toàn nằm ngay trong schema: không có thuộc tính lạ; giới hạn độ dài và số lượng; mọi chuỗi được escape khi hiển thị; nhãn đầu vào chưa tồn tại bị từ chối.
- `output_json_schema(allowed_blocks)` dựng `requiredOutputSchema` cho từng lượt, giới hạn các loại block được phép.
- Hợp đồng GovBot BE ↔ LLM (`InitRequest/Response`, `ChatRequest/Response`) dùng camelCase (`sessionId`, `requiredOutputSchema`, ...).

## Tài liệu

- [`docs/sequence-diagram.md`](docs/sequence-diagram.md): sơ đồ tuần tự giữa ứng dụng chủ, GovBot FE/BE và LLM; hợp đồng `init` và `chat`; phân chia trách nhiệm.

## Trạng thái và kế hoạch

1. **M0 — Hợp đồng: ĐÃ XONG.** Mô hình Pydantic + JSON Schema của phong bì phản hồi và các block (có `v` để quản lý phiên bản), fixtures hợp lệ và không hợp lệ, thư viện block.
2. **M1 — Widget: ĐÃ XONG.** Khung chat trong Shadow DOM, kiểm tra mọi phản hồi trước khi hiển thị (cùng luật với Python, có test đối chiếu), chế độ demo.
3. **M2 — Gateway: ĐÃ XONG.** Tenant và API key (lưu băm), token ngắn hạn, kiểm tra origin + CORS, giới hạn tần suất/hạn mức, nhật ký không chứa nội dung, kiểm tra đầu ra LLM theo schema từng lượt, kênh HTTP của widget (tự làm mới token/phiên), `fetch_token` cho backend ứng dụng chủ, dòng lệnh quản trị.
4. **M3 — Nối LLM app thật: ĐÃ XONG.** Gateway gọi `/api/v1/init` và `/api/v1/chat`, dịch hợp đồng hai chiều, đăng ký mô tả ứng dụng theo tenant. **Tái cấu trúc "widget chỉ là giao diện"**: bỏ adapter, hành động, cổng xác nhận; đầu vào gắn nhãn; phản hồi chỉ `text`/`table`. Kiểm chứng bằng trình duyệt thật với LLM app và mô hình thật.
5. **M4 — Ảnh, tệp và giọng nói:** phía GovBot cho ảnh/tệp **ĐÃ XONG** (nhãn `image`/`file`, `POST /v1/upload`, kiểm tra theo nội dung, bật theo tenant, nút 📎); LLM app đọc ảnh/PDF **ĐÃ XONG** (mô hình thị giác chép thành chữ rồi trích xuất); còn giọng nói.
6. **M5 — Thêm các loại phản hồi** theo nhu cầu (mỗi loại một block có schema riêng).
7. **M6 — Củng cố bảo mật** (che PII, kiểm thử injection, xoay vòng khóa, bộ đánh giá tiếng Việt).

Phần LLM tự thực hiện trên ứng dụng chủ bằng cơ sở tri thức (API, request, payload) thuộc đội LLM, không thuộc repo này.
