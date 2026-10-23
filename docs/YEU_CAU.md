# Bộ yêu cầu hệ thống – Secure Fruit Shop

Website bán trái cây an toàn bảo mật cho đồ án *An toàn ứng dụng Web và CSDL*. Tài liệu này mô tả **cần đạt được gì**, không quy định cách viết code. Mỗi yêu cầu có mã (để ghi vào commit, PR, issue) và **tiêu chí nghiệm thu**: phải có test tự động hoặc bằng chứng chứng minh thì mới tính là xong.

Công nghệ bắt buộc: Python 3.13, Django 5.2 LTS, MySQL 8.4 (production), SQLite (dev/test), gunicorn. Giao diện tiếng Việt, render phía server, không dùng framework JS, không CDN.

Yêu cầu tối thiểu của đồ án (slide Chương 0): ≥ 4 biện pháp bảo mật máy chủ/ứng dụng, chống ≥ 4 dạng tấn công web, chống ≥ 5/10 lỗ hổng CSDL. Mục tiêu của nhóm: **đạt toàn bộ yêu cầu dưới đây**.

---

## 1. Yêu cầu chức năng (FR)

| Mã | Yêu cầu | Tiêu chí nghiệm thu |
|---|---|---|
| FR-01 | Danh mục sản phẩm: danh sách, chi tiết, lọc theo danh mục, tìm kiếm theo tên/mô tả | Chỉ hiện sản phẩm đang bán; tìm kiếm tối đa 100 ký tự, tối đa 100 kết quả; slug sai trả 404 |
| FR-02 | Đăng ký chỉ bằng tên đăng nhập + mật khẩu (không thu email, số điện thoại, thẻ) | Đăng ký thành công chuyển về trang đăng nhập; trùng tên (không phân biệt hoa thường) bị từ chối |
| FR-03 | Đăng nhập, đăng xuất, đổi mật khẩu | Đăng xuất chỉ bằng POST; đổi mật khẩu đăng xuất mọi phiên khác |
| FR-04 | Giỏ hàng: thêm, sửa số lượng (1–100), xóa | Mỗi người chỉ thấy và sửa giỏ của mình; không vượt tồn kho |
| FR-05 | Đặt hàng từ giỏ, xem danh sách và chi tiết đơn của mình | Tổng tiền do server tính; đặt xong giỏ trống, tồn kho giảm |
| FR-06 | Khách hủy đơn khi đơn đang chờ xác nhận hoặc đã xác nhận | Hủy hoàn lại tồn kho đúng một lần; hủy lại lần 2 không cộng kho lần nữa |
| FR-07 | Trang quản trị cho nhân viên: quản lý danh mục, sản phẩm, tồn kho, đơn hàng | Chỉ staff vào được; trạng thái đơn chỉ chuyển theo quy trình (mục 4) |
| FR-08 | Dữ liệu mẫu: lệnh tạo ít nhất 6 sản phẩm ở 2 danh mục | Chạy lại lệnh không tạo trùng |
| FR-09 | Giao diện tiếng Việt, giá dạng `65.000 ₫`, dùng được trên điện thoại (rộng 390px) | Ảnh chụp màn hình máy tính và điện thoại trong báo cáo |
| FR-10 | Trang lỗi 400/403/404/500 riêng, không lộ thông tin kỹ thuật | Test: trang 404 không chứa "Traceback", danh sách URL |

## 2. Yêu cầu bảo mật ứng dụng web (SR)

### 2.1. Chống tấn công (Chương 2)
| Mã | Yêu cầu | Tiêu chí nghiệm thu |
|---|---|---|
| SR-01 | **SQL Injection:** mọi truy vấn qua ORM/tham số hóa; cấm `.raw()`, ghép chuỗi vào `cursor.execute` | Script kiểm tra tĩnh báo lỗi nếu xuất hiện mẫu cấm; test tìm kiếm với `' OR '1'='1` trả 200, không lỗi |
| SR-02 | **XSS:** không tắt auto-escape, cấm `|safe`, `mark_safe`; không có script/style inline | Test: payload `<script>` trong ô tìm kiếm hiển thị dạng text; kiểm tra tĩnh cấm `|safe` |
| SR-03 | **CSRF:** mọi thao tác thay đổi dữ liệu chỉ nhận POST có token; không dùng `csrf_exempt` | Test: POST không token trả 403; GET vào URL thay đổi dữ liệu trả 405 |
| SR-04 | **Mật khẩu:** băm Argon2; tối thiểu 12 ký tự, tối đa 128; không trong danh sách phổ biến; không toàn số; thông báo lỗi tiếng Việt | Test từng quy tắc |
| SR-05 | **Chống dò mật khẩu:** giới hạn theo IP (40/15 phút), theo cặp tên+IP (10/15 phút), theo tài khoản mọi IP (30/15 phút), đăng ký 8/giờ/IP | Test vượt ngưỡng bị chặn kể cả khi mật khẩu đúng; không lưu IP/tên dạng rõ (dùng HMAC) |
| SR-06 | **Chống giả mạo IP:** chỉ tin header IP mà nền tảng đảm bảo; với `X-Forwarded-For` chỉ lấy địa chỉ do proxy tin cậy gắn bên phải | Test: đổi `X-Forwarded-For`/`X-AppEngine-User-IP` mỗi lần thử vẫn bị chặn |
| SR-07 | **Thông báo lỗi chung:** sai tên, sai mật khẩu, bị khóa đều cùng một thông báo | Test so sánh nội dung phản hồi |
| SR-08 | **Tên đăng nhập chỉ ASCII** (chặn tên giả mạo `аdmin` dùng chữ Cyrillic) | Test |
| SR-09 | **Logic nghiệp vụ:** giá/tổng client gửi lên bị bỏ qua; số lượng 1–100; khóa hàng khi đặt hàng để không bán quá kho; tối đa 5 đơn chờ/người; tổng đơn không vượt DECIMAL(12,2) | Test cho từng điều kiện |
| SR-10 | **IDOR:** truy cập/sửa/hủy giỏ hoặc đơn của người khác trả **404** (không phải 403) | Test với 2 người dùng |

### 2.2. Biện pháp bảo mật máy chủ, ứng dụng, trình duyệt (Chương 3)
| Mã | Yêu cầu | Tiêu chí nghiệm thu |
|---|---|---|
| SR-11 | **Xác thực 2 bước TOTP (RFC 6238) cho nhân viên**, tương thích Google/Microsoft Authenticator; chống dùng lại mã; giới hạn 5 lần sai/15 phút; khóa TOTP lưu **mã hóa** trong CSDL | Test vector RFC 6238 phụ lục B; test mã đúng/sai/dùng lại/dò mã |
| SR-12 | **Trang quản trị chỉ mở khi đã qua TOTP**; form đăng nhập khách hàng từ chối tài khoản staff; đăng ký thiết bị TOTP chỉ khi quản trị viên bật cờ | Test: staff đăng nhập bằng mật khẩu ở form khách không vào được admin |
| SR-13 | **Chống leo thang đặc quyền trong admin:** staff không tự bật `is_superuser`, không sửa tài khoản staff khác; không xóa tài khoản (chỉ vô hiệu hóa) | Test |
| SR-14 | **Đường dẫn admin bí mật** đọc từ biến môi trường; `/admin/` trả 404 trên production | Test |
| SR-15 | **Phiên:** cookie `__Host-` + Secure + HttpOnly + SameSite=Strict; hết hạn 30 phút; đổi mã phiên khi đăng nhập | Test header `Set-Cookie` |
| SR-16 | **Header bảo mật** trên mọi trang (kể cả file tĩnh): CSP không `unsafe-inline`, HSTS 1 năm, X-Frame-Options DENY, nosniff, Referrer-Policy same-origin, COOP/COEP/CORP, Permissions-Policy, Cache-Control no-store cho trang động, `X-Robots-Tag: noindex` | Test từng header |
| SR-17 | **Cấu hình production fail-closed:** từ chối khởi động nếu SECRET_KEY < 50 ký tự, thiếu khóa mã hóa, ALLOWED_HOSTS rỗng hoặc có `*`, CSRF origin không phải https, user CSDL là root/admin, mật khẩu CSDL < 20 ký tự | Test nạp settings với từng giá trị sai |
| SR-18 | **Giới hạn tài nguyên:** body ≤ 256 KB, ≤ 500 trường form, không nhận upload file; gunicorn giới hạn request line/header, ẩn phiên bản | Test + cấu hình |
| SR-19 | **Ghi nhật ký kiểm toán** (không ghi mật khẩu/token): đăng nhập thành công/thất bại/bị chặn, đăng xuất, đổi mật khẩu, đăng ký, MFA, đặt/hủy/chuyển trạng thái đơn | Test sự kiện được ghi, không chứa tên đăng nhập |
| SR-20 | **Chuỗi cung ứng:** thư viện ghim phiên bản + khóa hash (`--require-hashes`); image gốc ghim digest; container chạy user không root; không có bí mật trong repo | Dockerfile + CI kiểm tra |

## 3. Yêu cầu bảo mật CSDL (DR) – đối chiếu Top 10 lỗ hổng CSDL (bài giảng 5.4.2)

| Mã | Lỗ hổng | Yêu cầu | Tiêu chí nghiệm thu |
|---|---|---|---|
| DR-01 | Mật khẩu yếu/ngầm định | Không dùng root; mật khẩu CSDL sinh ngẫu nhiên ≥ 32 ký tự, lưu trong Key Vault/biến môi trường bí mật | Không có mật khẩu trong repo |
| DR-02 | SQL Injection | Như SR-01, đánh giá ở góc độ CSDL: tài khoản ứng dụng không có quyền DDL nên kể cả bị SQLi cũng không xóa/sửa được cấu trúc | Ảnh + test |
| DR-03 | Đặc quyền quá mức | **Tách 2 tài khoản:** tài khoản migrate (DDL) và tài khoản ứng dụng chỉ DML theo từng bảng; bảng audit, admin log, dòng đơn hàng chỉ `SELECT, INSERT` | Lệnh/script cấp quyền + `SHOW GRANTS` trong báo cáo |
| DR-04 | Tính năng thừa | Tắt `local_infile`; tài khoản ứng dụng không có FILE/PROCESS/SUPER | Ảnh cấu hình |
| DR-05 | Cấu hình lỗi | `require_secure_transport=ON`, TLS 1.2/1.3, sql_mode STRICT | Ảnh cấu hình |
| DR-06 | Tràn bộ đệm | Giới hạn độ dài/kiểu mọi đầu vào trước khi tới CSDL (form, URL, tìm kiếm, ID ≤ BIGINT); dùng bản MySQL và driver được vá | Test giá trị biên: chuỗi quá dài, ID vượt BIGINT, số âm |
| DR-07 | Leo thang đặc quyền | Tài khoản ứng dụng không có GRANT OPTION/CREATE ROUTINE | `SHOW GRANTS` |
| DR-08 | Từ chối dịch vụ | CSDL không có IP public; dọn session/bộ đếm hết hạn hằng ngày | Lệnh dọn dẹp + lịch chạy |
| DR-09 | Không vá | Django bản vá mới nhất của nhánh LTS; pip-audit trong CI không còn lỗ hổng; MySQL bản được Azure vá | CI xanh |
| DR-10 | Không mã hóa | Kết nối TLS có kiểm tra chứng chỉ + hostname (`VERIFY_IDENTITY`); mã hóa cột nhạy cảm (khóa TOTP) bằng Fernet | Test mã hóa/giải mã, giải mã lỗi thì từ chối an toàn |
| DR-11 | Toàn vẹn dữ liệu | Ràng buộc CHECK (giá ≥ 0, số lượng ≥ 1, tổng trong miền), UNIQUE (giỏ+sản phẩm, slug), khóa ngoại PROTECT | Migration chứa constraint |

## 4. Quy trình trạng thái đơn hàng

`pending → confirmed → shipped → completed` (nhân viên), `pending/confirmed → cancelled` (chủ đơn). Không có chức năng gán trạng thái tùy ý; mọi chuyển trạng thái ghi audit; chuyển lại trạng thái hiện tại không lỗi (idempotent).

## 5. Yêu cầu kiểm thử (QA)

| Mã | Yêu cầu | Tiêu chí nghiệm thu |
|---|---|---|
| QA-01 | **Test tự động** cho mọi FR/SR/DR, kiểm tra cả trường hợp được phép và bị từ chối | ≥ 70 test, 100% đạt, chạy trong CI |
| QA-02 | **Kiểm tra tĩnh dự án** (mẫu code cấm, cấu hình bắt buộc, quyền CSDL không có DDL/ALL) | Script chạy trong CI, đạt |
| QA-03 | **SAST:** Semgrep (p/django, p/python, p/secrets) và Bandit | 0 phát hiện Medium/High; phát hiện nhầm có giải thích |
| QA-04 | **SCA:** pip-audit trên file khóa có hash | 0 lỗ hổng đã biết |
| QA-05 | **Kiểm thử trên site staging (DAST)** bằng script tự viết chỉ dùng thư viện chuẩn Python: TLS (từ chối TLS 1.0/1.1), HTTP→HTTPS, đủ header SR-16, cờ cookie, payload XSS/SQLi, path traversal, Host lạ, TRACE, file nhạy cảm (`/.env`, `/.git/config`), CSRF, truy cập ẩn danh, IDOR với 2 tài khoản tạm, giá client, số lượng âm/lớn, vượt giới hạn đăng nhập bằng IP giả, session fixation, đăng xuất | ≥ 60 mục, 100% đạt; tài khoản tạm được vô hiệu hóa sau khi chạy |
| QA-06 | **Kịch bản tấn công có ảnh minh chứng** (chạy trên local): XSS, SQLi, CSRF từ trang độc hại khác origin, IDOR, sai TOTP, staff đăng nhập form khách, đăng ký tên Cyrillic/mật khẩu yếu | ≥ 8 ảnh trong báo cáo |
| QA-07 | **Mô hình mối đe dọa** (tài sản, mối đe dọa, biện pháp, cách kiểm chứng) và **ma trận phân quyền** (vai trò × hành động × sở hữu) | Bảng trong báo cáo, khớp với test |

## 6. Sản phẩm nộp (theo đề cương môn học)

| Mã | Sản phẩm | Yêu cầu |
|---|---|---|
| DL-01 | Báo cáo Word | A4, Times New Roman 13, lề trái 3 cm, phải 2 cm, trên/dưới 2 cm, giãn dòng 1,5; mục lục, danh mục hình/bảng tự động; ≥ 40 hình minh chứng; chương: tổng quan, cơ sở lý thuyết, thiết kế, bảo mật web, bảo mật CSDL (đối chiếu đủ 10/10), triển khai, kiểm thử, kết luận |
| DL-02 | Slide PowerPoint thuyết trình tóm tắt | 15–20 slide, có demo tấn công/phòng thủ |
| DL-03 | Mã nguồn | Repo này, CI xanh, README hướng dẫn chạy |
| DL-04 | Bảng phân công công việc | Ai làm gì, mức độ hoàn thành |
| DL-05 | Website chạy thật | Site staging trên Azure, HTTPS |

## 7. Định nghĩa hoàn thành của cả dự án
- Đủ FR-01 → FR-10, SR-01 → SR-20, **DR-01 → DR-10 (10/10 lỗ hổng CSDL)** và DR-11.
- QA-01 → QA-07 đạt; CI xanh trên `main`; site staging chạy phiên bản cuối.
- DL-01 → DL-05 hoàn thành và được cả nhóm đọc duyệt.
