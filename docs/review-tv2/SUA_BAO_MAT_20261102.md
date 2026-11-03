# TV2 — sửa review bảo mật ngày 02/11/2026

## Kết luận kiểm tra

Cả bốn nhận xét có cơ sở trong mã nguồn ở commit `c497119`:

1. Khi `TOTP_ENROLLMENT_ENABLED=1`, `/mfa/enroll/` chỉ kiểm tra mật khẩu staff chưa có thiết bị, tự cấp khóa TOTP, rồi cấp phiên quản trị sau xác nhận. Kẻ có mật khẩu có thể tự tạo yếu tố thứ hai. Đây là chiếm quyền qua đăng ký thiết bị, không phải form đăng nhập bỏ qua kiểm tra TOTP.
2. `_attempt()` lấy `REMOTE_ADDR`, có thể là proxy. `reserve_attempts()` tăng bộ đếm IP nhưng đăng nhập đúng chỉ xóa bộ đếm tài khoản. Sau 40 lượt được ghi nhận trong cửa sổ 15 phút, lượt tiếp theo bị chặn cho mọi người dùng chung IP đó. Các trang/phiên đã xác thực không bị bộ đếm này khóa trực tiếp.
3. Bộ đếm tên tài khoản được tăng trước khi kiểm tra mật khẩu và dùng chung mọi IP. Chỉ biết tên cũng có thể làm chạm ngưỡng 5 lần, chặn chủ tài khoản từ nơi khác.
4. Adapter audit gọi API cũ, không truyền request; lỗi đăng nhập có actor `None` nên thiếu tên nhập, IP và User-Agent.

Trạng thái cờ và tài khoản test trên staging do người review mô tả; bản sửa này không truy vấn Azure và không thử tấn công staging để xác nhận.

## Thay đổi

- Thêm `TOTPEnrollmentGrant` và migration `mfa/0002_totpenrollmentgrant.py`. Người vận hành xác minh chủ tài khoản rồi chạy `authorize_admin_mfa <user_id>`. Mã ngẫu nhiên 256 bit được in một lần, CSDL chỉ lưu SHA-256; hạn 10 phút, gắn tài khoản và hash mật khẩu. Cấp mã mới thay mã cũ và vô hiệu phiên đăng ký cũ. Xác nhận thiết bị kiểm tra lại quyền cấp trong transaction rồi xóa grant. Mã đã dùng không dùng lại được sau thu hồi thiết bị. Không đăng ký model này vào Django admin.
- Giới hạn 5 lần sai/IP+tên, 40 lần sai/IP, cửa sổ 15 phút. Giữ chỗ trước khi xác thực để hạn chế vượt ngưỡng do đồng thời; thành công hoàn đúng lượt của request trên cả IP và tài khoản, không xóa lỗi trước đó. Nếu không giữ được một bucket, transaction hoàn các bucket đã giữ. Lượt hoàn ở cửa sổ cũ không tác động cửa sổ mới.
- Giữ thêm giới hạn 5 lượt TOTP/tài khoản trên mọi IP, chỉ sau mật khẩu đúng hoặc phiên đăng ký đã được cấp phép. Người chỉ biết tên không thể tăng bộ đếm này. Mã OTP đã dùng vẫn bị từ chối.
- `core/request_ip.py` lấy client IP qua các proxy được khai báo cụ thể. Mặc định không tin header. Khi peer thuộc danh sách tin cậy, đọc XFF từ phải sang trái đến IP không tin cậy đầu tiên; header thiếu/hỏng/không có client hợp lệ bị từ chối ở MFA và không tạo bộ đếm chung cho proxy.
- Audit và throttle dùng chung IP. Audit CSDL/console có username, IP và User-Agent; dữ liệu giới hạn độ dài, console JSON escape xuống dòng. Không lưu password, OTP, secret hoặc mã cấp phép trong audit. Sự kiện thất bại không gán người đã xác thực cho tên nhập chưa kiểm chứng.

## Áp dụng bản sửa

1. Chạy `python manage.py migrate` trước khi dùng mã mới. Trên MySQL, chạy lại bước cấp quyền runtime theo quy trình TV5 cho bảng mới `mfa_totpenrollmentgrant`; chính sách sẵn có không cấp thêm DDL/GRANT OPTION. Workflow triển khai hiện có bước migrate/reset grants.
2. Cấu hình `DJANGO_TRUSTED_PROXY_CIDRS` bằng IP hoặc CIDR **thực tế của ingress**. Ví dụ local với proxy riêng `127.0.0.1/32`; không sao chép ví dụ này lên Azure. Chỉ thêm mạng mà toàn bộ địa chỉ được kiểm soát như proxy, không thêm toàn bộ private IP hoặc `0.0.0.0/0`/`::/0`. Phải bảo đảm client không thể đi thẳng tới ứng dụng rồi giả làm peer đáng tin.
3. Azure Container Apps nối địa chỉ nó quan sát ở cuối XFF; phần đứng trước có thể do client gửi. Xác nhận chuỗi proxy thực tế với TV4/TV5, bao gồm Front Door/App Gateway nếu có. Để `DJANGO_TRUSTED_PROXY_CIDRS` trống chỉ phù hợp kết nối trực tiếp, chưa xử lý việc gộp IP trên staging sau proxy. Nếu gunicorn/middleware đã chuẩn hóa `REMOTE_ADDR`, cần đánh giá cấu hình hiện có trước khi thêm proxy.
4. Giữ `TOTP_ENROLLMENT_ENABLED=0` ngoài thời gian cấp thiết bị. Với từng staff/superuser chưa có TOTP: xác minh danh tính, lấy user ID, chạy `python manage.py authorize_admin_mfa <user_id>`, chuyển mã qua kênh riêng; bật cờ, khởi động lại ứng dụng rồi nhập mật khẩu + mã cấp phép + TOTP trong 10 phút. Tắt cờ và khởi động lại sau khi hoàn tất. Nếu hết hạn, cấp mã mới. Không đặt mã vào URL, ticket, ảnh minh chứng hoặc commit.
5. Trên staging đã cập nhật, kiểm tra đăng nhập bằng hai client có IP khác nhau và đối chiếu IP trong audit bằng thao tác hợp lệ. Không brute-force staging. Nếu cần thiết bị thay thế, thu hồi bằng `revoke_admin_mfa <user_id>` rồi cấp mã mới. Tài khoản test không còn cần thiết nên được vô hiệu hóa theo quy trình vận hành.

Các file ngoài `mfa/` phục vụ tích hợp: `core/request_ip.py`, `audit/services.py` (TV1 dùng chung IP), cấu hình và admin site, template đăng ký, ví dụ staging, tài liệu. Thư viện không thay đổi. Chưa push, merge hoặc triển khai Azure.

## Kiểm tra

Test mới trong `mfa/tests_security_review.py` bao gồm staff/superuser chỉ có mật khẩu, mã cấp phép sai/hết hạn/khác tài khoản/cấp lại/dùng lại, xác minh grant trong transaction, đăng nhập đúng hơn 40 lần, 40 lỗi của một client sau proxy không khóa client khác, giả XFF, khóa bằng mật khẩu sai, giới hạn TOTP qua nhiều IP, hoàn lượt và ngữ cảnh audit.

Kết quả local: **168 test toàn dự án đạt**, `check` và `makemigrations --check --dry-run` đạt, Bandit không có vấn đề Medium/High. Chi tiết ở [minh chứng](../minh-chung/TV2_sua_bao_mat_20261102.txt). Migration đã được áp dụng cho SQLite local. Lệnh `check --settings=config.settings.production` chưa chạy được vì môi trường Windows hiện thiếu `mysqlclient`/`MySQLdb`; cần chạy lại trong CI/môi trường đã cài đủ requirements. Các kiểm thử dùng SQLite riêng; chưa chứng minh concurrency MySQL, CI hoặc cấu hình staging thực tế. Slide/ảnh cũ là minh chứng lịch sử; tài liệu Markdown này mô tả luồng đăng ký mới.

## Tài liệu đối chiếu

- [Microsoft — HTTP headers của Azure Container Apps ingress](https://learn.microsoft.com/en-us/azure/container-apps/ingress-overview#http-headers): chỉ IP cuối XFF do Container Apps cung cấp; các giá trị khác cần kiểm chứng.
- [OWASP — Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#account-lockout): cần tính đến việc kẻ tấn công dùng khóa đăng nhập để gây từ chối dịch vụ.
