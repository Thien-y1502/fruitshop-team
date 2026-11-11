# TV2 – Hướng dẫn chạy, kiểm tra và bàn giao

**Cập nhật 02/11/2026:** sửa bốn vấn đề review về đăng ký TOTP, bộ đếm sau proxy, khóa tài khoản bằng mật khẩu sai và thiếu ngữ cảnh audit. Đăng ký nay cần mã cấp riêng bằng `authorize_admin_mfa`; xem [bàn giao bản sửa](review-tv2/SUA_BAO_MAT_20261102.md) để migrate và cấu hình proxy trước khi triển khai.

**Cập nhật 23/10/2026:** đã sửa 5 lỗi được phát hiện khi review. Bộ test local hiện có 120 bài đều đạt, 6 probe độc lập đều đạt; log MFA đã xuất INFO ra console, đổi mật khẩu có audit và yêu cầu MFA lại, chính sách mật khẩu dùng chung 12–128 ký tự, role đơn có quyền xem dòng đơn, production từ chối SECRET_KEY dưới 50 ký tự. Xem [bản bàn giao sau sửa lỗi](review-tv2/BAN_GIAO_SAU_SUA_LOI.md) và [kết quả lệnh](minh-chung/TV2_sau_sua_loi_20261023.txt). Các phần TV1/TV3/MySQL/Azure vẫn cần nghiệm thu tích hợp.

## 1. Phạm vi đã làm

TV2 phụ trách FR-07, SR-11 → SR-14, DR-07, QA-07, DL-02 và test của phần mình trong `PHAN_CONG.md`.

| Hạng mục | Kết quả trong bản nguồn này |
|---|---|
| TOTP RFC 6238 | Đủ 18 vector SHA1/SHA256/SHA512; đăng nhập dùng SHA1, 6 số, 30 giây, lệch ±1 bước |
| Thiết bị | Khóa Fernet qua TV5; chống phát lại bằng cập nhật có điều kiện trong CSDL |
| Đăng nhập quản trị | Mật khẩu + TOTP; 5 lần sai/15 phút/IP+tên, 40 lần sai/15 phút/IP; thêm 5 lần thử TOTP/tài khoản sau khi đúng mật khẩu; hoàn lại lượt thành công |
| Đăng ký thiết bị | Mặc định tắt; cần mật khẩu staff và mã cấp riêng từ CLI; mã dùng một lần, hạn 10 phút; xác nhận TOTP mới đăng nhập |
| Phiên quản trị | Kiểm tra MFA ở admin site, kể cả superuser; ràng buộc người dùng, thiết bị, mật khẩu; tối đa 30 phút |
| Form khách | Backend từ chối mật khẩu staff ngoài luồng MFA; có thêm `CustomerAuthenticationForm` để TV1 sử dụng |
| Quyền người dùng | Staff chỉ bật/tắt khách theo quyền được cấp; không sửa staff, quyền, mật khẩu khách; không xóa tài khoản, kể cả superuser |
| URL admin | Đọc `DJANGO_ADMIN_URL`; `/admin/` không được khai báo; production bắt buộc đặt đường dẫn riêng |
| Admin sản phẩm/đơn | Có adapter trong `mfa/shop_admin.py`; **chờ model và service TV3 để sử dụng trên giao diện** |
| Audit | Log an toàn có sẵn; adapter gọi `audit.services.record_event` khi TV1 cung cấp app `audit` |
| DR-07 | Kiểm tra chính sách quyền kế thừa TV5; **SHOW GRANTS thực tế chờ môi trường MySQL** |
| Báo cáo/slide | Báo cáo, mô hình mối đe dọa, ma trận quyền, PowerPoint 18 trang, ảnh kiểm tra local |

Repo nhận ban đầu chưa có `accounts`, `audit`, `catalog`, `orders`. Không dùng test adapter để kết luận luồng bán hàng thực tế đã chạy. Xem mục 7 để tích hợp.

Các file ngoài vùng TV2 đã chỉnh để nối ứng dụng: `config/settings/base.py`, `config/settings/production.py`, `config/urls.py`, `README.md`. Không sửa hàm mã hóa hoặc chính sách GRANT của TV5. Bộ thư viện chạy ứng dụng giữ nguyên; công cụ tạo slide/chụp ảnh chỉ dùng khi tạo tài liệu.

## 2. Chạy kiểm tra tự động trước

Mở PowerShell tại thư mục có `manage.py`. Trong workspace bàn giao, `.venv` đã được cài các thư viện cần cho SQLite:

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test mfa -v 2
.\.venv\Scripts\python.exe manage.py test
```

Đúng khi: `System check identified no issues`, `No changes detected`, cuối test là `OK`, không có `FAILED` hoặc `ERROR`. Số lượng cụ thể và môi trường chạy nằm trong `minh-chung/TV2_ket_qua_kiem_tra.txt`. Test dùng CSDL kiểm thử riêng, không tạo tài khoản vào CSDL đang dùng. MD5 chỉ được bật trong lớp test để test chạy nhanh; không đổi thuật toán băm của ứng dụng.

Kiểm tra bảo mật Python ở phạm vi đã sửa (cài Bandit nếu máy mới chưa có):

```powershell
.\.venv\Scripts\python.exe -m pip install bandit==1.9.4
.\.venv\Scripts\python.exe -m bandit -r mfa config -x mfa/tests.py -ll
```

Đúng khi có `No issues identified` ở ngưỡng Medium/High. Quét mọi mức sẽ còn cảnh báo Low cho `SECRET_KEY` cố định của settings dev có sẵn; không dùng khóa dev trên production. Chưa dùng kết quả Bandit này để kết luận Semgrep/pip-audit hoặc CI toàn nhóm đã đạt.

Nếu chuyển sang máy mới:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Đề bài yêu cầu Python 3.13; máy được cung cấp hiện chỉ có Python 3.12.9, và các kiểm tra local đã chạy với bản này. Nên chạy lại bằng 3.13/CI trước khi nộp. Nếu Windows không build được `mysqlclient`, chỉ để chạy SQLite local có thể cài các dòng cần thiết mà không sửa file requirements:

```powershell
.\.venv\Scripts\python.exe -m pip install Django==5.2.18 cryptography==50.0.2 whitenoise==6.12.0
```

## 3. Khởi động và thiết lập Authenticator lần đầu

```powershell
$env:DJANGO_ADMIN_URL = "quan-tri-noi-bo/"
$env:TOTP_ENROLLMENT_ENABLED = "1"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Chọn tên đăng nhập ASCII không dấu, ví dụ `quantri`, và mật khẩu riêng ít nhất 12 ký tự. Trong `createsuperuser`, email có thể để trống. Đường dẫn trên chỉ là ví dụ local; production đặt giá trị riêng trong biến môi trường. Django không tự đọc `.env` trong repo này.

1. Mở `http://127.0.0.1:8000/quan-tri-noi-bo/login/`.
2. Người vận hành lấy ID tài khoản vừa tạo, chạy `python manage.py authorize_admin_mfa <user_id>` trong terminal riêng. Chỉ chuyển mã được in ra cho chủ tài khoản sau khi xác minh danh tính. Chọn **Thiết lập thiết bị TOTP lần đầu**; nhập tài khoản, mật khẩu và mã cấp phép này trong vòng 10 phút.
3. Mở Google hoặc Microsoft Authenticator, chọn thêm tài khoản bằng **khóa thiết lập thủ công**, loại dựa trên thời gian. Nhập khóa được trang hiển thị. SHA1, 6 số, 30 giây.
4. Nhập mã 6 số hiện tại và bấm **Xác nhận thiết bị và vào quản trị**. Đúng khi vào trang quản trị ngay.
5. Dừng server bằng `Ctrl+C`, tắt đăng ký thiết bị rồi chạy lại:

```powershell
$env:TOTP_ENROLLMENT_ENABLED = "0"
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Biến môi trường được đọc khi khởi động; đổi biến trong cửa sổ khác không đổi server đang chạy. Việc tắt cờ không xóa thiết bị đã đăng ký. Không có nút tắt/bỏ qua MFA trên web.

## 4. Bảng kiểm tra thủ công và kết quả mong đợi

| Thử nghiệm | Cách làm | Đúng khi |
|---|---|---|
| Đăng nhập hợp lệ | Đăng xuất bằng nút trên admin; chờ mã Authenticator mới, nhập mật khẩu + mã | Vào thẳng trang quản trị |
| Sai TOTP | Nhập mật khẩu đúng và mã 6 số không đúng | Báo lỗi chung, chưa đăng nhập |
| Mã đã dùng | Đăng nhập thành công, đăng xuất rồi nhập lại mã vừa dùng khi chưa đổi bước | Bị từ chối; chờ mã mới để đăng nhập lại |
| Dò mã | Nhập sai 5 lần rồi dùng mã đúng | Vẫn bị chặn; sau 15 phút được thử lại |
| Sai mật khẩu/tên | Thử tên không tồn tại và mật khẩu sai | Cùng thông báo lỗi, không lộ tài khoản tồn tại |
| URL cũ | Mở `/admin/` | HTTP 404 |
| Ẩn danh | Mở trang quản trị trong cửa sổ riêng tư | Chuyển tới form có trường TOTP |
| Đăng ký đã tắt | Mở `/quan-tri-noi-bo/mfa/enroll/` khi cờ bằng `0` | HTTP 404 |
| Thiết bị đã có | Bật cờ, thử bắt đầu thiết lập lại cùng tài khoản | Bị từ chối, không thay khóa cũ |
| Hết hạn thiết lập | Bắt đầu đăng ký với staff chưa có thiết bị, đợi hơn 10 phút rồi gửi mã | Phải xin mã cấp phép mới, xác thực mật khẩu và thiết lập lại |
| Biết mật khẩu nhưng thiếu mã cấp phép | Bật cờ, nhập mật khẩu đúng của staff/superuser chưa có TOTP | Không được xem khóa TOTP, không có phiên quản trị |
| Khóa bằng tên đăng nhập | Sai mật khẩu 5 lần từ IP A, sau đó đăng nhập đúng từ IP B | IP A bị chặn với tên đó; IP B vẫn vào được |
| Không xóa tài khoản | Vào trang sửa user bằng superuser | Không có nút xóa; gửi POST tới URL delete cũng bị chặn (test tự động) |
| Staff không leo quyền | Làm theo mục 5 | Không có trường quyền; không xem/sửa user staff khác; POST giả bị chặn/loại bỏ |
| Thiếu CSRF | Test `AdminLoginTests.test_post_without_csrf_rejected` và `EnrollmentTests.test_enrollment_requires_csrf` | HTTP 403 |
| Phiên chỉ mật khẩu | Test `SessionGateTests.test_password_only_staff_session_cannot_open_admin` | Không vào admin |
| Khóa trong CSDL | Xem cột `mfa_totpdevice.encrypted_secret` | Chuỗi Fernet; không phải khóa Base32 hiển thị lúc đăng ký |

Trình duyệt có thể giữ trạng thái đăng nhập. Khi kiểm tra ẩn danh, dùng cửa sổ riêng tư mới. Không dùng lại mã đã xác nhận thiết bị để kiểm tra đăng nhập: mã đó đã bị đánh dấu sử dụng. Đồng hồ máy chủ và điện thoại cần đồng bộ tự động.

## 5. Tạo nhân viên hỗ trợ để kiểm tra phân quyền

Từ admin bằng superuser, tạo một tài khoản thường. Lấy ID trong URL trang sửa tài khoản, ví dụ `/auth/user/2/change/` thì ID là `2`. Trong PowerShell khác, cấp vai trò:

```powershell
.\.venv\Scripts\python.exe manage.py set_staff_role 2 support
```

Lệnh này thay các nhóm/quyền trực tiếp của tài khoản bằng vai trò đã chọn, và bật `is_staff`; không chấp nhận tài khoản superuser. `support` chỉ có `auth.view_user` và `auth.change_user`. Chạy `python manage.py authorize_admin_mfa 2` để cấp mã đăng ký riêng; bật cờ, restart và đăng ký TOTP cho staff mới, rồi tắt cờ và restart như mục 3.

Đăng nhập bằng staff hỗ trợ. Đúng khi chỉ thấy khách hàng, chỉ sửa được **Trạng thái tài khoản**, không tạo/xóa tài khoản, không đổi mật khẩu khách, không sửa mình hoặc staff khác. Tài khoản không được cấp quyền không tự thấy menu Người dùng dù đã qua MFA.

Các vai trò `inventory`, `orders`, `manager` có sẵn nhưng chỉ cấp được sau khi model TV3 đã tích hợp và migrate. Lệnh sẽ báo lỗi rõ nếu chưa có permission; không tự tạo quyền giả.

## 6. Mất điện thoại, thu hồi thiết bị và dọn bộ đếm

Chỉ người vận hành có quyền chạy management command mới thực hiện:

```powershell
.\.venv\Scripts\python.exe manage.py revoke_admin_mfa 2
```

Đúng khi thiết bị của user ID `2` bị thu hồi và các phiên MFA cũ bị chặn ngay ở yêu cầu tiếp theo. Xác minh danh tính chủ tài khoản, cấp mã mới bằng `python manage.py authorize_admin_mfa 2`, bật cờ trong thời gian ngắn, restart rồi đăng ký thiết bị mới bằng mật khẩu + mã cấp phép + TOTP. Cuối cùng tắt cờ và restart. Thu hồi không xóa tài khoản và không xóa giới hạn đăng nhập đang còn hiệu lực.

Lên lịch hằng ngày theo phần vận hành của TV1/TV4:

```powershell
.\.venv\Scripts\python.exe manage.py clearsessions
.\.venv\Scripts\python.exe manage.py cleanup_mfa_attempts
```

Lệnh cleanup chỉ xóa bộ đếm **đã hết hạn**, không mở khóa sớm tài khoản đang bị chặn.

## 7. Tích hợp với các thành viên khác

```powershell
.\.venv\Scripts\python.exe manage.py tv2_integration_report
.\.venv\Scripts\python.exe manage.py tv2_integration_report --strict
```

Ở bản nhận ban đầu, report trả `PENDING` cho bốn app còn thiếu. `--strict` trả mã lỗi đến khi phụ thuộc có mặt; đây là báo cáo tình trạng tích hợp, tách với test TV2.

**TV1:** giữ `mfa.backends.StaffMFAAuthenticationBackend` làm backend xác thực mật khẩu, sử dụng `mfa.forms.CustomerAuthenticationForm` tại form khách. TV2 gọi API đã tích hợp `audit.services.record_event(request, event, actor=..., username=..., object_type=..., object_id=...)`. Audit ghi tên đã nhập, IP được kiểm chứng và User-Agent, không ghi mật khẩu, OTP, khóa TOTP hoặc mã cấp phép. `audit.services.client_ip` dùng chung bộ phân giải IP trong `core/request_ip.py`; TV1 cũng hưởng cấu hình proxy này. Quyền xem log phải giới hạn cho người vận hành được phép.

**TV3:** thêm app `catalog`, `orders` vào `INSTALLED_APPS`, migrate và cung cấp:

| Thành phần | Hợp đồng admin đang dùng |
|---|---|
| `catalog.Category` | `name`, `slug` |
| `catalog.Product` | `name`, `category`, `price`, `stock`, `is_active` |
| `orders.Order` | `id`, `user`, `status`, `total`, `created_at` |
| `orders.OrderItem` | FK về `Order`; chỉ đọc trong admin |
| `orders.services.transition_order` | Keyword arguments `order_id`, `actor`, `target_status`; lỗi nghiệp vụ dùng `django.core.exceptions.ValidationError` |

Adapter tự đăng ký vào admin site an toàn khi các app này có mặt; nếu field/service khác tên, chỉnh adapter cùng TV3. Service TV3 chịu trách nhiệm quyền staff, khóa hàng, `pending → confirmed → shipped → completed`, idempotency và audit. Admin không gán trực tiếp `status`, không cho sửa giá/chủ đơn/dòng đơn hoặc xóa/tạo đơn. TV2 không cung cấp service giả để thay logic kho/đặt hàng của TV3. Sau khi ghép, chạy lại kiểm tra Django và kiểm tra thủ công trạng thái với dữ liệu thật.

**TV4:** giữ `SecureAdminConfig`, MFA backend và cổng `SecureAdminSite`; bổ sung các settings SR-15 → SR-18 còn lại theo phần phân công. Production hiện đã đặt Secure/HttpOnly/SameSite=Strict cho session và tên `__Host-sessionid`; bộ test TV2 không chứng minh HTTPS/header thực tế trên Azure.

**TV4/TV5 — proxy:** đặt `DJANGO_TRUSTED_PROXY_CIDRS` bằng IP/CIDR thực tế của ingress đã kiểm chứng. Chỉ peer thuộc danh sách này mới được dùng `X-Forwarded-For`, đọc từ phải sang trái đến hop không tin cậy đầu tiên. Để trống nghĩa là chỉ dùng `REMOTE_ADDR`, phù hợp chạy trực tiếp; không phải cấu hình hoàn tất cho staging sau proxy. Chi tiết và giới hạn ở bản bàn giao 02/11/2026.

**TV5 / DR-07:** trên môi trường đã cấu hình MySQL, chạy bằng **tài khoản ứng dụng**:

```powershell
.\.venv\Scripts\python.exe manage.py db_security_report --settings=config.settings.production
```

Production cần `DJANGO_ADMIN_URL` cùng các biến bí mật CSDL/Django/khóa mã hóa theo nền tảng TV5. Lưu ảnh `CURRENT_USER`, TLS và `SHOW GRANTS`; không chụp mật khẩu. Đúng khi tài khoản ứng dụng không có `GRANT OPTION`, `CREATE ROUTINE`, `ALL PRIVILEGES`, quyền DDL hoặc quyền quản trị toàn máy chủ. Không dùng báo cáo của tài khoản migrate để chứng minh quyền tài khoản ứng dụng. `--dry-run` chỉ chứng minh câu lệnh dự kiến, không thay thế `SHOW GRANTS`.

## 8. Minh chứng, báo cáo và slide

- Báo cáo: [bao-cao/TV2_quan_tri_mfa_phan_quyen.md](bao-cao/TV2_quan_tri_mfa_phan_quyen.md).
- Mô hình mối đe dọa và ma trận phân quyền: [TV2_MO_HINH_MOI_DE_DOA.md](TV2_MO_HINH_MOI_DE_DOA.md).
- Slide: [slides/TV2_bao_mat_quan_tri.pptx](slides/TV2_bao_mat_quan_tri.pptx).
- Ảnh local: `minh-chung/tv2/`. Ảnh được chụp từ trình duyệt với CSDL riêng, không có bí mật thiết lập.
- Kết quả lệnh: `minh-chung/TV2_ket_qua_kiem_tra.txt`.

Tái tạo slide: cài `python-pptx==1.0.2`, chạy `python docs/tools/build_tv2_slides.py`. Tái chụp ảnh: cài `playwright==1.58.0`, dùng Edge sẵn trên Windows, chạy `python docs/tools/capture_tv2_evidence.py`. Nếu không có Edge, cài Chromium qua `python -m playwright install chromium`. Các công cụ tài liệu không nằm trong requirements của website.

Chỉ đánh dấu nghiệm thu tích hợp FR-07, audit CSDL, DR-07 và site Azure khi có kết quả thật của TV1/TV3/TV5. Các phần bán hàng toàn nhóm và triển khai Azure không nằm trong phần TV2 đã chạy local.
