# Kết nối Git và rà soát TV2

> **Cập nhật sau sửa lỗi, 23/10/2026:** R1–R5 bên dưới đã được sửa và xác minh: 120 test thường + 6 probe đều đạt. Nội dung còn lại lưu kết quả của lần rà soát trước sửa; số lượng file và trạng thái Git mô tả thời điểm đó. Trạng thái mới nhất nằm trong [BAN_GIAO_SAU_SUA_LOI.md](BAN_GIAO_SAU_SUA_LOI.md); không dùng log probe thất bại cũ làm kết quả hiện tại.

## Kết quả

- Repo gốc: `https://github.com/Thien-y1502/fruitshop-team.git`.
- Nhánh local: `tv2/quan-tri-mfa`; điểm gốc `origin/main`, commit `8dd827f3bae18080ca04a2018b818561ec2bf278`.
- Đã fetch lịch sử và thiết lập index theo repo gốc để hiển thị đúng thay đổi. Không checkout ghi đè file, không commit hoặc push.
- Có 4 file đã được theo dõi ở repo gốc bị sửa: `README.md`, `config/settings/base.py`, `config/settings/production.py`, `config/urls.py`. Diff của 4 file: thêm 22 dòng, bỏ 3 dòng. Các file TV2 mới hiển thị `??`; chưa được cộng vào `git diff --stat`.
- Kiểm tra whitespace với `git -c core.whitespace=cr-at-eol diff --check` đạt. Lệnh `git diff --check` mặc định báo 3 dòng README do CRLF; repo gốc cũng đã lưu README bằng CRLF. Chưa tự đổi định dạng file hoặc cấu hình Git toàn máy.
- Đối chiếu SHA-256: **42/42 file trong bản chụp trước rà soát giữ nguyên**, bao gồm 36 file mã/tài liệu, 5 file ảnh/slide và `db.sqlite3`. Chỉ thêm metadata Git, báo cáo và script kiểm tra độc lập.
- Bộ test hiện có: **107/107 đạt** trên SQLite, Python 3.12.9. Django check đạt, không thiếu migration.
- 6 kiểm tra bổ sung: **1 đạt, 5 không đạt**. Các lỗi chưa sửa được trình bày bên dưới. Không dùng 107 test xanh để kết luận đã hoàn thành mọi yêu cầu.
- Ứng dụng đã chạy lại tại `http://127.0.0.1:8000/`; trang MFA tại `/quan-tri-noi-bo/login/`. Kiểm tra HTTP: `/healthz` → 200, trang đăng nhập → 200, `/admin/` → 404.

## Các lỗi đã xác nhận

### R1 – Log MFA bị bỏ qua ở cấu hình mặc định (Medium, SR-19)

Vị trí: `mfa/events.py:10`, cấu hình log trong `config/settings/base.py`.

`record_event` dùng `logger.info`, nhưng logger `security.mfa` kế thừa mức WARNING và chưa có cấu hình INFO phù hợp. App `audit` cũng chưa có. Trong kiểm tra độc lập, gắn handler rồi gọi `record_event` vẫn không nhận được bản ghi. Test cũ dùng `assertLogs`, vốn tự đổi mức logger trong thời gian test, nên không phát hiện thiếu cấu hình thực tế.

Cần cấu hình logger/handler INFO và kiểm tra đầu ra log với cấu hình chạy thật; bổ sung audit CSDL khi TV1 được tích hợp. Không ghi mật khẩu, mã OTP hoặc tên đăng nhập.

### R2 – Tự đổi mật khẩu trên admin chưa ghi sự kiện audit TV2 (Medium, SR-19)

Vị trí: `config/admin_site.py:16`; lớp kế thừa luồng `AdminSite.password_change` mặc định nhưng chưa bổ sung audit cho luồng này.

POST đổi mật khẩu hợp lệ trả 302 và đổi mật khẩu thành công, nhưng không gọi `mfa.events.record_event`. Log thay đổi user của `SecureUserAdmin` không bao phủ URL tự đổi mật khẩu này. TV1 cũng chưa có signal/audit app để bù phần thiếu.

Cần nối sự kiện đổi mật khẩu vào form/view hoặc signal thích hợp khi phối hợp TV1, rồi kiểm tra sự kiện tồn tại và không chứa bí mật.

### R3 – Có thể đặt mật khẩu mà form MFA không cho đăng nhập (Medium, SR-04/FR-03)

Vị trí: `mfa/forms.py:8`, luồng đổi mật khẩu admin và settings password validators.

Form đổi mật khẩu admin hiện nhận mật khẩu 129 ký tự và trả 302. Form đăng nhập MFA giới hạn 128 ký tự, nên sau khi đăng xuất người dùng không thể đăng nhập bằng mật khẩu vừa được chấp nhận. Bản nguồn chưa có bộ validators của TV1 để áp dụng đồng nhất chính sách mật khẩu.

Cần dùng cùng giới hạn 12–128 ký tự và các quy tắc mật khẩu cho mọi luồng tạo/đổi/reset mật khẩu, kể cả admin. MD5 trong fixture kiểm tra không phải cấu hình ứng dụng.

### R4 – Vai trò xử lý đơn thiếu quyền xem dòng đơn (Medium, FR-07; lỗi adapter)

Vị trí: `mfa/management/commands/set_staff_role.py:12`, `mfa/shop_admin.py:24`.

Vai trò `orders` chỉ có `orders.view_order` và `orders.change_order`; `manager` kế thừa cùng tập này. Inline chỉ đọc vẫn chịu kiểm tra `view_orderitem` của Django. Kiểm tra permission của adapter với metadata mô phỏng trả False, nên dòng đơn sẽ bị ẩn với các vai trò này nếu TV3 không tự cấp thêm quyền.

Cần thêm `orders.view_orderitem` cho vai trò phù hợp hoặc quy định quyền xem inline rõ ràng; giữ nguyên cấm thêm/sửa/xóa dòng đơn. Đây là kiểm tra hợp đồng adapter, **chưa phải** kiểm thử giao diện Order/OrderItem thật vì TV3 chưa có app.

### R5 – Production chưa từ chối SECRET_KEY quá ngắn (High trước khi triển khai, SR-17; lỗi có sẵn)

Vị trí: `config/settings/production.py:9`.

Import settings với biến giả lập `DJANGO_SECRET_KEY=short` và các biến bắt buộc khác hợp lệ vẫn thành công. Không cần kết nối MySQL để xác nhận lỗi này. Phần này có sẵn ở repo gốc; diff TV2 chỉ bổ sung đường dẫn admin và cookie, chưa khắc phục cấu hình fail-closed của TV4.

Cần kiểm tra SECRET_KEY tối thiểu 50 ký tự theo yêu cầu dự án; rà soát thêm ALLOWED_HOSTS và các điều kiện production của TV4. Không kết luận tất cả điều kiện production đã được kiểm chứng từ một probe này.

### Nghi vấn đã loại trừ

Đã kiểm tra tên `" staff "` sau khi khóa tài khoản `staff`. `RegexField` hiện có `strip=False`, nên tên có khoảng trắng bị từ chối, không đăng nhập vượt khóa. Không ghi nhận đây là lỗ hổng. Probe 01 đạt.

## Đối chiếu phần TV2 với yêu cầu

| Yêu cầu | Kết luận hiện tại |
|---|---|
| SR-11: thuật toán TOTP, mã hóa khóa, chống phát lại, giới hạn 5 lần sai | Đạt các trường hợp local trong bộ test: đủ vector RFC, mã đúng/sai/lặp, stale device, khóa hỏng, khóa tài khoản và IP. Chưa load test nhiều kết nối MySQL. |
| SR-12: cổng MFA, đăng ký có cờ, 10 phút, staff không dùng form khách | Cổng admin/backend/form và thiết lập thiết bị đạt local. Endpoint khách thật chờ app accounts của TV1. |
| SR-13: chống leo quyền và cấm xóa user | Test local đạt: POST giả, sửa staff, tự nâng quyền, đổi mật khẩu khách, xóa cả bằng superuser. |
| SR-14: URL admin từ môi trường, /admin/ 404 | Helper settings và URL dev đạt local; HTTP server vừa chạy xác nhận 404. Chưa xác nhận route ingress trên Azure. |
| FR-07: admin sản phẩm/kho/đơn và quy trình trạng thái | Chỉ có adapter và test gọi service. Thiếu app/model/service TV3; còn R4 về quyền inline. Chưa nghiệm thu chức năng đầy đủ. |
| DR-07: không GRANT OPTION/CREATE ROUTINE | Chính sách Python có test; chưa có SHOW GRANTS từ tài khoản ứng dụng trên MySQL/Azure. |
| QA-01: ít nhất 14 test TV2 | Có 90 test TV2 trong tổng 107 test hiện có, đạt local. Không suy ra QA toàn nhóm đạt vì nhiều chức năng chưa có. |
| QA-07: mô hình mối đe dọa và ma trận quyền | Tài liệu có sẵn và có đối chiếu test; phần log và role đơn cần cập nhật theo R1/R2/R4 trước nghiệm thu. |
| DL-02: 15–20 slide | File PowerPoint đọc được, 18 slide, ZIP không lỗi, 3 ảnh nhúng. Chưa đánh giá lại toàn bộ trình bày bằng PowerPoint/render từng trang. |
| Minh chứng TV2 | 4 PNG đọc được: ba ảnh 1365×900 và một ảnh 390×844. Không tạo lại hoặc ghi đè ảnh/slide đang có. |

## Kiểm tra đã chạy và bằng chứng

| Kiểm tra | Kết quả | Bằng chứng |
|---|---|---|
| `manage.py test --settings=config.settings.dev -v 2` | 107 đạt, SQLite test database riêng | `run-0.txt` |
| `manage.py check --settings=config.settings.dev` | Đạt | `run-1.txt` |
| `makemigrations --check --dry-run --settings=config.settings.dev` | No changes detected | `run-1.txt` |
| `tv2_integration_report --strict --settings=config.settings.dev` | Exit 1 đúng thiết kế: thiếu accounts/audit/catalog/orders | `run-1.txt` |
| Bandit mfa/config/core/dbsec/docs/tools, loại test | 0 Medium/High; 1 Low là khóa dev có sẵn | `bandit.json`, `run-2.txt` |
| `python docs/review-tv2/probe_checks.py` | 6 probe: 1 đạt, 5 FAIL, không ERROR | `probe-results.txt` |
| Đọc PPTX/PNG, kiểm tra SHA-256 | 18 slide, 4 ảnh hợp lệ, 42 file nguyên vẹn | `manifest-before.json` và phần kết quả trên |
| Chạy lại test sau khi kết nối Git | 107 đạt; check đạt; migration không đổi | Đã chạy lại, không thay code ứng dụng |

Các probe được đặt riêng trong `docs/review-tv2/probe_checks.py`, không thay thế hoặc sửa bộ test cũ. Khi chạy probe, mã thoát 1 là kết quả kiểm tra các yêu cầu chưa đạt, không phải lỗi cài đặt test. Chỉ thao tác trên database kiểm thử tạm.

## Chưa kiểm thử được / chưa chạy

- TV1: endpoint đăng ký/đăng nhập khách và audit ghi CSDL thật, do thiếu app; không phải do Azure.
- TV3: admin danh mục/sản phẩm/tồn kho/đơn với model thật, kiểm tra chuyển trạng thái, idempotency, giao dịch, kho và audit; do thiếu app/service.
- MySQL/Azure: quyền thực của tài khoản runtime, SHOW GRANTS, TLS xác minh hostname, giao dịch và tranh chấp nhiều kết nối, cấu hình máy chủ, cookie/header HTTPS và ingress.
- Python 3.13 và workflow CI: máy chỉ có 3.12.9. Chưa chạy GitHub Actions.
- Semgrep và pip-audit: chưa cài hai công cụ này trong môi trường hiện tại; chưa có kết quả quét. Hai kiểm tra này không bắt buộc Azure, nhưng cần cài công cụ và truy cập nguồn rule/advisory. Bandit không thay thế chúng.
- Chưa xác nhận quyền push GitHub. Kết nối/fetch thành công không đồng nghĩa đã đăng nhập tài khoản có quyền ghi.

## Danh sách file đã rà soát

Khi bắt đầu kiểm tra chưa có `.git`, nên không thể xác nhận con số 34 theo lịch sử Git. Đã mở rộng sang toàn bộ 36 file mã/tài liệu của phần TV2 và 5 artifact dưới đây, rồi đối chiếu lại với origin/main sau khi kết nối Git. Các file `__init__.py` rỗng cũng được tính trong danh sách.

| File | Nội dung đã đối chiếu |
|---|---|
| config/admin_site.py | Cổng admin, login, enroll, logout, thiếu audit tự đổi mật khẩu |
| config/settings/admin_security.py | Kiểm tra đường dẫn admin môi trường |
| config/settings/base.py | App, backend MFA, middleware, thời hạn/cookie, cấu hình log |
| config/settings/production.py | Cookie, đường dẫn private, điều kiện fail-closed còn thiếu |
| config/urls.py | Mount admin private, loại URL mặc định |
| docs/bao-cao/TV2_quan_tri_mfa_phan_quyen.md | Báo cáo, tuyên bố kết quả và phụ thuộc |
| docs/minh-chung/TV2_ket_qua_kiem_tra.txt | Kết quả cũ, giới hạn môi trường |
| docs/tools/build_tv2_slides.py | Tạo slide, ảnh và giới hạn trình bày |
| docs/tools/capture_tv2_evidence.py | Database riêng, tài khoản minh chứng, chụp ảnh, dọn đúng file tạm |
| docs/TV2_KIEM_TRA.md | Lệnh chạy, bảng kiểm và hợp đồng tích hợp |
| docs/TV2_MO_HINH_MOI_DE_DOA.md | Tài sản, mối đe dọa, ma trận quyền và mapping test |
| mfa/__init__.py | Package rỗng |
| mfa/admin.py | Queryset, form, kiểm tra save, cấm delete, audit user |
| mfa/apps.py | App config/tiếng Việt |
| mfa/backends.py | Chặn staff ở xác thực mật khẩu ngoài luồng admin |
| mfa/events.py | Adapter audit và mức log |
| mfa/forms.py | Giới hạn đầu vào, ASCII, TOTP, mật khẩu |
| mfa/management/__init__.py | Package rỗng |
| mfa/management/commands/__init__.py | Package rỗng |
| mfa/management/commands/cleanup_mfa_attempts.py | Chỉ dọn bộ đếm hết hạn |
| mfa/management/commands/revoke_admin_mfa.py | Thu hồi thiết bị, giữ user |
| mfa/management/commands/set_staff_role.py | Permission theo role, thiếu quyền inline |
| mfa/management/commands/tv2_integration_report.py | Báo cáo phụ thuộc, strict trả lỗi khi thiếu |
| mfa/migrations/0001_initial.py | Schema thiết bị/bộ đếm, unique và check |
| mfa/migrations/__init__.py | Package rỗng |
| mfa/models.py | Quan hệ user, ciphertext và ràng buộc bước |
| mfa/services.py | Bộ đếm HMAC, claim bước, proof ràng buộc user/device/session |
| mfa/shop_admin.py | Adapter model, action gọi service, inline chỉ đọc, Việt hóa |
| mfa/tests.py | 90 test TV2, mock và phần chưa bao phủ |
| mfa/totp.py | RFC, window, compare_digest, tạo khóa, URI |
| mfa/views.py | Login/thiết lập/hết hạn, CSRF middleware, lỗi chung |
| README.md | Cách chạy, link TV2, trạng thái bàn giao |
| static/mfa/auth.css | Form và viewport nhỏ, không CSS inline |
| templates/mfa/base.html | Kế thừa admin, CSS ngoài |
| templates/mfa/enroll.html | CSRF, hai bước thiết lập, hiển thị khóa tạm |
| templates/mfa/login.html | CSRF, trường mật khẩu/TOTP, liên kết thiết lập |
| docs/minh-chung/tv2/01_dang_nhap_quan_tri.png | PNG hợp lệ 1365×900 |
| docs/minh-chung/tv2/02_sai_totp.png | PNG hợp lệ 1365×900 |
| docs/minh-chung/tv2/03_trang_quan_tri.png | PNG hợp lệ 1365×900 |
| docs/minh-chung/tv2/04_dang_nhap_390px.png | PNG hợp lệ 390×844 |
| docs/slides/TV2_bao_mat_quan_tri.pptx | 18 slide, cấu trúc ZIP hợp lệ |

Đã đọc bổ sung tài liệu phân công/yêu cầu, chính sách TV5 và workflow CI/CD để xác định phạm vi. Chưa sửa lỗi ứng dụng trong đợt review này để giữ nguyên code phục vụ đối chiếu.

## Lệnh Git để bạn kiểm tra

Git đã được kết nối tại workspace hiện tại. Chạy PowerShell:

```powershell
cd D:\fruitshop-team-main\fruitshop-team-main
git remote -v
git branch --show-current
git status --short --untracked-files=all
git diff --stat
git diff -- config/settings/base.py config/settings/production.py config/urls.py README.md
```

`M` nghĩa là file gốc đã sửa. `??` là file mới, chưa được Git theo dõi; mở trực tiếp để xem nội dung hoặc chọn file trong Source Control của VS Code (`Ctrl+Shift+G`). `git diff` thông thường chưa hiển thị nội dung file `??`.

Muốn cập nhật thông tin repo remote mà vẫn giữ code làm việc:

```powershell
git remote set-url origin https://github.com/Thien-y1502/fruitshop-team.git
git fetch origin
```

Không cần chạy lại `git init`, không cần clone chồng vào thư mục hiện tại. Lệnh fetch chỉ cập nhật lịch sử remote, không áp dụng code remote vào file local.

Chạy lại local nếu tiến trình đã dừng:

```powershell
.\.venv\Scripts\python.exe manage.py test --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --settings=config.settings.dev
```

File PowerPoint có thể tạo file khóa tạm tên bắt đầu bằng `~$` khi đang mở. Đó không phải mã nguồn và không nên đưa vào commit. Bản rà soát này giữ nguyên file khóa của ứng dụng đang mở.
