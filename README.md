# DropInGovBot_Service — GovBot (widget + gateway)

**GovBot** là trợ lý ảo dạng "cắm vào là chạy" (drop-in): một ứng dụng chủ (host app) cài gói GovBot, khởi tạo một lần,
và biểu tượng GovBot xuất hiện trong ứng dụng để giúp người dùng điền biểu mẫu và được hướng dẫn đến bước nộp hồ sơ.

## Repo này là gì — và không phải là gì

Repo này là **ứng dụng GovBot**, gồm hai phần:

| Phần | Vai trò |
|---|---|
| **GovBot FE** (`@govbot/widget`) | Widget giao diện cài qua npm/CDN. Hiển thị khung chat và chỉ hiển thị các *block* đã định nghĩa sẵn (text, field_proposal, question, confirm, ...). Thực hiện hành động (điền trường, chuyển bước, nộp) thông qua *adapter* của ứng dụng chủ. |
| **GovBot BE** (gateway) | Dịch vụ backend riêng: kiểm tra API key/token, nguồn gốc (origin), hạn mức, bảo mật (che dữ liệu nhạy cảm, chống prompt injection, nhật ký), dựng `requiredOutputSchema`, kiểm tra lại kết quả trả về rồi mới gửi cho widget. |

**Repo này KHÔNG chứa LLM.** Ứng dụng LLM là một **repo riêng**. GovBot BE chỉ gọi LLM qua hai API bắt buộc:

- `POST /api/v1/init`: tạo `sessionId` cùng thông tin khởi tạo và các luật (rules) nếu cần.
- `POST /api/v1/chat`: gửi lượt hội thoại (`input` của người dùng + `requiredOutputSchema`) và nhận JSON đúng schema.

Ứng dụng chủ **không bao giờ** gọi LLM trực tiếp và không giữ khóa LLM.

```
Ứng dụng chủ (mockapp) ── cài @govbot/widget ──►  GovBot FE ──►  GovBot BE (repo này) ──►  LLM app (repo riêng)
  + adapter (formBridge)                           (render block)   (bảo mật, schema)        /api/v1/init, /api/v1/chat
```

Ứng dụng chủ mẫu dùng để thử nghiệm: repo `MockAppForGovBot_Service` (thư mục `app/`).

## Tài liệu

- [`docs/sequence-diagram.md`](docs/sequence-diagram.md): sơ đồ tuần tự giữa Mock App, GovBot FE/BE và LLM; hợp đồng `init` và `chat`; phân chia trách nhiệm.

## Trạng thái và kế hoạch

Hiện repo mới có tài liệu thiết kế. Các bước xây dựng dự kiến:

1. **M0 — Hợp đồng:** JSON Schema của phong bì phản hồi và các block (có `v` để quản lý phiên bản), sinh kiểu TypeScript/Pydantic, trang fixtures hiển thị mọi block (chưa cần LLM).
2. **M1 — Widget:** khung chat, bộ hiển thị block, giao diện adapter, bộ thực thi hành động có bước xác nhận của người dùng.
3. **M2 — Gateway:** tenant và API key, cấp token phiên ngắn hạn, kiểm tra origin, giới hạn tần suất, nhật ký; `/v1/chat` trả phản hồi giả.
4. **M3 — Nối LLM (văn bản):** gọi `/api/v1/init` và `/api/v1/chat`, kiểm tra kết quả theo schema + thử lại một lần, văn bản → `field_proposal` → xác nhận → điền biểu mẫu.
5. **M4 — Ảnh và giọng nói.**
6. **M5 — Hướng dẫn đến bước nộp** (tiến độ, lỗi theo trường, bước tiếp theo).
7. **M6 — Củng cố bảo mật** (che PII, kiểm thử injection, xoay vòng khóa, bộ đánh giá tiếng Việt).

Về sau: cơ sở tri thức (`info_card`) và tách nhiều agent; hợp đồng phản hồi giữ nguyên nên widget không phải sửa.
