# Hướng dẫn nền tảng (TV5) – đọc trước khi code

Tài liệu này mô tả những gì **đã có sẵn** để cả nhóm dùng chung. Làm theo đúng hướng dẫn thì code của bạn tự đạt các yêu cầu CSDL và qua được CI.

## 1. Cấu trúc settings
| File | Dùng khi | Ai sửa |
|---|---|---|
| `config/settings/base.py` | Chung cho mọi môi trường (danh sách app, middleware, template) | TV4 (các bạn khác thêm app vào `INSTALLED_APPS` thì ghi rõ trong PR) |
| `config/settings/dev.py` | Chạy trên máy, chạy test (SQLite) | TV4 |
| `config/settings/production.py` | Site staging trên Azure | TV4 (phần web), TV5 (phần CSDL) |
| `config/settings/database.py` | Kết nối MySQL production, khóa mã hóa cột | TV5 |

Production **từ chối khởi động** nếu: thiếu biến CSDL, user CSDL là `root`/`admin`, mật khẩu CSDL < 20 ký tự, thiếu `FIELD_ENCRYPTION_KEY`. Kết nối MySQL luôn dùng TLS và kiểm tra chứng chỉ + hostname (`VERIFY_IDENTITY`).

**Không bao giờ** ghi mật khẩu, khóa hay token vào code. Production đọc mọi bí mật từ biến môi trường (lấy từ Azure Key Vault).

**Thêm biến môi trường bắt buộc mới** (ví dụ `DJANGO_ADMIN_URL`): khai báo tên + giá trị giả vào `deploy/staging.env.example` trong cùng PR và tag TV5. CI nạp `config.settings.production` với đúng danh sách này, nên thiếu khai báo thì PR đỏ. TV5 cấu hình giá trị thật trên Azure **trước khi merge**; nếu không, bước job migrate của deploy sẽ lỗi và site giữ bản cũ.

## 2. Mã hóa dữ liệu nhạy cảm trong CSDL (DR-10)
Dùng cho mọi giá trị bí mật phải lưu được và đọc lại được (ví dụ khóa TOTP của TV2). **Không dùng cho mật khẩu** (mật khẩu dùng Argon2 của Django, không giải mã được).

```python
from dbsec.crypto import DecryptionError, decrypt_text, encrypt_text

device.encrypted_secret = encrypt_text(secret)      # lưu chuỗi đã mã hóa (TextField)
try:
    secret = decrypt_text(device.encrypted_secret)
except DecryptionError:
    # sai khóa hoặc dữ liệu bị sửa: coi như xác thực thất bại, KHÔNG để lỗi 500
    return False
```
Mỗi lần mã hóa cho ra chuỗi khác nhau; sửa một ký tự của chuỗi mã hóa là `decrypt_text` báo lỗi.

## 3. Quyền CSDL: bảng mới tự được cấp quyền (DR-03, DR-07)
Website chạy bằng tài khoản **`fruitshop_team_app`**, chỉ có quyền thao tác dữ liệu (SELECT/INSERT/UPDATE/DELETE) trên từng bảng, **không** có quyền tạo/sửa/xóa bảng. Migration chạy bằng tài khoản khác.

Mỗi lần deploy, lệnh `manage.py release` (chạy trong job migrate) sẽ: `migrate` → cấp lại quyền cho **mọi bảng đang có** theo chính sách trong `dbsec/privileges.py` → in báo cáo bảo mật CSDL.

| Chính sách | Bảng | Quyền |
|---|---|---|
| Mặc định | mọi bảng mới của bạn | SELECT, INSERT, UPDATE, DELETE |
| Chỉ ghi thêm (lịch sử không sửa được) | `audit_auditevent`, `django_admin_log`, `orders_orderitem` | SELECT, INSERT |
| Không xóa | `auth_user`, `orders_order` | SELECT, INSERT, UPDATE |
| Chỉ đọc | `django_migrations`, `django_content_type`, `auth_permission` | SELECT |

Bạn **không cần viết lệnh GRANT**. Nếu bảng của bạn cần chính sách khác (ví dụ chỉ ghi thêm), mở PR sửa `dbsec/privileges.py` và nhờ TV5 review. Tên bảng Django = `<tên app>_<tên model viết thường>`, ví dụ app `audit` model `AuditEvent` → `audit_auditevent`; TV1/TV3 đặt đúng tên app/model như trong bảng trên.

Xem trước câu lệnh cấp quyền trên máy:
```bash
DB_APP_USER=demo DB_NAME=demo python manage.py grant_runtime_privileges --dry-run
```

## 4. CI – PR của bạn phải qua các bước này
| Bước | Kiểm tra | Hay lỗi vì |
|---|---|---|
| Django checks | `manage.py check`, `makemigrations --check` | Sửa model mà **quên chạy `makemigrations` và commit file migration** |
| Tests | `manage.py test` | Test của mình hoặc người khác bị hỏng |
| Static checks | `scripts/static_checks.py` (TV4 viết) | Dùng `.raw(`, `|safe`, `mark_safe`, `csrf_exempt`, `eval` |
| pip-audit | Thư viện có lỗ hổng | Thêm thư viện cũ |
| Bandit | Lỗi bảo mật mức Medium/High trong Python | Mật khẩu viết cứng, `subprocess` với shell, SQL ghép chuỗi |
| Semgrep | Luật Django, Python, bí mật lộ | Ghép chuỗi SQL, tắt CSRF, khóa/token trong code |

**Thêm thư viện mới:** thêm vào `requirements.txt` rồi nhờ TV5 sinh lại `requirements.lock` (có hash). Docker chỉ cài thư viện có trong file lock.

## 5. Deploy – làm tới đâu lên cloud tới đó
Mỗi lần merge vào `main`: CI → build image → **job migrate** (migrate + cấp quyền bằng tài khoản migrate) → cập nhật website → kiểm tra `/healthz` và phiên bản ở trang chủ. Migration lỗi thì **website giữ phiên bản cũ**, không bị hỏng giữa chừng.

- Site staging: xem tab **Actions** → lần chạy "Deploy to staging" mới nhất → dòng `Deployed <commit> to https://...`.
- Lỗi deploy: xem log bước bị đỏ, sửa trên nhánh mới, mở PR.
- Không tự chạy `migrate` trên Azure, không sửa trực tiếp tài nguyên Azure.

## 6. Quy tắc migration
- Mỗi thay đổi model: `python manage.py makemigrations <app>` và commit file migration **trong cùng PR**.
- Ràng buộc dữ liệu (CHECK, UNIQUE) đặt trong `Meta.constraints` của model để nằm trong migration (DR-11).
- Không sửa file migration đã merge; cần đổi thì tạo migration mới.
