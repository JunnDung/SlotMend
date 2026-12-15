# Kiểm tra giấy phép & phụ thuộc — SlotMend v1.0

SlotMend được phát hành theo giấy phép **MIT** ([LICENSE](../LICENSE)).

Tất cả thư viện phụ thuộc trực tiếp và gián tiếp chính đều sử dụng giấy phép mã nguồn mở tương thích MIT (MIT, BSD-2-Clause, BSD-3-Clause, Apache-2.0), không chứa giấy phép copyleft mạnh (GPL/AGPL).

## Phụ thuộc chạy ứng dụng (Runtime)

| Gói | Phiên bản đã kiểm tra | Giấy phép | Mục đích |
|---|---|---|---|
| `fastapi` | 0.168.1 | MIT | Web framework REST cục bộ trên `127.0.0.1` |
| `uvicorn` | 0.57.0 | BSD-3-Clause | ASGI server cục bộ |
| `pydantic` | 2.14.4 | MIT | Khóa hợp đồng dữ liệu và xác thực schema |
| `icalendar` | 6.3.2 | BSD-2-Clause | Đọc và xuất bản sao `.ics` theo RFC 5545 |
| `tzdata` | 2026.6 | Apache-2.0 | Cơ sở dữ liệu múi giờ IANA trên Windows/CI |
| `httpx` | 0.29.0 | BSD-3-Clause | Gọi tùy chọn Ollama cục bộ (`127.0.0.1:11434`) |
| `python-multipart` | 0.0.34 | Apache-2.0 | Nhận tệp `.ics` tải lên cục bộ |
| `starlette` | 1.10.0 | BSD-3-Clause | Nền tảng HTTP của FastAPI |
| `anyio` | 4.16.0 | MIT | Lớp bất đồng bộ |
| `python-dateutil` | 4.0.0 | BSD-3-Clause | Hỗ trợ khai triển `RRULE` & phân tích thời gian |
| `cryptography` | 46.0.7 | Apache-2.0 / BSD-3-Clause | Mã hóa cục bộ AES-256-GCM + PBKDF2 cho sao lưu `.smbak` |

## Phụ thuộc phát triển & kiểm thử (Dev)

| Gói | Phiên bản đã kiểm tra | Giấy phép |
|---|---|---|
| `pytest` | 8.4.2 | MIT |
| `ruff` | 0.17.7 | MIT |
| `mypy` | 1.20.2 | MIT |
| `build` | 1.6.1 | MIT |
| `hatchling` | 1.33.0 | MIT |

## Tham khảo thiết kế (không sao chép mã nguồn)

- **SnapCal**, **Selko**, và **RFC 5546 (iCalendar/iTIP)** chỉ được tham khảo về tư duy tách hàng đợi duyệt an toàn, riêng tư cục bộ, bảo toàn `UID` và tăng `SEQUENCE`. Không sao chép nguyên mã nguồn từ bất kỳ kho nào.
