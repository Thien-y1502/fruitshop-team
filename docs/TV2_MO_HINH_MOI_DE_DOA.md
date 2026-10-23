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
| Dò TOTP hoặc mật khẩu admin | 5 lần sai/15 phút/tài khoản, 40 yêu cầu/IP; khóa bộ đếm HMAC | `test_five_failures_block_correct_code`, `test_ip_limit_also_catches_username_rotation`, `test_counter_keys_hide_usernames_and_ips` |
| Giả header IP để né giới hạn | Dùng REMOTE_ADDR, không tin header do client gửi; giới hạn tài khoản áp dụng mọi IP | `test_forwarded_ip_changes_do_not_bypass_limit`, `test_account_limit_applies_across_source_ips` |
| Phát lại mã hợp lệ / hai yêu cầu cùng dùng mã | Lưu bước đã dùng; cập nhật có điều kiện nguyên tử, ràng buộc cả khóa thiết bị | `test_correct_code_consumed_once`, `test_stale_device_cannot_replay`, `test_stale_device_cannot_use_replaced_secret` |
| Đọc/sửa khóa TOTP trong CSDL | Fernet TV5; xác thực lỗi trả thất bại; không đăng ký model khóa vào admin | `test_device_secret_is_encrypted`, `test_corrupted_secret_fails_closed`, test TV5 về sai khóa |
| Chiếm phiên chỉ có mật khẩu, giả hoặc sao chép bằng chứng MFA | Bằng chứng ký, ràng buộc user/thiết bị/hash mật khẩu, hết hạn tối đa 30 phút | Các test `SessionGateTests` về proof, superuser, thu hồi và hết hạn |
| Kẻ có mật khẩu tự gắn thiết bị mới | Cờ mặc định tắt; phiên thiết lập 10 phút; không ghi đè thiết bị có sẵn; thu hồi bằng CLI | Các test `EnrollmentTests` |
| Staff nâng quyền bằng POST ẩn hoặc đổi mật khẩu khách | Ẩn user staff; chỉ cho đổi `is_active`; kiểm tra lại ở `save_model`; chặn URL đổi mật khẩu; không có GroupAdmin | `test_forged_privilege_fields_are_ignored`, `test_save_model_also_blocks_direct_escalation`, `test_staff_cannot_reset_customer_password` |
| Xóa tài khoản để mất dấu vết | Tắt delete/action ở admin; hàm xóa từ chối; TV5 không cấp DELETE cho `auth_user` | `test_no_user_can_be_deleted_even_by_superuser`, test quyền CSDL TV5 |
| Gán tùy ý trạng thái/giá/chủ đơn qua admin | Mọi field đơn chỉ đọc; action gọi service TV3; không update trực tiếp | `OrderAdminContractTests`; kiểm tra service với model thật chờ TV3 |
| CSRF trên đăng nhập hoặc thiết lập thiết bị | Middleware CSRF và token trên mọi form; chỉ GET/POST; GET không đăng nhập | Test CSRF login/enroll và valid CSRF login |
| Khám phá `/admin/` | Không mount URL mặc định; đường dẫn riêng bắt buộc trên production | `test_old_admin_url_returns_404`, `AdminSettingsTests`; URL không thay MFA/phân quyền |
| Log lộ mật khẩu, OTP, username | Log theo event + ID; admin log user không dùng username làm object_repr | `test_audit_logs_do_not_contain_credentials`, `test_user_admin_log_hides_username`; audit DB chờ TV1 |
| Mất log MFA do mức logger hoặc thiếu log đổi mật khẩu | Logger INFO có console handler; đổi mật khẩu thành công phát sự kiện theo user ID; API audit CSDL chờ TV1 | `LoggingRegressionTests`, `test_successful_own_password_change_emits_one_audit_event`, `test_invalid_old_password_does_not_change_password_or_emit_event` |
| Đặt mật khẩu không thể dùng ở form MFA | Validators dùng chung giới hạn 12–128 ký tự, chặn mật khẩu phổ biến/toàn số trên form Django | `PasswordRegressionTests`; kiểm tra tạo, tự đổi, reset và đăng nhập với mật khẩu 128 ký tự |
| Role đơn không xem được dòng đơn hoặc sửa dòng đơn trái phép | Cấp `orders.view_orderitem` cho orders/manager; inline vẫn cấm thêm/sửa/xóa | `OrderInlineRegressionTests`; giao diện thật chờ TV3 |
| Leo quyền từ tài khoản MySQL ứng dụng | Không GRANT OPTION/CREATE ROUTINE/DDL; tài khoản migrate riêng | Test `dbsec` và `test_mfa_runtime_tables_have_no_ddl_or_grant_option`; SHOW GRANTS thật chờ TV5 |

Giới hạn: TOTP không bảo vệ trước mọi hình thức phishing theo thời gian thực. REMOTE_ADDR phía reverse proxy có thể gộp nhiều client vào một IP; giới hạn tài khoản vẫn độc lập với IP, và không tự ý tin X-Forwarded-For. Khi triển khai phải xác nhận proxy đáng tin cậy cùng TV1/TV4. Bộ test stale-object kiểm tra tranh chấp bằng cập nhật có điều kiện; chưa thay thế load test nhiều kết nối MySQL thật.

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
| Quản lý danh mục/sản phẩm/kho | Không | Không | Không | Có* | Không | Có* | Có* |
| Xem đơn/chuyển trạng thái hợp lệ | Không | Chỉ đơn của mình ngoài admin* | Không | Không | Có* | Có* | Có* |
| Xem dòng đơn trong admin | Không | Không | Không | Không | Có* | Có* | Có* |
| Sửa giá/chủ đơn/dòng đơn trong admin | Không | Không | Không | Không | Không | Không | Không |
| Đăng ký TOTP mới | Không | Không | Cờ bật + mật khẩu + mã | Tương tự | Tương tự | Tương tự | Tương tự |
| Thay/thu hồi khóa TOTP qua web | Không | Không | Không | Không | Không | Không | Không |

`*` Phụ thuộc TV3. Quyền khách với giỏ/đơn ngoài admin do TV3 triển khai theo sở hữu, chưa được triển khai trong bản TV2. Không suy ra quyền staff từ việc sở hữu đơn; action admin luôn cần permission theo model và service kiểm tra quy trình.

Người có quyền chạy management command ngoài web có thể cấp vai trò/thu hồi thiết bị. Đây là ranh giới vận hành, không phải role được cấp trong giao diện. Quyền superuser vẫn bị cổng MFA, cấm xóa user và ràng buộc quy trình đơn.

## 4. Ma trận quyền CSDL (DR-07)

| Chủ thể | Quyền | Trạng thái kiểm chứng |
|---|---|---|
| Tài khoản ứng dụng | DML theo bảng; user không DELETE; audit/admin log/order item chỉ SELECT, INSERT; không DDL/GRANT OPTION/CREATE ROUTINE | Chính sách + test TV5 có sẵn; bổ sung test bảng MFA |
| Tài khoản migrate | Chạy migration và cấp lại quyền; không dùng để chạy website | Theo nền tảng TV5 |
| Staff/superuser web | Không được nhận mật khẩu hoặc quyền quản trị MySQL | Không có chức năng quản lý GRANT trong admin |

Ảnh `SHOW GRANTS` bằng tài khoản ứng dụng trên MySQL/Azure phải bổ sung khi nghiệm thu. SQLite không hỗ trợ GRANT nên không phải bằng chứng DR-07 thực tế.
