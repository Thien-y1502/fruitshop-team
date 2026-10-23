# TV2 – Bàn giao sau sửa lỗi review

Ngày: 23/10/2026 (Asia/Saigon). Nhánh: `tv2/quan-tri-mfa`.

## Thay đổi đã hoàn thành

| Lỗi review | Cách sửa | Kiểm tra |
|---|---|---|
| R1: log MFA bị bỏ qua | `config/settings/base.py` cấu hình logger `security.mfa` ở INFO, console handler INFO, không propagate để tránh log trùng | Gắn handler kiểm tra đầu ra với cấu hình thật, không dùng `assertLogs` để tự nâng mức logger |
| R2: tự đổi mật khẩu thiếu audit | `SecureAdminSite` dùng `AdminPasswordChangeView`; chỉ sau khi đổi thành công mới phát `admin_password_changed`, chỉ có ID; xóa proof MFA để yêu cầu xác thực lại | POST hợp lệ phát đúng một sự kiện; mật khẩu cũ sai không phát; phiên cũ không mở được admin, mật khẩu mới + TOTP đăng nhập được |
| R3: mật khẩu vừa đặt không đăng nhập được | Thêm validator tối đa 128, cấu hình chung tối thiểu 12, không phổ biến/toàn số; các form tạo/đổi/reset của Django cùng dùng chính sách này | Kiểm tra 11/12/128/129 ký tự, các endpoint admin, form reset và đăng nhập thật với mật khẩu 128 ký tự |
| R4: role đơn không xem được dòng đơn | Thêm `orders.view_orderitem` cho role orders và manager | Các role này xem được inline nhưng vẫn không thêm/sửa/xóa; support/inventory không có quyền xem |
| R5: SECRET_KEY ngắn vẫn khởi động production | Từ chối khóa thiếu hoặc ngắn hơn 50 ký tự bằng `ImproperlyConfigured`, không đưa giá trị khóa vào lỗi | Kiểm tra thiếu/5/49 ký tự bị từ chối và 50 ký tự được chấp nhận, không kết nối MySQL |

Không thêm app/model/service giả cho TV1/TV3. Chính sách mật khẩu trên dùng cơ chế validators của Django; TV1 tiếp tục phụ trách Argon2 và áp dụng chính sách vào các endpoint tùy chỉnh. Gọi ORM trực tiếp để tạo/đổi mật khẩu không tự chạy validators.

Role đã được cấp trước khi sửa cần chạy lại `set_staff_role USER_ID orders` hoặc `manager` sau khi tích hợp/migrate TV3 để cập nhật quyền group. Chưa có app TV3 thì lệnh tiếp tục từ chối cấp quyền thiếu.

## Kiểm tra thực tế

- 120/120 test thường đạt, trong đó 103 test TV2 (90 cũ + 13 hồi quy).
- 6/6 probe độc lập đạt; giữ log FAIL cũ để lưu lịch sử review.
- Django check đạt; `makemigrations --check --dry-run` không có thay đổi.
- `tv2_integration_report --strict` vẫn trả exit 1 đúng thiết kế vì thiếu accounts/audit/catalog/orders. Kết quả này biểu thị phụ thuộc chưa tích hợp.
- Kết quả lệnh đầy đủ: [TV2_sau_sua_loi_20261023.txt](../minh-chung/TV2_sau_sua_loi_20261023.txt).
- Quét Bandit sau sửa trên mfa/config/core/dbsec và các script tài liệu/review: 0 Medium/High, xem [bandit-after-fixes.json](bandit-after-fixes.json). CI trên GitHub chạy thêm Python 3.13, Semgrep và pip-audit; chỉ kết luận CI đạt khi các job thật hoàn tất.

Lệnh kiểm tra local:

```powershell
.\.venv\Scripts\python.exe manage.py check --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py test --settings=config.settings.dev
.\.venv\Scripts\python.exe docs/review-tv2/probe_checks.py
.\.venv\Scripts\python.exe manage.py tv2_integration_report --strict --settings=config.settings.dev
```

Các kiểm tra này chạy bằng SQLite, không truy cập database Azure. Máy local có Python 3.12.9; CI cấu hình 3.13.

## File ngoài vùng TV2 cần thành viên sở hữu review

Theo CONTRIBUTING.md, ghi rõ các thay đổi để review, không tự liên hệ thành viên qua công cụ:

- `config/settings/base.py`: đăng ký MFA/admin/backend, chính sách session, validators dùng chung và logger. TV1 review chính sách mật khẩu/audit; TV4 review settings/session.
- `config/settings/production.py`: đường dẫn admin riêng, cookie HTTPS và điều kiện SECRET_KEY ≥ 50 ký tự (phần này thuộc TV4/SR-17). Không thay cấu hình kết nối/mã hóa TV5.
- `config/urls.py`: mount admin theo settings, bỏ đường dẫn công khai mặc định.
- `.gitignore`: bỏ qua file khóa tạm `~$*` của Office, không xóa file đang mở. README nối các tài liệu bàn giao.

Đã lưu bản sao code/tài liệu trước sửa trong `.venv/tv2-before-review-fixes-20261023.zip` tại máy; không đưa `.venv` lên Git. Không ghi đè hoặc reset database đang sử dụng. File SQLite có thay đổi so với lần review cũ trong khi ứng dụng đang hoạt động; các test chỉ dùng database kiểm thử riêng. Năm file ảnh/slide cũ vẫn khớp SHA-256 với bản chụp trước review.

## Cách push và review

Chỉ đưa mã nguồn, migration, template/static, tài liệu và minh chứng đã chọn lên nhánh TV2. Không đưa `.env`, database, khóa/token, `.venv`, staticfiles hoặc file khóa Office lên Git.

```powershell
git status --short
git diff --stat
git push -u origin tv2/quan-tri-mfa
```

Sau push, mở Pull Request từ `tv2/quan-tri-mfa` vào `main`, đính kèm kết quả test và phần phụ thuộc còn chờ ở trên. Theo CONTRIBUTING.md, CI phải xanh và ít nhất một thành viên khác review/Approve trước khi merge. Nhóm trưởng merge bằng Squash and merge; workflow main mới triển khai Azure.

Push nhánh TV2 chưa đồng nghĩa đã nghiệm thu tích hợp hoặc đã đổi website Azure. Cần TV1/TV3 cung cấp app/API thực, TV5 cung cấp SHOW GRANTS bằng tài khoản runtime, TV4 hoàn thiện các settings/header còn lại, rồi kiểm tra site trên đúng commit triển khai theo [hướng dẫn local/Azure](KIEM_TRA_LOCAL_VA_AZURE_2026-10-23.md).
