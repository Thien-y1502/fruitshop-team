# Phần báo cáo TV5 – Bảo mật CSDL và triển khai

Bản nháp nội dung để TV4 ghép vào báo cáo Word. Số liệu lấy từ hệ thống staging thật (log job trên Azure Log Analytics). Các dòng của thành viên khác trong bảng 10/10 do người đó bổ sung minh chứng.

## 1. Kiến trúc CSDL
- Azure Database for MySQL Flexible Server **8.4.11**, chỉ có IP private trong mạng ảo, không có endpoint public; NSG chỉ mở cổng 3306 từ subnet ứng dụng.
- Database riêng của nhóm: `fruitshop_team`.
- **Hai tài khoản tách biệt:**

| Tài khoản | Dùng bởi | Quyền | Mật khẩu |
|---|---|---|---|
| `fruitshop_team` (migrate) | Job `fruitshop-team-migrate`, chỉ chạy khi deploy | Toàn quyền **trong** `fruitshop_team` (tạo bảng, cấp quyền) | Key Vault, chỉ identity của job migrate đọc được |
| `fruitshop_team_app` (ứng dụng) | Website | Chỉ DML theo từng bảng (bảng dưới) | Key Vault, chỉ identity của website đọc được |

Website **không có** mật khẩu của tài khoản migrate: kể cả bị chiếm quyền, kẻ tấn công cũng không tạo/xóa được bảng hay tự nâng quyền.

## 2. Quyền thực tế của tài khoản ứng dụng (minh chứng DR-03, DR-07)
Kết quả lệnh `manage.py db_security_report` chạy bằng chính tài khoản của website:

```
current user: fruitshop_team_app@%
connection TLS: TLSv1.3
version = 8.4.11-azure
require_secure_transport = ON
tls_version = TLSv1.2,TLSv1.3
local_infile = OFF
sql_mode = STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION
transaction_isolation = READ-COMMITTED
GRANT USAGE ON *.* TO `fruitshop_team_app`@`%`
GRANT SELECT, INSERT, UPDATE, DELETE ON `fruitshop_team`.`auth_group_permissions` TO `fruitshop_team_app`@`%`
GRANT SELECT, INSERT, UPDATE, DELETE ON `fruitshop_team`.`auth_group` TO `fruitshop_team_app`@`%`
GRANT SELECT ON `fruitshop_team`.`auth_permission` TO `fruitshop_team_app`@`%`
GRANT SELECT, INSERT, UPDATE, DELETE ON `fruitshop_team`.`auth_user_groups` TO `fruitshop_team_app`@`%`
GRANT SELECT, INSERT, UPDATE, DELETE ON `fruitshop_team`.`auth_user_user_permissions` TO `fruitshop_team_app`@`%`
GRANT SELECT, INSERT, UPDATE ON `fruitshop_team`.`auth_user` TO `fruitshop_team_app`@`%`
GRANT SELECT, INSERT ON `fruitshop_team`.`django_admin_log` TO `fruitshop_team_app`@`%`
GRANT SELECT ON `fruitshop_team`.`django_content_type` TO `fruitshop_team_app`@`%`
GRANT SELECT ON `fruitshop_team`.`django_migrations` TO `fruitshop_team_app`@`%`
GRANT SELECT, INSERT, UPDATE, DELETE ON `fruitshop_team`.`django_session` TO `fruitshop_team_app`@`%`
```

Nhận xét: không có quyền ở mức `*.*` (chỉ `USAGE` = không quyền gì), không `ALL`, không `CREATE/ALTER/DROP`, không `GRANT OPTION`, không `FILE/PROCESS/SUPER`. Bảng nhật ký quản trị chỉ ghi thêm; bảng người dùng không xóa được; bảng migration chỉ đọc. Bảng do các thành viên khác tạo sau này được job migrate tự cấp quyền theo cùng chính sách (`dbsec/privileges.py`).

## 3. Đối chiếu Top 10 lỗ hổng CSDL (bài giảng mục 5.4.2)

| # | Lỗ hổng | Biện pháp | Người phụ trách | Minh chứng |
|---|---|---|---|---|
| 1 | Mật khẩu yếu/ngầm định | Không dùng root/tài khoản quản trị; mật khẩu ngẫu nhiên 256 bit trong Key Vault; settings từ chối user `root/admin/azure_superuser` và mật khẩu < 20 ký tự | TV5 | `config/settings/database.py`, test `DatabaseSettingsTests` |
| 2 | Chèn mã SQL | ORM tham số hóa, kiểm tra tĩnh cấm raw SQL; ở tầng CSDL, tài khoản ứng dụng không có DDL nên SQLi không phá được cấu trúc | TV4 | *(TV4 bổ sung)* |
| 3 | Đặc quyền quá mức | Tách tài khoản migrate/ứng dụng; quyền DML theo bảng; bảng lịch sử chỉ ghi thêm | TV5 | Mục 2 ở trên |
| 4 | Tính năng thừa | `local_infile = OFF`; tài khoản ứng dụng không có FILE/PROCESS/SUPER | TV5 | Mục 2 ở trên |
| 5 | Cấu hình lỗi | `require_secure_transport = ON`, TLS 1.2/1.3, sql_mode STRICT, READ-COMMITTED; cấu hình bằng script lặp lại được | TV5 | Mục 2 ở trên |
| 6 | Tràn bộ đệm | Giới hạn kiểu/độ dài đầu vào trước khi tới CSDL | TV3 | *(TV3 bổ sung)* |
| 7 | Leo thang đặc quyền | CSDL: không GRANT OPTION, không CREATE ROUTINE/TRIGGER; ứng dụng: chặn staff tự nâng quyền | TV2 | Mục 2 + *(TV2 bổ sung phần ứng dụng)* |
| 8 | Từ chối dịch vụ | CSDL không có IP public; giới hạn đăng nhập/đăng ký; dọn session hằng ngày | TV1 | *(TV1 bổ sung)* |
| 9 | Không vá | MySQL 8.4.11 do Azure vá; Django 5.2.18; pip-audit trong CI chặn thư viện có lỗ hổng | TV5 | CI "Security scans", `requirements.lock` |
| 10 | Dữ liệu không mã hóa | Đường truyền TLS 1.3 có kiểm tra chứng chỉ + hostname (`VERIFY_IDENTITY`); lưu trữ được Azure mã hóa; cột nhạy cảm mã hóa Fernet (`dbsec/crypto.py`) | TV5 | `connection TLS: TLSv1.3`, test `CryptoTests` |

## 4. Mã hóa cột (DR-10)
`dbsec/crypto.py` dùng Fernet (AES-128-CBC + HMAC-SHA256) của thư viện `cryptography`. Mỗi lần mã hóa cho chuỗi khác nhau (IV ngẫu nhiên); sửa 1 ký tự hoặc dùng sai khóa thì giải mã báo `DecryptionError` để nơi gọi từ chối an toàn. Khóa 32 byte lưu trong Key Vault, tách khỏi `SECRET_KEY`.

## 5. Triển khai và chuỗi cung ứng (SR-20, DR-09)
- **Image:** Dockerfile nhiều tầng; image gốc `python:3.13-slim` ghim theo digest SHA-256; thư viện cài với `--require-hashes` từ `requirements.lock` (mã băm cho mọi gói, kể cả phụ thuộc gián tiếp); chạy bằng user `appuser` (UID 10001); thư mục ứng dụng chỉ đọc.
- **CI trên mọi Pull Request:** `manage.py check`, kiểm tra migration, test, pip-audit, Bandit (Medium/High), Semgrep (Django, Python, bí mật).
- **Deploy tự động khi merge vào `main`:** CI → build và đẩy image lên ACR → **job migrate** (migrate + cấp lại quyền + báo cáo bảo mật CSDL) → cập nhật website → kiểm tra `/healthz` và phiên bản. Migration lỗi thì website giữ phiên bản cũ.
- **GitHub ↔ Azure không dùng mật khẩu:** đăng nhập bằng OIDC; Azure chỉ chấp nhận token từ nhánh `main` của repo nhóm; identity của GitHub chỉ có quyền đẩy image, cập nhật website staging và chạy job migrate.

## 6. Kết quả kiểm thử phần TV5
- 15 test tự động (`dbsec/tests.py`): mã hóa/giải mã, chống sửa đổi, sai khóa, chính sách quyền, lệnh cấp quyền không sinh DDL, settings từ chối cấu hình yếu.
- CI: Tests, Security scans đều đạt; pip-audit 0 lỗ hổng; Bandit 0 Medium/High; Semgrep 0 phát hiện.
