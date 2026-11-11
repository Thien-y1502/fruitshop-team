# TV2 – Quản trị, xác thực hai bước và phân quyền

## 1. Phạm vi và kiến trúc

TV2 triển khai các yêu cầu SR-11 → SR-14, lớp quản trị của FR-07, phần chống leo thang đặc quyền của DR-07, QA-07 và DL-02. Các yêu cầu được đối chiếu trong `docs/TV2_KIEM_TRA.md`; mô hình mối đe dọa và ma trận quyền nằm tại `docs/TV2_MO_HINH_MOI_DE_DOA.md`.

Ứng dụng dùng `SecureAdminSite` thay cho admin mặc định. Việc xác thực mật khẩu không cấp quyền quản trị ngay: phải xác thực TOTP, thiết bị còn hoạt động và bằng chứng MFA phù hợp phiên hiện tại. Khóa bí mật của thiết bị được bảo vệ bằng Fernet có sẵn từ TV5. API audit TV1 và service đơn hàng TV3 được gọi qua các adapter có hợp đồng rõ ràng.

## 2. Xác thực hai bước – SR-11, SR-12

TOTP sử dụng moving factor `floor(UnixTime / 30)`, HMAC và dynamic truncation theo RFC 4226/6238. Triển khai chỉ dùng thư viện chuẩn Python cho thuật toán. Khi đăng nhập, mã có 6 chữ số ASCII, thuật toán SHA1 và chấp nhận bước hiện tại cùng hai bước lân cận để xử lý lệch đồng hồ. Các giá trị ứng viên được so sánh bằng `hmac.compare_digest`. Bộ test dùng toàn bộ 18 vector phụ lục B cho SHA1/SHA256/SHA512 và vector HOTP.

Mỗi tài khoản có tối đa một `TOTPDevice`. Model lưu `encrypted_secret`, bước đã sử dụng gần nhất, trạng thái hoạt động và ngày tạo. Khi mã khớp, server cập nhật `last_step` bằng điều kiện `last_step < step`, `is_active=True` và ciphertext vẫn giống thiết bị đang kiểm tra. Một yêu cầu đọc dữ liệu cũ không thể dùng lại mã hoặc dùng khóa vừa bị thay. Chỉ khi cập nhật thành công mới tạo phiên MFA.

Sai khóa giải mã hoặc ciphertext bị sửa được coi là xác thực thất bại, không cho người dùng bỏ qua bước MFA. Mã đúng đã dùng để xác nhận thiết bị cũng bị tiêu thụ; người dùng phải chờ mã mới nếu đăng xuất và đăng nhập lại ngay.

Bộ đếm giới hạn 5 lần sai/IP+tên và 40 lần sai/IP trong 15 phút. Sau khi mật khẩu đúng, có thêm giới hạn 5 lượt TOTP/tài khoản trên mọi IP để chống dò mã phân tán. Các lần đang kiểm tra được giữ chỗ bằng cập nhật có điều kiện; xác thực thành công hoàn lại đúng lượt vừa giữ trên mọi bộ đếm, không xóa lỗi trước đó. Thất bại khi giữ nhiều bộ đếm được rollback cùng transaction. Khóa bộ đếm là HMAC. IP được phân giải qua `core/request_ip.py`, chỉ chấp nhận XFF khi peer thuộc `DJANGO_TRUSTED_PROXY_CIDRS`, đọc từ phải sang trái. Thông báo lỗi giống nhau cho tên sai, mật khẩu sai, mã sai và tài khoản bị khóa.

Thiết lập thiết bị mặc định bị tắt bởi `TOTP_ENROLLMENT_ENABLED=0`. Khi mở đăng ký, staff phải nhập mật khẩu và mã cấp riêng từ `authorize_admin_mfa <user_id>`. Người vận hành xác minh danh tính trước khi cấp mã; mã ngẫu nhiên 256 bit được băm trong `TOTPEnrollmentGrant`, gắn tài khoản/hash mật khẩu, hạn 10 phút và bị xóa khi tạo thiết bị thành công. Khóa TOTP tạm được mã hóa trong session phía server. Xác nhận kiểm tra lại tài khoản và grant trong transaction, không ghi đè thiết bị đang có. Cấp lại mã vô hiệu phiên đăng ký cũ; mất thiết bị cần thu hồi bằng command rồi cấp mã đăng ký mới.

## 3. Phiên và đường dẫn quản trị – SR-12, SR-14

Backend mật khẩu mặc định từ chối tài khoản staff/superuser ngoài request do luồng MFA cho phép ở bước kiểm tra mật khẩu. Form khách được cung cấp lớp `CustomerAuthenticationForm` để TV1 tích hợp thêm. Một staff đã có session chỉ bằng mật khẩu vẫn không được `SecureAdminSite.has_permission` chấp nhận.

Bằng chứng MFA được ký, gắn user ID, device ID, fingerprint ciphertext, hash xác thực mật khẩu và mã phiên. Không thể sao chép proof sang một phiên khác của cùng tài khoản. Thời hạn tối đa 30 phút; phiên đổi mã khi đăng nhập. Thu hồi, vô hiệu hóa hoặc thay khóa thiết bị làm các phiên cũ bị từ chối ở yêu cầu kế tiếp. Superuser cũng phải tuân thủ cổng này. Cookie production sử dụng tên `__Host-sessionid`, Secure, HttpOnly và SameSite=Strict; các yêu cầu HTTPS/header toàn site vẫn thuộc TV4.

URL quản trị đọc từ `DJANGO_ADMIN_URL`; production từ chối cấu hình thiếu hoặc đường dẫn không hợp lệ. `/admin/` không nằm trong URLconf và trả 404. Đường dẫn riêng bổ sung việc hạn chế khám phá; quyền truy cập vẫn do mật khẩu, TOTP và permission quyết định.

## 4. Phân quyền và chống leo thang – SR-13

Các role staff được cấp theo danh sách permission cụ thể bằng management command. Staff hỗ trợ chỉ thấy tài khoản khách và chỉ có thể thay `is_active`; không được tạo user, sửa mình hoặc staff khác, tự thêm quyền, gán group hoặc đổi mật khẩu khách. Ngoài việc giới hạn field và queryset, bước `save_model` kiểm tra lại các field ngoài phạm vi cho phép. Các hàm xóa và bulk delete đều bị chặn, kể cả đối với superuser. Log thay đổi tài khoản chỉ ghi ID, không ghi username trong `object_repr`.

Admin đơn hàng giữ mọi dữ liệu ở chế độ chỉ đọc, không cho tạo/xóa và chỉ có action xác nhận, giao hàng, hoàn tất. Action gọi service TV3 thay vì cập nhật field trạng thái. Test hợp đồng chứng minh action truyền `order_id`, `actor`, `target_status` và xử lý `ValidationError`; cần TV3 cung cấp model/service thật để chứng minh quy trình, tồn kho và audit thực tế. Admin danh mục/sản phẩm có tìm kiếm, lọc và quản lý theo quyền Django khi app TV3 được cài.

## 5. Chống leo thang đặc quyền ở CSDL – DR-07

Chính sách TV5 cấp quyền DML theo từng bảng, không cấp GRANT OPTION hay CREATE ROUTINE. Bảng user chỉ SELECT/INSERT/UPDATE, các bảng lịch sử chỉ SELECT/INSERT. Bảng MFA được cấp DML để cập nhật bước đã dùng và bộ đếm. Ứng dụng không có màn hình cấp quyền MySQL; tài khoản migrate được tách khỏi tài khoản chạy website.

Test TV2 xác nhận bảng MFA không nhận quyền cấm từ chính sách. **Chưa có bằng chứng SHOW GRANTS trên MySQL/Azure trong workspace này**. Khi ghép báo cáo, TV5 bổ sung ảnh lệnh chạy bằng đúng tài khoản ứng dụng; không dùng dry-run hay báo cáo SQLite làm bằng chứng quyền CSDL đã được áp dụng.

## 6. Kiểm thử và minh chứng

Cập nhật review 02/11/2026: bổ sung kiểm thử đăng ký bằng mã cấp riêng, hoàn lượt đăng nhập đúng, cách ly client sau proxy, chống khóa tài khoản bằng mật khẩu sai và thông tin audit. Audit TV1 hiện đã tích hợp: nhận request, tên nhập, IP kiểm chứng và User-Agent; log không chứa bí mật xác thực. Xem [bản sửa và hướng dẫn triển khai](../review-tv2/SUA_BAO_MAT_20261102.md), [kết quả local](../minh-chung/TV2_sua_bao_mat_20261102.txt). Kết quả lịch sử dưới đây thuộc lần review trước.

Cập nhật sau review 23/10/2026: 120 test thường (103 TV2) và 6 probe độc lập đều đạt local. Đã bổ sung 13 test hồi quy cho log INFO thực tế, audit tự đổi mật khẩu, từ chối mật khẩu ngoài 12–128 ở tạo/đổi/reset, đăng nhập với mật khẩu 128 ký tự, quyền xem nhưng không sửa dòng đơn và kiểm tra SECRET_KEY production. Kết quả mới nhất: `docs/minh-chung/TV2_sau_sua_loi_20261023.txt`; chi tiết thay đổi ngoài vùng TV2 được ghi trong `docs/review-tv2/BAN_GIAO_SAU_SUA_LOI.md` để thành viên sở hữu review.

Chạy `manage.py check`, `makemigrations --check --dry-run`, `manage.py test mfa`, `manage.py test` và Bandit mức Medium/High. Kết quả thực tế, phiên bản công cụ và hạn chế môi trường được lưu trong `docs/minh-chung/TV2_ket_qua_kiem_tra.txt`; không tuyên bố CI, Semgrep, pip-audit hoặc Azure đã được kiểm tra nếu chưa có kết quả thật.

Các nhóm kiểm thử: vector chuẩn; đúng/sai/phát lại mã; giới hạn nhiều IP và header giả; khóa hỏng; phiên giả/hết hạn/không MFA; CSRF; hết hạn thiết lập; POST nâng quyền; cấm xóa; command thu hồi/cấp role/dọn bộ đếm; hợp đồng audit và service đơn.

| Hình | Nội dung | File |
|---|---|---|
| TV2-01 | Form quản trị có mật khẩu và TOTP | `minh-chung/tv2/01_dang_nhap_quan_tri.png` |
| TV2-02 | Mã TOTP sai bị từ chối | `minh-chung/tv2/02_sai_totp.png` |
| TV2-03 | Trang quản trị sau khi xác thực hai bước | `minh-chung/tv2/03_trang_quan_tri.png` |
| TV2-04 | Form ở chiều rộng 390px | `minh-chung/tv2/04_dang_nhap_390px.png` |

Ảnh được chụp từ trình duyệt local với tài khoản và CSDL minh chứng riêng. Không đưa khóa thiết lập vào ảnh. Bộ screenshot không thay thế bằng chứng MySQL hoặc chức năng TV3.

## 7. Phần cần phối hợp nghiệm thu

1. TV1 cung cấp form khách và `audit.services.record_event`, kiểm tra sự kiện được ghi vào CSDL thực.
2. TV3 cung cấp Category/Product/Order/OrderItem và service chuyển trạng thái; kiểm tra admin với dữ liệu thật, trạng thái sai và quyền không đủ.
3. TV4 hoàn thiện settings production/header theo phần phân công, xác nhận proxy và cookie trên HTTPS.
4. TV5 thu thập SHOW GRANTS bằng tài khoản ứng dụng, chạy lại CI với Python 3.13 và deploy staging.

Slide DL-02 có 18 trang, bao gồm demo đăng nhập sai/đúng, chống leo quyền và trạng thái tích hợp. Nhóm cần cập nhật ảnh site thật, kết quả CI và nội dung của TV1/TV3/TV4/TV5 trước khi dùng làm slide nghiệm thu toàn bộ đồ án.

## 8. Tài liệu tham khảo

- RFC 6238, thuật toán và phụ lục B: https://www.rfc-editor.org/rfc/rfc6238
- Django 5.2, admin site và permission hooks: https://docs.djangoproject.com/en/5.2/ref/contrib/admin/
- Django 5.2, authentication backend: https://docs.djangoproject.com/en/5.2/topics/auth/customizing/
