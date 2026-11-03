# TV2 - Checklist nghiệm thu trên Azure

Tài liệu dùng để ghi kết quả thực tế của FR-07, SR-11 đến SR-14, DR-07, QA-07 và DL-02. Đăng nhập thành công mới xác nhận luồng hợp lệ; các trường hợp bị từ chối, giới hạn quyền và bằng chứng tích hợp cũng phải được kiểm tra.

## 1. Quy ước và chuẩn bị

- `BASE_URL`: tên miền website Azure của nhóm.
- `ADMIN_ROOT`: `BASE_URL` ghép với giá trị `DJANGO_ADMIN_URL` do TV5 cung cấp, có dấu `/` cuối.
- Trang đăng nhập: `ADMIN_ROOT` + `login/`.
- Trang đăng ký thiết bị: `ADMIN_ROOT` + `mfa/enroll/`.
- Không ghi đường dẫn quản trị thực tế, mật khẩu, khóa/QR TOTP, cookie hay token vào báo cáo công khai hoặc commit.
- Một tài khoản superuser thử nghiệm và một staff được cấp role `support`; mỗi tài khoản đã có thiết bị TOTP riêng.
- Dùng hai hồ sơ/trình duyệt khác nhau để giữ riêng phiên superuser và support. Hai tab của cùng một hồ sơ có thể dùng chung cookie; các cửa sổ ẩn danh cùng trình duyệt cũng có thể chia sẻ phiên.
- Bằng superuser, tạo một **khách hàng giả phục vụ kiểm thử**, không bật staff/superuser. Ghi ID của khách, superuser và support để thử đường dẫn trực tiếp. Chỉ thay trạng thái của khách thử nghiệm, sau đó hoàn lại.
- Các lần đăng nhập hợp lệ phải dùng mã mới chưa dùng. Lập kế hoạch các lần thử để không vượt giới hạn chung 40 POST/15 phút/IP; dùng cùng IP có thể ảnh hưởng tài khoản khác.
- Thực hiện kiểm tra khóa tài khoản ở cuối, trên tài khoản support thử nghiệm. Không thu hồi thiết bị trước khi có TV5 phối hợp đăng ký lại.

Mỗi kết quả cần có: ngày giờ (Asia/Saigon), phiên bản triển khai, vai trò tài khoản, thao tác, kết quả thực tế, PASS/FAIL/PENDING và đường dẫn ảnh/log. Che dữ liệu xác thực trong ảnh. Không tự đánh dấu PASS từ cột mong đợi.

## 2. Quan sát đã thực hiện ngày 24/10/2026

Đây là kết quả chạy lại trong phiên hỗ trợ, với checkout `33e1575`. Các kiểm tra Azure bên dưới chỉ gửi GET ẩn danh, không dùng mật khẩu hoặc mã TOTP của người dùng.

| Kiểm tra | Kết quả thực tế | Giới hạn kết luận |
|---|---|---|
| Bộ test toàn repo, settings dev, Python 3.12.9 | 120/120 đạt, exit 0 | SQLite kiểm thử riêng; không phải kiểm thử database Azure hoặc Python 3.13 |
| `docs/review-tv2/probe_checks.py` | 6/6 đạt, exit 0 | Kiểm tra hồi quy local |
| `tv2_integration_report` ở local | PENDING: accounts, audit, catalog, orders | Không đủ điều kiện nghiệm thu các luồng tích hợp |
| GET trang chủ Azure | HTTP 200, phiên bản 33e1575 | Không chứng minh toàn bộ chức năng quản trị |
| GET `/healthz` Azure | HTTP 200, status ok | Endpoint không truy vấn database |
| GET `/admin/` Azure | HTTP 404 | Đạt kiểm tra URL admin cũ tại thời điểm quan sát |
| GET trang đăng nhập quản trị thực tế | HTTP 200, có username/password/code | Chưa kiểm tra POST đăng nhập |
| GET trang đăng ký thiết bị thực tế | HTTP 200, có form tài khoản/mật khẩu | Đăng ký TOTP còn mở tại thời điểm quan sát; cần TV5 tắt sau thiết lập |

Người dùng cho biết đã đăng nhập được cả hai tài khoản. Ghi thêm ảnh và kết quả thực tế cho A01/A02 bên dưới để dùng làm minh chứng nghiệm thu.

## 3. MFA và phiên quản trị trên Azure

| Mã | Yêu cầu | Thao tác | Kết quả mong đợi | Kết quả thực tế / ảnh |
|---|---|---|---|---|
| A01 | SR-11/12 | Đăng xuất, đăng nhập superuser bằng mật khẩu và mã mới | Vào quản trị, đúng tài khoản | PENDING |
| A02 | SR-11/12 | Đăng nhập support ở trình duyệt/hồ sơ riêng bằng mã mới | Vào quản trị, đúng tài khoản | PENDING |
| A03 | SR-12 | Mở ADMIN_ROOT trong phiên trình duyệt mới chưa đăng nhập | Chuyển tới form đăng nhập có ô TOTP | PENDING |
| A04 | SR-12 | Đăng xuất rồi thử chỉ username/mật khẩu, bỏ trống mã | Không tạo phiên quản trị | PENDING |
| A05 | SR-11 | Đúng mật khẩu, nhập mã 6 số không hợp lệ | Báo lỗi chung, không vào admin | PENDING |
| A06 | SR-11 | Đăng nhập thành công; đăng xuất ngay và gửi lại đúng mã đã dùng | Mã bị từ chối; mã mới ở bước thời gian sau vẫn dùng được | PENDING |
| A07 | SR-12 | So sánh thông báo khi sai username, sai mật khẩu, sai TOTP | Cùng thông báo chung, không lộ tình trạng tài khoản | PENDING |
| A08 | SR-14 | Mở BASE_URL + `/admin/` | HTTP 404, không mở form admin cũ | PENDING |
| A09 | SR-12 | Sau khi cả hai tài khoản đã đăng ký, nhờ TV5 tắt cờ; mở trang enroll trong phiên mới | HTTP 404 và không còn link thiết lập trên form login; thiết bị đã đăng ký vẫn đăng nhập được | PENDING |
| A10 | SR-12 | Đăng xuất bằng nút trên trang rồi mở lại ADMIN_ROOT | Phải xác thực MFA lại | PENDING |
| A11 | SR-12 | Sau khi đăng nhập, đợi hơn 30 phút rồi thử mở admin | Phiên MFA hết hạn; yêu cầu đăng nhập lại | PENDING |
| A12 | SR-11 | Cuối buổi, đăng nhập support thành công để xóa lỗi tài khoản trước đó, đăng xuất; nhập sai TOTP 5 lần, rồi thử mã mới đúng | Lần đúng vẫn bị chặn; thử lại sau khi cửa sổ giới hạn 15 phút hết hạn thì thành công | PENDING |
| A13 | SR-12 | Phối hợp TV5: giữ một phiên support đã đăng nhập, TV5 thu hồi đúng thiết bị; tải lại trang admin | Phiên cũ bị từ chối ở yêu cầu tiếp theo; đăng ký lại bằng khóa mới khi TV5 mở cờ, rồi tắt cờ | PENDING |
| A14 | SR-12 | Khi có lịch test riêng, đổi mật khẩu tài khoản thử nghiệm qua trang đổi mật khẩu admin | Phải qua MFA lại; mật khẩu cũ không đăng nhập được, mật khẩu mới và mã mới đăng nhập được | PENDING |

A14 cần phối hợp với người giữ mật khẩu test trong Key Vault để thông tin tài khoản thử nghiệm không bị lệch. A12 và A13 không thực hiện giữa lúc người khác đang dùng tài khoản đó để demo. Thu hồi thiết bị không xóa bộ đếm sai còn hiệu lực; hết khóa rồi mới đánh giá lần đăng nhập mới.

## 4. Phân quyền trên Azure

Tạo khách thử nghiệm trước; support không được tạo khách. `USER_ID` trong đường dẫn bên dưới phải thay bằng ID của đúng tài khoản thử nghiệm.

| Mã | Yêu cầu | Thao tác | Kết quả mong đợi | Kết quả thực tế / ảnh |
|---|---|---|---|---|
| B01 | SR-13 | Superuser mở danh sách người dùng | Thấy khách và staff; vào được chức năng quản lý theo chính sách | PENDING |
| B02 | SR-13 | Support mở danh sách người dùng | Chỉ thấy khách; không thấy chính mình, superuser hoặc staff khác | PENDING |
| B03 | SR-13 | Support mở trang sửa khách thử nghiệm | Username chỉ đọc; chỉ sửa được trạng thái hoạt động; không có trường cấp quyền/group | PENDING |
| B04 | SR-13 | Support tắt rồi bật lại trạng thái của khách thử nghiệm | Lưu thành công, trạng thái thay đổi đúng; không thay quyền hoặc mật khẩu | PENDING |
| B05 | SR-13 | Support mở trực tiếp ADMIN_ROOT + `auth/user/USER_ID/change/` với ID của superuser, staff khác và chính support | Không mở được form sửa mục tiêu, không thay đổi tài khoản; có thể chuyển về danh sách thay vì trả 403 | PENDING |
| B06 | SR-13 | Support mở trực tiếp ADMIN_ROOT + `auth/user/add/` | HTTP 403, không tạo được user | PENDING |
| B07 | SR-13 | Support mở ADMIN_ROOT + `auth/user/USER_ID/password/` với ID khách thử nghiệm | HTTP 403, không đổi mật khẩu khách | PENDING |
| B08 | SR-13 | Cả superuser và support mở trang sửa khách; kiểm tra action danh sách và URL `auth/user/USER_ID/delete/` | Không có nút/action xóa, truy cập delete bị chặn; khách vẫn tồn tại | PENDING |

Ẩn trường trên giao diện chưa chứng minh server chặn POST nâng quyền. Bộ test local phải có bằng chứng các ca `test_forged_privilege_fields_are_ignored`, `test_save_model_also_blocks_direct_escalation`, `test_staff_cannot_edit_own_privileges`, `test_no_user_can_be_deleted_even_by_superuser`. Nếu kiểm tra POST thật trên Azure, chỉ dùng khách thử nghiệm đã thống nhất, giữ CSRF hợp lệ và xác minh lại quyền bằng superuser; không áp dụng payload vào tài khoản dùng thật.

## 5. Test tự động và bằng chứng kỹ thuật

Chạy tại thư mục có `manage.py`, trên môi trường dev/test. Không chạy Django test với database production. Lệnh toàn bộ suite đã bao gồm các test TV2; không cần chạy lại riêng `test mfa` chỉ để có thêm số lần chạy.

```powershell
.\.venv\Scripts\python.exe manage.py check --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py test --settings=config.settings.dev -v 2
.\.venv\Scripts\python.exe docs/review-tv2/probe_checks.py
.\.venv\Scripts\python.exe manage.py tv2_integration_report --strict --settings=config.settings.dev
```

Lưu log, Python version, commit và kết quả CI Python 3.13 của cùng phiên bản. `--strict` báo lỗi khi app phụ thuộc còn thiếu; ghi PENDING tích hợp, không sửa test để che trạng thái này. CI cần có Tests/SAST/SCA đạt; kết quả local không thay cho kết quả CI.

Các ca kỹ thuật đã có trong suite và cần đối chiếu log:

- RFC 6238 đầy đủ 18 vector SHA1/SHA256/SHA512, HOTP, mã sai/ngoài cửa sổ, chống phát lại và yêu cầu đồng thời.
- Khóa TOTP mã hóa; khóa hỏng/giải mã lỗi thì từ chối an toàn; model không cho một tài khoản có nhiều thiết bị.
- CSRF login/enroll bị thiếu token trả 403; phương thức không hợp lệ bị từ chối.
- Phiên chỉ có mật khẩu, proof giả, proof chép sang phiên khác, hết hạn/đổi mật khẩu/thu hồi thiết bị đều không vượt cổng MFA.
- Đăng ký chỉ khi mở cờ; pending không phải phiên đăng nhập, hết hạn 10 phút; không ghi đè thiết bị đã có.
- POST giả cấp quyền/group/đổi mật khẩu khách bị chặn hoặc bỏ qua; cấm xóa đơn lẻ và hàng loạt, kể cả superuser.
- Giới hạn tài khoản và IP, không vượt giới hạn bằng header IP giả; bộ đếm không lưu rõ username/IP.
- Audit đổi mật khẩu, đăng nhập/đăng xuất/thiết lập/thu hồi; không ghi mật khẩu, OTP, khóa bí mật vào log.
- Chính sách mật khẩu dùng chung và settings production từ chối cấu hình admin/SECRET_KEY không hợp lệ.

## 6. Bằng chứng cần phối hợp để chốt toàn bộ TV2

| Mục | Người phối hợp | Cần kiểm tra trên môi trường thật | Trạng thái |
|---|---|---|---|
| SR-12 - form khách | TV1 | Staff bị từ chối ở form đăng nhập khách; không vào admin qua phiên mật khẩu đơn thuần | PENDING |
| Audit tích hợp | TV1/TV5 | Có sự kiện MFA/quản trị trong log; khi app audit đã có thì xác minh sự kiện trong database, không có dữ liệu xác thực | PENDING |
| FR-07 - danh mục/sản phẩm/đơn | TV3 | Model và service thật đã tích hợp; role inventory/orders/manager được cấp đúng; quản lý theo quyền; chuyển pending -> confirmed -> shipped -> completed; chuyển sai bị từ chối, dòng đơn chỉ đọc, không tạo/xóa đơn | PENDING |
| DR-07 - quyền database | TV5 | Chạy `db_security_report` bằng tài khoản runtime ứng dụng, lưu CURRENT_USER/TLS/SHOW GRANTS; không có GRANT OPTION/CREATE ROUTINE hoặc quyền rộng trái chính sách | PENDING |
| Mã hóa TOTP thực tế | TV5 | Xác minh cột encrypted_secret lưu ciphertext Fernet; không xuất ciphertext/khóa gốc vào tài liệu công khai | PENDING |
| CI/deploy đúng phiên bản | TV5 | CI Python 3.13 và security scans đạt; xác định commit đang chạy, lưu URL job và kết quả triển khai | PENDING |

Lệnh DR-07 do TV5 chạy trên môi trường đã có cấu hình database Azure, bằng đúng tài khoản runtime (không dùng tài khoản migrate để chứng minh quyền runtime):

```bash
python manage.py db_security_report --settings=config.settings.production
```

Ảnh không có nút cấp quyền hoặc test chính sách GRANT ở local không thay thế `SHOW GRANTS` từ MySQL thật. Chưa có model/service TV3 thì ghi FR-07 chờ tích hợp, không đánh dấu PASS từ các test adapter.

## 7. Hồ sơ bàn giao và tiêu chí kết thúc

- Bảng A/B được điền kết quả thực tế, thời gian, commit và ảnh/log; ghi rõ những ca chưa thực hiện.
- Tối thiểu bộ ảnh: form MFA trống; superuser sau đăng nhập; support sau đăng nhập; sai TOTP; mã dùng lại; giới hạn 5 lần; form sửa khách của support; từ chối đường dẫn sửa staff; cấm xóa; `/admin/` 404; enroll 404 sau khi tắt cờ. Thêm ảnh giao diện 390px theo hướng dẫn TV2.
- Log test tự động và CI của phiên bản tương ứng; không gộp kết quả local với kết quả Azure.
- Cập nhật `docs/bao-cao/TV2_quan_tri_mfa_phan_quyen.md` bằng kết quả thực tế.
- Cập nhật mô hình mối đe dọa và ma trận quyền trong `docs/TV2_MO_HINH_MOI_DE_DOA.md`; đối chiếu từng biện pháp với ca test.
- Cập nhật slide `docs/slides/TV2_bao_mat_quan_tri.pptx` (yêu cầu 15-20 slide) bằng ảnh demo và tình trạng tích hợp hiện tại.
- Có bằng chứng DR-07 và FR-07/SR-12 tích hợp trước khi tuyên bố hoàn thành toàn bộ TV2. Nếu còn phụ thuộc, ghi rõ phần TV2 đã kiểm chứng và phần chờ người phụ trách.
- Sau buổi test: hoàn lại trạng thái khách thử nghiệm, đóng đăng ký TOTP, phối hợp vô hiệu hóa tài khoản tạm sau khi thu thập đủ bằng chứng.

## 8. Mẫu ghi một lần thử

```text
Mã test:
Ngày giờ (Asia/Saigon):
Môi trường / commit:
Vai trò tài khoản:
Dữ liệu và điều kiện trước test:
Thao tác:
Kết quả mong đợi:
Kết quả thực tế / HTTP status:
PASS / FAIL / PENDING:
Ảnh hoặc log (đã che dữ liệu xác thực):
Phục hồi dữ liệu sau test:
```
