# QA-07 – Mô hình mối đe dọa và ma trận phân quyền

Phạm vi triển khai: TV2; các hàng phụ thuộc có ghi rõ. Đối chiếu test trong `mfa/tests.py` và yêu cầu gốc trong `YEU_CAU.md`.

## 1. Tài sản, điểm vào và ranh giới tin cậy

Tài sản: mật khẩu băm của người dùng, khóa TOTP, bộ đếm bước đã dùng, phiên quản trị, quyền người dùng, sản phẩm/tồn kho, trạng thái đơn, nhật ký kiểm toán và tài khoản CSDL.

Điểm vào: form đăng nhập khách, form admin riêng, thiết lập thiết bị, mọi URL ModelAdmin, management command và kết nối MySQL. Browser và mọi trường POST/header là dữ liệu không tin cậy. Server xác thực rồi quyết định quyền; session có mật khẩu chưa đủ quyền vào admin. Người vận hành CLI và tài khoản migrate có quyền cao hơn ứng dụng web, phải tách quyền vận hành theo TV5.

```mermaid
flowchart LR
  B[Trình duyệt không tin cậy] --> L[Mật khẩu + TOTP]
  B --> E[Thiết lập khi cờ bật]
  L --> G[Cổng kiểm tra phiên MFA]
  E --> G
  G --> P[Quyền Django + chính sách từng đối tượng]
  P --> U[Quản lý khách: chỉ trạng thái]
  P --> S[Admin sản phẩm / service đơn TV3]
  L --> D[(Khóa Fernet + bước đã dùng)]
  P --> A[Log an toàn / audit TV1]
  S --> DB[(MySQL: quyền DML theo bảng)]
```

## 2. Mối đe dọa, biện pháp và bằng chứng

| Tài sản / mối đe dọa | Biện pháp | Cách kiểm chứng |
|---|---|---|
| Mật khẩu staff bị lộ | Bắt buộc mật khẩu + mã TOTP; backend từ chối staff ở form khách | `test_customer_form_rejects_staff`, `test_password_only_staff_session_cannot_open_admin` |
| Dò TOTP hoặc mật khẩu admin | 5 lần sai/IP+tên, 40 lần sai/IP và 30 lần sai/tài khoản (mọi IP) trong 15 phút; TOTP giới hạn 5 lần/tài khoản chỉ sau mật khẩu đúng; hoàn lại lượt thành công | `ThrottleReviewTests` (gồm `test_account_limit_holds_across_rotating_ips`), `test_counter_keys_hide_usernames_and_ips` |
| Giả header IP để né giới hạn hoặc gộp người dùng sau proxy | Chỉ tin peer trong `DJANGO_TRUSTED_PROXY_CIDRS`; đọc XFF từ phải sang trái; IP dùng chung cho throttle và audit | `TrustedProxyTests`, `test_forty_failures_behind_proxy_do_not_block_another_client` |
| Phát lại mã hợp lệ / hai yêu cầu cùng dùng mã | Lưu bước đã dùng; cập nhật có điều kiện nguyên tử, ràng buộc cả khóa thiết bị | `test_correct_code_consumed_once`, `test_stale_device_cannot_replay`, `test_stale_device_cannot_use_replaced_secret` |
| Đọc/sửa khóa TOTP trong CSDL | Fernet TV5; xác thực lỗi trả thất bại; không đăng ký model khóa vào admin | `test_device_secret_is_encrypted`, `test_corrupted_secret_fails_closed`, test TV5 về sai khóa |
| Chiếm phiên chỉ có mật khẩu, giả hoặc sao chép bằng chứng MFA | Bằng chứng ký, ràng buộc user/thiết bị/hash mật khẩu, hết hạn tối đa 30 phút | Các test `SessionGateTests` về proof, superuser, thu hồi và hết hạn |
| Kẻ có mật khẩu tự gắn thiết bị mới | Ngoài cờ và mật khẩu, cần mã cấp riêng từ CLI, dùng một lần trong 10 phút, gắn tài khoản và hash mật khẩu; xác minh lại lúc tạo thiết bị | `EnrollmentAuthorizationTests`, `EnrollmentTests` |
| Staff nâng quyền bằng POST ẩn hoặc đổi mật khẩu khách | Ẩn user staff; chỉ cho đổi `is_active`; kiểm tra lại ở `save_model`; chặn URL đổi mật khẩu; không có GroupAdmin | `test_forged_privilege_fields_are_ignored`, `test_save_model_also_blocks_direct_escalation`, `test_staff_cannot_reset_customer_password` |
| Xóa tài khoản để mất dấu vết | Tắt delete/action ở admin; hàm xóa từ chối; TV5 không cấp DELETE cho `auth_user` | `test_no_user_can_be_deleted_even_by_superuser`, test quyền CSDL TV5 |
| Gán tùy ý trạng thái/giá/chủ đơn qua admin | Mọi field đơn chỉ đọc; action gọi service TV3; không update trực tiếp | `OrderAdminContractTests`, `OrderAdminReviewTests` (trang đơn chỉ xem), `orders/lifecycle_tests/test_admin_integration.py` |
| CSRF trên đăng nhập hoặc thiết lập thiết bị | Middleware CSRF và token trên mọi form; chỉ GET/POST; GET không đăng nhập | Test CSRF login/enroll và valid CSRF login |
| Khám phá `/admin/` | Không mount URL mặc định; đường dẫn riêng bắt buộc trên production | `test_old_admin_url_returns_404`, `AdminSettingsTests`; URL không thay MFA/phân quyền |
| Log lộ bí mật hoặc bị chèn dòng giả | Chỉ ghi trường cho phép, không ghi mật khẩu/OTP/khóa/mã cấp phép; JSON escape dữ liệu không tin cậy; audit chỉ lưu id tài khoản (`actor`), IP đã kiểm chứng qua proxy tin cậy và User-Agent đã lọc ký tự điều khiển; không lưu tên đăng nhập (tên gõ khi đăng nhập sai chỉ lưu HMAC) | `AuditContextReviewTests`, `AdminAuditReviewTests`, `test_audit_logs_do_not_contain_credentials` |
| Thiếu thông tin truy vết MFA | Logger INFO có console handler; API audit CSDL nhận request, tên đã nhập, IP kiểm chứng, User-Agent; đổi mật khẩu cũng có audit | `AuditContextReviewTests`, `LoggingRegressionTests`, `PasswordRegressionTests` |
| Đặt mật khẩu không thể dùng ở form MFA | Validators dùng chung giới hạn 12–128 ký tự, chặn mật khẩu phổ biến/toàn số trên form Django | `PasswordRegressionTests`; kiểm tra tạo, tự đổi, reset và đăng nhập với mật khẩu 128 ký tự |
| Role đơn không xem được dòng đơn hoặc sửa dòng đơn trái phép | Cấp `orders.view_orderitem` cho orders/manager; inline vẫn cấm thêm/sửa/xóa | `OrderInlineRegressionTests`, `AdminCSPRegressionTests` |
| Lưu trang sửa sản phẩm cũ ghi đè tồn kho vừa bán (bán vượt kho) | Tồn kho chỉ đọc trên trang sửa; nhân viên nhập số điều chỉnh (+/-), cộng trên hàng đã khóa | `ProductStockTests.test_saving_a_stale_page_keeps_sales_made_meanwhile` |
| Dò mật khẩu admin bằng nhiều IP | Bộ đếm theo tài khoản 30 lần/15 phút, chặn cả mật khẩu đúng | `test_correct_password_and_code_refused_after_distributed_failures` |
| Tạo tài khoản giả mạo tên (chữ Cyrillic) qua admin | Form tạo/sửa user chỉ nhận tên ASCII 3–150 ký tự, trùng không phân biệt hoa thường | `AdminUsernameTests` |
| Phiên khách cũ còn sống sau khi được cấp vai trò staff | `set_staff_role` và `revoke_admin_mfa` hủy mọi phiên của tài khoản | `test_role_assignment_ends_existing_customer_sessions` |
| Leo quyền từ tài khoản MySQL ứng dụng | Không GRANT OPTION/CREATE ROUTINE/DDL; tài khoản migrate riêng | Test `dbsec` và `test_mfa_runtime_tables_have_no_ddl_or_grant_option`; SHOW GRANTS thật chờ TV5 |

Giới hạn: TOTP không bảo vệ trước mọi hình thức phishing theo thời gian thực. Phải cấu hình đúng CIDR ingress và ngăn truy cập trực tiếp giả mạo proxy. Những người thật sự chung IP công cộng/NAT vẫn dùng chung giới hạn IP; kẻ đã có mật khẩu đúng vẫn có thể làm chạm giới hạn TOTP của tài khoản. Bộ test local và stale-object chưa thay thế load test nhiều kết nối MySQL thật hoặc kiểm tra cấu hình Azure.

## 3. Ma trận quyền ứng dụng

Mọi quyền staff bên dưới đều yêu cầu `is_active`, `is_staff`, phiên đã qua TOTP và permission Django tương ứng. `support`, `inventory`, `orders`, `manager` được cấp qua `set_staff_role`; khách có thể bị vô hiệu hóa, không bị xóa.

| Hành động × đối tượng | Ẩn danh | Khách | Support | Inventory | Orders | Manager | Superuser |
|---|---|---|---|---|---|---|---|
| Vào admin | Không | Không | MFA | MFA | MFA | MFA | MFA |
| Xem/bật/tắt tài khoản khách | Không | Không | Có | Không | Không | Có | Có |
| Xem/sửa tài khoản staff khác | Không | Không | Không | Không | Không | Không | Có |
| Tự sửa cờ staff/superuser/quyền | Không | Không | Không | Không | Không | Không | Có |
| Đổi mật khẩu khách bằng admin | Không | Không | Không | Không | Không | Không | Có |
| Tạo tài khoản bằng admin | Không | Không | Không | Không | Không | Không | Có |
| Xóa tài khoản bất kỳ | Không | Không | Không | Không | Không | Không | Không |
| Quản lý danh mục/sản phẩm/kho | Không | Không | Không | Có | Không | Có | Có |
| Xem đơn/chuyển trạng thái hợp lệ | Không | Chỉ đơn của mình ngoài admin | Không | Không | Có | Có | Có |
| Xem dòng đơn trong admin | Không | Không | Không | Không | Có | Có | Có |
| Sửa giá/chủ đơn/dòng đơn trong admin | Không | Không | Không | Không | Không | Không | Không |
| Đăng ký TOTP mới | Không | Không | Cờ bật + mật khẩu + mã cấp riêng + TOTP | Tương tự | Tương tự | Tương tự | Tương tự |
| Thay/thu hồi khóa TOTP qua web | Không | Không | Không | Không | Không | Không | Không |

Quyền khách với giỏ/đơn ngoài admin do TV3 kiểm tra theo chủ sở hữu (IDOR trả 404). Không suy ra quyền staff từ việc sở hữu đơn; action admin luôn cần permission theo model và service kiểm tra quy trình.

Người có quyền chạy management command ngoài web có thể cấp vai trò/thu hồi thiết bị. Đây là ranh giới vận hành, không phải role được cấp trong giao diện. Quyền superuser vẫn bị cổng MFA, cấm xóa user và ràng buộc quy trình đơn.

## 4. Ma trận quyền CSDL (DR-07)

| Chủ thể | Quyền | Trạng thái kiểm chứng |
|---|---|---|
| Tài khoản ứng dụng | DML theo bảng; user không DELETE; audit/admin log/order item chỉ SELECT, INSERT; không DDL/GRANT OPTION/CREATE ROUTINE | Chính sách + test TV5 có sẵn; bổ sung test bảng MFA |
| Tài khoản migrate | Chạy migration và cấp lại quyền; không dùng để chạy website | Theo nền tảng TV5 |
| Staff/superuser web | Không được nhận mật khẩu hoặc quyền quản trị MySQL | Không có chức năng quản lý GRANT trong admin |

Ảnh `SHOW GRANTS` bằng tài khoản ứng dụng trên MySQL/Azure phải bổ sung khi nghiệm thu. SQLite không hỗ trợ GRANT nên không phải bằng chứng DR-07 thực tế.
