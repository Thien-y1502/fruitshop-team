# Phân công công việc – 5 thành viên

Mục tiêu: cả nhóm làm ra **sản phẩm hoàn chỉnh**: website chạy thật trên Azure, đủ yêu cầu web + **10/10 lỗ hổng CSDL**, ≥ 70 test, SAST/SCA sạch, kiểm thử trên site thật ≥ 60 mục, báo cáo Word + slide. Mã yêu cầu xem [YEU_CAU.md](YEU_CAU.md).

Mỗi người làm **trọn một vòng** cho phần của mình: code → test → minh chứng (ảnh) → viết phần báo cáo, cộng thêm **một sản phẩm chung** của nhóm. Mỗi người sở hữu một vùng code riêng để hạn chế xung đột.

## 1. Tổng quan

| | Vai trò | Người làm | Vùng code | Sản phẩm chung |
|---|---|---|---|---|
| TV1 | Tài khoản, chống dò mật khẩu, nhật ký kiểm toán | | `accounts/`, `audit/` | Ảnh kịch bản tấn công (QA-06), bảng phân công (DL-04) |
| TV2 | Quản trị, xác thực 2 bước, phân quyền | | `mfa/`, `config/admin_site.py`, `*/admin.py` | Mô hình mối đe dọa + ma trận phân quyền (QA-07), slide (DL-02) |
| TV3 | Sản phẩm, giỏ hàng, đặt hàng, logic nghiệp vụ | | `catalog/models.py`, `cart/`, `orders/` | Script kiểm thử site thật DAST (QA-05) |
| TV4 | Giao diện, XSS/CSRF, header, cấu hình máy chủ | | `templates/`, `static/`, `catalog/views.py`, `config/settings/`, `core/`, `scripts/` | Ghép và định dạng báo cáo Word (DL-01) |
| TV5 | CSDL, mã hóa, triển khai, chuỗi cung ứng – **nền tảng** | Bùi Phi Hùng (@Thien-y1502) | `dbsec/`, `config/settings/database.py`, `deploy/`, `Dockerfile`, `requirements*`, `.github/workflows/` | SAST/SCA trong CI (QA-03, QA-04), README + site (DL-03, DL-05) |

## 2. Ma trận yêu cầu → người phụ trách
Mỗi mã có **đúng một** người chịu trách nhiệm (làm, test, minh chứng, viết báo cáo). Người khác có thể hỗ trợ.

| Nhóm | TV1 | TV2 | TV3 | TV4 | TV5 |
|---|---|---|---|---|---|
| Chức năng (FR) | FR-02, FR-03 | FR-07 | FR-04, FR-05, FR-06, FR-08 | FR-01, FR-09, FR-10 | – |
| Bảo mật web (SR) | SR-04, SR-05, SR-06, SR-07, SR-08, SR-15, SR-19 | SR-11, SR-12, SR-13, SR-14 | SR-09, SR-10 | SR-01, SR-02, SR-03, SR-16, SR-17, SR-18 | SR-20 |
| **Lỗ hổng CSDL (DR)** | DR-08 | DR-07 | DR-06, DR-11 | DR-02 | DR-01, DR-03, DR-04, DR-05, DR-09, DR-10 |
| Kiểm thử (QA) | QA-06 | QA-07 | QA-05 | QA-02 | QA-03, QA-04 |
| Sản phẩm nộp (DL) | DL-04 | DL-02 | – | DL-01 | DL-03, DL-05 |
| QA-01 (test tự động) | ≥ 15 test | ≥ 14 test | ≥ 16 test | ≥ 14 test | ≥ 11 test |

Đủ 10/10 lỗ hổng CSDL: DR-01 → DR-10 đều có người phụ trách; DR-11 (toàn vẹn dữ liệu) là phần bổ sung.

---

## 3. Chi tiết từng người

### TV1 – Tài khoản, chống dò mật khẩu, nhật ký kiểm toán (`accounts/`, `audit/`)
**Code**
1. App `audit`: model sự kiện + hàm `record_event(actor, event_type, object_type, object_id)`, không ghi mật khẩu/token/tên đăng nhập; đồng thời ghi ra log (SR-19). **Làm tuần 1, TV2/TV3 gọi hàm này.**
2. Đăng ký chỉ tên + mật khẩu; tên ASCII, ≥ 3 ký tự, trùng không phân biệt hoa thường (FR-02, SR-08).
3. Đăng nhập, đăng xuất bằng POST, đổi mật khẩu đăng xuất phiên khác (FR-03).
4. Argon2, mật khẩu 12–128 ký tự, không phổ biến, không toàn số, thông báo tiếng Việt (SR-04).
5. Bảng đếm + giới hạn theo IP / cặp tên+IP / tài khoản / đăng ký, khóa đếm HMAC, khóa hàng khi cập nhật (SR-05).
6. Hàm lấy IP client chống giả mạo header (SR-06); thông báo lỗi chung (SR-07).
7. Form đăng nhập khách hàng từ chối tài khoản staff (phối hợp TV2).
8. Cấu hình phiên `__Host-`, Secure, HttpOnly, SameSite=Strict, 30 phút (SR-15, sửa trong settings của TV4).
9. Lệnh dọn session hết hạn và bộ đếm cũ, chạy hằng ngày; ghi lại các giới hạn chống DoS ở tầng ứng dụng (DR-08).

**Test (≥ 15):** từng quy tắc mật khẩu, vượt ngưỡng từng bộ đếm, IP giả qua `X-Forwarded-For`, không lưu IP dạng rõ, audit không chứa tên đăng nhập, đổi mật khẩu hủy phiên khác, lệnh dọn dẹp.

**Minh chứng + báo cáo:** ảnh đăng ký bị từ chối (tên Cyrillic, mật khẩu yếu), ảnh log kiểm toán; viết mục "Xác thực an toàn và chống dò mật khẩu", "Bảo mật phiên", "Ghi nhật ký kiểm toán", dòng DR-08 trong bảng 10 lỗ hổng.

**Sản phẩm chung:** chụp đủ ảnh **kịch bản tấn công** QA-06 trên local (phối hợp người phụ trách từng phần); hoàn thiện **bảng phân công** DL-04.

### TV2 – Quản trị, xác thực 2 bước, phân quyền (`mfa/`, `config/admin_site.py`, `*/admin.py`)
**Code**
1. Thuật toán TOTP RFC 6238 bằng thư viện chuẩn (`hmac`, `hashlib`, `struct`, `base64`), lệch ±1 bước, so sánh thời gian hằng (SR-11).
2. Model thiết bị TOTP: khóa mã hóa bằng hàm của TV5, lưu bước đã dùng để chống phát lại (SR-11).
3. Đăng nhập quản trị: mật khẩu + mã 6 số, giới hạn 5 lần sai/15 phút, đăng nhập xong vào thẳng trang quản trị (SR-11).
4. Đăng ký thiết bị TOTP chỉ khi biến môi trường cho phép, hết hạn 10 phút (SR-12).
5. Admin site chỉ mở khi phiên đã qua TOTP (SR-12); đường dẫn admin bí mật, `/admin/` trả 404 (SR-14).
6. Quản trị người dùng chống leo thang đặc quyền, không cho xóa tài khoản (SR-13).
7. Admin sản phẩm, đơn hàng; hành động chuyển trạng thái đơn gọi hàm của TV3; Việt hóa tên model/app (FR-07).
8. Chứng minh chống leo thang đặc quyền cả hai tầng: ứng dụng (SR-13) và CSDL (tài khoản ứng dụng không có GRANT OPTION, CREATE ROUTINE, lấy `SHOW GRANTS` từ TV5) (DR-07).

**Test (≥ 14):** vector RFC 6238, mã đúng/sai/dùng lại/dò mã, phiên chưa TOTP không vào admin, staff đăng nhập form khách bị từ chối, chống leo thang, `/admin/` 404.

**Minh chứng + báo cáo:** ảnh đăng nhập quản trị, sai TOTP, trang quản trị; viết mục "Xác thực hai bước", "Phân quyền và chống leo thang đặc quyền", dòng DR-07.

**Sản phẩm chung:** **mô hình mối đe dọa + ma trận phân quyền** (QA-07); **slide PowerPoint** 15–20 slide (DL-02).

### TV3 – Sản phẩm, giỏ hàng, đặt hàng, logic nghiệp vụ (`catalog/models.py`, `cart/`, `orders/`)
**Code**
1. Model Category, Product, Cart, CartItem, Order, OrderItem với CHECK/UNIQUE/PROTECT (DR-11). **Làm đầu tuần 1, cả nhóm cần model này.**
2. Lệnh dữ liệu mẫu ≥ 6 sản phẩm, chạy lại không trùng (FR-08).
3. Giỏ hàng theo chủ sở hữu, số lượng 1–100, không vượt kho, giá luôn từ CSDL (FR-04, SR-09).
4. Đặt hàng nguyên tử: khóa user rồi khóa sản phẩm theo id, kiểm tra kho, trừ kho, ảnh chụp giá; tối đa 5 đơn chờ; tổng trong DECIMAL(12,2) (FR-05, SR-09).
5. Hủy đơn hoàn kho đúng một lần; hàm chuyển trạng thái cho nhân viên theo quy trình (FR-06, mục 4).
6. Đối tượng của người khác trả 404 (SR-10).
7. Giới hạn kiểu/độ dài mọi đầu vào của phần mình (ID ≤ BIGINT, số lượng, chuỗi) (DR-06).

**Test (≥ 16):** giá client bị bỏ qua, vượt kho, 5 đơn chờ, tổng vượt miền, IDOR giỏ/đơn, hủy 2 lần, ID vượt BIGINT, ẩn danh bị chuyển đăng nhập.

**Minh chứng + báo cáo:** ảnh giỏ hàng, đơn hàng, IDOR 404; viết mục "Phòng chống tấn công logic nghiệp vụ", "Chống IDOR", "Toàn vẹn dữ liệu và giao dịch", dòng DR-06.

**Sản phẩm chung:** **script kiểm thử site thật** QA-05 (≥ 60 mục, chỉ dùng thư viện chuẩn Python, chế độ chủ động tạo 2 tài khoản tạm rồi vô hiệu hóa), chạy trên site staging, xuất kết quả JSON + ảnh cho báo cáo.

### TV4 – Giao diện, XSS/CSRF, header, cấu hình máy chủ (`templates/`, `static/`, `catalog/views.py`, `config/settings/`, `core/`, `scripts/`)
**Code**
1. Trang danh mục, chi tiết, tìm kiếm, lọc; giao diện tiếng Việt, giá `65.000 ₫`, dùng tốt trên điện thoại (FR-01, FR-09).
2. Trang lỗi 400/403/404/500/CSRF riêng (FR-10).
3. CSS tự viết, không style/script inline (SR-02).
4. CSRF cho mọi form, chỉ POST thay đổi dữ liệu, không `csrf_exempt` (SR-03).
5. Middleware header bảo mật SR-16, áp cho cả file tĩnh; `robots.txt`.
6. Settings `dev` / `production`; production fail-closed (SR-17); giới hạn request, cấm upload, cấu hình gunicorn (SR-18).
7. Script kiểm tra tĩnh: cấm `.raw(`, ghép chuỗi `cursor.execute`, `|safe`, `mark_safe`, `csrf_exempt`, `eval` (SR-01, QA-02); phân tích SQLi ở góc độ CSDL (DR-02).

**Test (≥ 14):** payload XSS, payload SQLi trong tìm kiếm, POST không token → 403, GET thay đổi dữ liệu → 405, từng header, 404 không lộ thông tin, nạp settings production với từng giá trị sai.

**Minh chứng + báo cáo:** ảnh giao diện máy tính + điện thoại, XSS, SQLi, CSRF bị chặn, header thực tế; viết mục "Chống SQL Injection", "Chống XSS", "Chống CSRF", "Bảo mật trình duyệt", "Cấu hình máy chủ", "Giao diện", dòng DR-02.

**Sản phẩm chung:** **ghép báo cáo Word** DL-01 đúng định dạng, mục lục và danh mục hình/bảng tự động, thống nhất văn phong và đánh số hình/bảng.

### TV5 – CSDL, mã hóa, triển khai, chuỗi cung ứng (`dbsec/`, `config/settings/database.py`, `deploy/`, `Dockerfile`, `requirements*`, `.github/workflows/`)
Phần nền tảng, làm trước để 4 người còn lại dựa vào: xem [NEN_TANG.md](NEN_TANG.md).

**Code**
1. Hàm mã hóa/giải mã cột bằng Fernet, giải mã lỗi thì báo lỗi rõ để nơi gọi từ chối an toàn (DR-10). **Làm tuần 1, TV2 cần.**
2. Kết nối MySQL TLS `VERIFY_IDENTITY` trong settings production (DR-10, sửa cùng TV4).
3. Tách tài khoản migrate và tài khoản ứng dụng; lệnh cấp quyền DML theo từng bảng, bảng audit/admin log/dòng đơn chỉ `SELECT, INSERT`; migrate chạy ở bước riêng thay vì lúc khởi động container (DR-03).
4. Mật khẩu CSDL ngẫu nhiên ≥ 32 ký tự, không trong repo; không dùng root (DR-01).
5. Cấu hình MySQL: tắt `local_infile`, `require_secure_transport=ON`, TLS 1.2/1.3, sql_mode STRICT, sao lưu; chụp ảnh cấu hình (DR-04, DR-05).
6. Django bản vá mới nhất, khóa thư viện bằng hash (`pip-compile --generate-hashes`), Dockerfile nhiều tầng, user không root, image gốc ghim digest (DR-09, SR-20).
7. Thêm Semgrep, Bandit, pip-audit, kiểm tra tĩnh của TV4 vào CI (QA-03, QA-04).

**Test (≥ 11):** mã hóa/giải mã, giải mã lỗi, danh sách quyền không có DDL/ALL/GRANT OPTION, bảng chỉ ghi thêm, settings từ chối user root/mật khẩu ngắn.

**Minh chứng + báo cáo:** ảnh `SHOW GRANTS`, cấu hình MySQL, kết quả Semgrep/Bandit/pip-audit, workflow CI/CD; viết chương "Bảo mật CSDL" (bảng đối chiếu **đủ 10/10 lỗ hổng**, tổng hợp phần DR của mọi người) và chương "Triển khai lên đám mây".

**Sản phẩm chung:** README hướng dẫn chạy (DL-03); đảm bảo site staging chạy phiên bản cuối (DL-05).

---

## 4. Lịch làm việc (3 tuần)
| Tuần | Mục tiêu | Việc cụ thể |
|---|---|---|
| 1 | Nền móng | TV3 model; TV1 `audit.record_event`; TV5 hàm mã hóa + CI có test; TV4 settings + base template + middleware; TV2 thuật toán TOTP + test RFC |
| 2 | Đủ chức năng và biện pháp | Mọi FR/SR/DR của từng người; tích hợp TOTP vào admin; đặt hàng nguyên tử; tách tài khoản CSDL |
| 3 | Kiểm thử và báo cáo | Đủ số test; TV3 chạy DAST trên staging; TV5 SAST/SCA; TV1 ảnh tấn công; TV2 mô hình mối đe dọa + slide; TV4 ghép báo cáo; cả nhóm đọc duyệt |

## 5. Kiểm tra cuối cùng (trước khi nộp)
- [ ] CI xanh trên `main`, ≥ 70 test đạt
- [ ] Semgrep/Bandit 0 Medium/High, pip-audit 0 lỗ hổng
- [ ] DAST trên staging ≥ 60 mục đạt, tài khoản tạm đã vô hiệu hóa
- [ ] Bảng 10/10 lỗ hổng CSDL có minh chứng cho từng dòng
- [ ] Báo cáo Word đúng định dạng, ≥ 40 hình; slide 15–20 trang
- [ ] Site staging chạy phiên bản cuối; không có bí mật trong repo

## 6. Quy trình GitHub
Xem [CONTRIBUTING.md](../CONTRIBUTING.md): nhánh `tvN/ten-viec` → Pull Request → CI xanh + 1 người review → merge → site staging tự cập nhật sau khoảng 5 phút.
