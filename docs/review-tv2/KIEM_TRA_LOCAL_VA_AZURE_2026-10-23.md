# TV2: kết quả kiểm tra lại và cách chạy local/Azure

> **Cập nhật sau sửa lỗi:** 5 lỗi code nêu trong tài liệu này đã được sửa; 120 test thường và 6 probe hiện đều đạt. Xem [bản bàn giao mới nhất](BAN_GIAO_SAU_SUA_LOI.md). Các kết quả HTTP Azure bên dưới là quan sát trước khi push/deploy TV2, không phải kết quả của bản triển khai mới. Giữ tài liệu này để lưu dấu lần kiểm tra và các bước thao tác.

Ngày kiểm tra: 23/10/2026, múi giờ Asia/Saigon. Đây là báo cáo kiểm tra thực tế; chưa sửa các lỗi ứng dụng bên dưới.

## 1. TV2 đã xong chưa?

**Chưa đủ điều kiện nghiệm thu toàn bộ.** Phần MFA và phân quyền người dùng đã có code và đạt các bài test local hiện có. Còn 5 lỗi đã tái hiện, các phần tích hợp TV1/TV3 và bằng chứng quyền CSDL chưa hoàn tất. Azure đang phục vụ bản nền cũ, chưa phải bản TV2 local.

| Kiểm tra vừa chạy lại | Kết quả |
|---|---|
| `manage.py test --settings=config.settings.dev -v 1` | 107/107 đạt; trong đó có 90 test TV2 |
| `manage.py check --settings=config.settings.dev` | Không có lỗi system check |
| `makemigrations --check --dry-run --settings=config.settings.dev` | Không thiếu migration |
| `tv2_integration_report --strict --settings=config.settings.dev` | Exit 1: thiếu `accounts`, `audit`, `catalog`, `orders` |
| `python docs/review-tv2/probe_checks.py` | 6 kiểm tra bổ sung: 1 đạt, 5 FAIL, không ERROR |
| Local `/healthz` | HTTP 200 |
| Local `/quan-tri-noi-bo/login/` | HTTP 200 |
| Local `/admin/` | HTTP 404 |
| Đối chiếu SHA-256 với bản chụp trước rà soát | 42/42 file nguyên vẹn, gồm code, tài liệu, ảnh/slide và `db.sqlite3` |

Các test dùng SQLite kiểm thử riêng; không cần kết nối database Azure. Máy đang dùng Python 3.12.9; đề bài và CI dùng 3.13 nên vẫn cần kết quả CI trước khi nghiệm thu.

### Lỗi còn tồn tại

| Mã | Hiện tượng đã tái hiện | Phần cần phối hợp |
|---|---|---|
| R1 | Sự kiện `security.mfa` ghi mức INFO bị cấu hình log mặc định bỏ qua; chưa có app audit để lưu CSDL | TV2 + TV1 |
| R2 | Tự đổi mật khẩu qua admin chưa phát sự kiện audit TV2 | TV2 + TV1 |
| R3 | Admin nhận mật khẩu 129 ký tự nhưng form MFA giới hạn 128; sau đăng xuất không đăng nhập được bằng mật khẩu vừa đặt | TV2 + chính sách mật khẩu TV1 |
| R4 | Role `orders`/`manager` thiếu `orders.view_orderitem`, khiến Django ẩn phần dòng đơn chỉ đọc | TV2 + tích hợp TV3 |
| R5 | Settings production vẫn nhận SECRET_KEY dưới 50 ký tự; đây là lỗi nền đã có ở commit gốc | TV4, SR-17 |

R4 được xác minh bằng kiểm tra permission của adapter với metadata mô phỏng; chưa kiểm tra UI đơn hàng thật vì chưa có model TV3. R5 được xác minh bằng biến môi trường giả lập, không phải bằng việc đọc khóa bí mật của Azure.

Chi tiết vị trí code và cách tái hiện: [BAO_CAO.md](BAO_CAO.md). Không coi 107 test xanh là bằng chứng 5 lỗi trên đã được sửa.

### Đối chiếu yêu cầu TV2

- SR-11: thuật toán TOTP, mã hóa khóa, chống dùng lại và giới hạn thử sai đạt các test local hiện có.
- SR-12: cổng MFA, cờ thiết lập thiết bị và thời hạn 10 phút đạt local; endpoint khách thực tế còn chờ TV1.
- SR-13: chặn leo quyền và xóa user đạt test local.
- SR-14: đường dẫn admin từ môi trường và `/admin/` trả 404 đạt local; bản Azure hiện tại chưa đạt.
- FR-07: đã có adapter admin danh mục/sản phẩm/đơn, nhưng chưa có model và service TV3; còn lỗi R4.
- DR-07: chưa có bằng chứng `SHOW GRANTS` bằng tài khoản runtime thật từ TV5.
- QA-07/DL-02: đã có tài liệu mô hình mối đe dọa, ma trận quyền và PowerPoint 18 slide; cần cập nhật minh chứng sau khi sửa lỗi/tích hợp.

## 2. Link Azure hiện đang chạy gì?

Website: <https://fruitshop-team.lemondesert-da265692.malaysiawest.azurecontainerapps.io/>.

Đã gửi GET chỉ đọc tới bốn đường dẫn, không đăng nhập hoặc sửa dữ liệu trên site:

| Đường dẫn | Kết quả quan sát |
|---|---|
| `/` | HTTP 200, “Website đang được nhóm xây dựng”, “Phiên bản: 8dd827f” |
| `/healthz` | HTTP 200, `{"status": "ok"}` |
| `/admin/` | Chuyển tới `/admin/login/?next=/admin/`; trang cuối HTTP 200, chỉ có username/password, không có trường TOTP |
| `/quan-tri-noi-bo/login/` | HTTP 404 |

`8dd827f` trùng commit nền local. Code TV2 hiện nằm ở các file sửa/mới chưa commit của nhánh `tv2/quan-tri-mfa`. Các dấu hiệu này cho thấy site chưa phục vụ bản TV2 local. Đường dẫn admin production có thể khác ví dụ local; riêng 404 ở đường dẫn local không đủ chứng minh triển khai sai. Ở đây còn có phiên bản nền và `/admin/` vẫn mở form cũ.

Trên bốn phản hồi vừa kiểm tra, chưa có `Strict-Transport-Security` và `Content-Security-Policy`; đã có `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`. Hai header thiếu thuộc phần TV4/SR-16. Chưa kiểm tra mọi header, cookie sau đăng nhập, TLS phiên bản cũ hoặc toàn bộ QA-05.

`/healthz` hiện chỉ trả JSON cố định trong `core/views.py`, không truy vấn CSDL. HTTP 200 ở đây chứng minh ứng dụng trả lời được, chưa chứng minh database hay MFA hoạt động.

## 3. Chạy trên máy của bạn

Mở PowerShell tại thư mục dự án. `.venv` đã được cài để chạy local:

```powershell
cd D:\fruitshop-team-main\fruitshop-team-main
.\.venv\Scripts\python.exe manage.py check --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py test --settings=config.settings.dev
.\.venv\Scripts\python.exe docs/review-tv2/probe_checks.py
```

Hiện tại hai lệnh đầu đạt; lệnh cuối báo 5 FAIL là các lỗi đã nêu. Test chạy ở máy bạn, không tự chạy trên website Azure.

### Nếu đã có tài khoản và thiết bị TOTP

```powershell
$env:DJANGO_ADMIN_URL = "quan-tri-noi-bo/"
$env:TOTP_ENROLLMENT_ENABLED = "0"
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --settings=config.settings.dev
```

Mở <http://127.0.0.1:8000/quan-tri-noi-bo/login/>. Khi kiểm tra, server local ở cổng 8000 đang hoạt động. Nếu báo cổng đã được sử dụng, mở trang đang chạy; muốn đổi cờ môi trường thì dừng server cũ bằng Ctrl+C ở terminal đã chạy nó trước khi khởi động lại.

### Nếu thiết lập lần đầu

```powershell
$env:DJANGO_ADMIN_URL = "quan-tri-noi-bo/"
$env:TOTP_ENROLLMENT_ENABLED = "1"
.\.venv\Scripts\python.exe manage.py migrate --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py createsuperuser --settings=config.settings.dev
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --settings=config.settings.dev
```

Chỉ chạy `createsuperuser` nếu chưa có tài khoản quản trị local. Dùng username ASCII không dấu; mật khẩu riêng 12–128 ký tự. Không có tài khoản/mật khẩu mặc định.

1. Mở trang đăng nhập local, chọn **Thiết lập thiết bị TOTP lần đầu**.
2. Nhập username và mật khẩu quản trị.
3. Thêm khóa thiết lập thủ công vào Google/Microsoft Authenticator, chọn loại theo thời gian; SHA1, 6 số, 30 giây. Bật đồng bộ giờ trên điện thoại.
4. Nhập mã hiện tại để xác nhận. Thành công sẽ vào trang quản trị.
5. Dừng server bằng Ctrl+C, đặt `$env:TOTP_ENROLLMENT_ENABLED = "0"`, rồi chạy lại lệnh `runserver`.
6. Đăng xuất, chờ mã mới rồi đăng nhập lại. Mã vừa xác nhận thiết bị đã được sử dụng nên không dùng lại để đăng nhập.

Hướng dẫn tạo staff hỗ trợ và thu hồi thiết bị: [TV2_KIEM_TRA.md](../TV2_KIEM_TRA.md), mục 5–6. Các nhận định về log trong hướng dẫn cũ cần đọc cùng lỗi R1/R2 của báo cáo này.

## 4. Test trên link nhóm trưởng gửi như thế nào?

Bạn mở link bằng trình duyệt; không cần chạy `runserver` hoặc kết nối MySQL trên máy mình để kiểm tra giao diện Azure. Dữ liệu/tài khoản/TOTP local và Azure là hai môi trường riêng.

### Chuẩn bị bản test với nhóm trưởng

Gửi nội dung sau cho nhóm trưởng, không cần gửi mật khẩu hay khóa TOTP vào chat:

> Link Azure hiện hiển thị bản 8dd827f, `/admin/` còn form đăng nhập Django cũ chưa có TOTP. Phần TV2 của em đang ở local nhánh tv2/quan-tri-mfa, cần sửa các lỗi review rồi ghép TV1/TV3 và deploy bản có TV2. Anh/chị cho em đường dẫn admin production, tài khoản staff thử nghiệm riêng và bật thiết lập TOTP trong thời gian đăng ký. Nhờ xác nhận commit đã deploy và cung cấp bằng chứng SHOW GRANTS của tài khoản ứng dụng từ TV5.

Theo `.github/workflows/deploy.yml`, push vào `main` kích hoạt CI rồi deploy, ngoài ra có chạy thủ công. Push nhánh TV2 thông thường chỉ chạy CI, không tự cập nhật site staging. Nhóm cần commit/push phần TV2, review/merge đúng phiên bản và chờ job migration + deploy thành công. Trong lần kiểm tra này chưa commit, push hoặc triển khai.

Người vận hành cần cấu hình `DJANGO_ADMIN_URL` trên Azure, giữ khóa mã hóa ổn định, áp dụng migration MFA và tạo/cấp role tài khoản test ở chính môi trường Azure. Bật `TOTP_ENROLLMENT_ENABLED=1` để đăng ký thiết bị rồi tắt về `0` và áp dụng lại cấu hình. Đặt biến môi trường trên PowerShell local không thay cấu hình Azure.

### Bảng kiểm tra sau khi đã deploy TV2

Dùng đường dẫn admin thật nhóm trưởng cung cấp; không giả định production cũng dùng `quan-tri-noi-bo/`.

| Bước | Thao tác trên tài khoản/dữ liệu thử nghiệm | Kết quả mong đợi |
|---|---|---|
| 1 | Xem phiên bản ở trang chủ và đối chiếu với commit triển khai | Đúng bản chứa TV2; health trả `ok` |
| 2 | Mở `/admin/` | HTTP 404 |
| 3 | Mở đường dẫn admin thật trong cửa sổ riêng tư | Form có tên đăng nhập, mật khẩu, mã TOTP |
| 4 | Nếu chưa có thiết bị: thiết lập khi cờ được bật, nhập khóa vào Authenticator và xác nhận | Đăng ký thành công; sau khi cờ tắt, URL thiết lập trả 404 |
| 5 | Đăng nhập với mật khẩu + mã mới hợp lệ | Vào trang quản trị |
| 6 | Đăng xuất; nhập một mã TOTP sai | Thông báo lỗi chung, không vào admin |
| 7 | Đăng nhập thành công; đăng xuất; gửi lại đúng mã đó trước khi nó đổi | Bị từ chối do phát lại |
| 8 | Ở cuối buổi thử, dùng tài khoản test riêng nhập sai 5 lần rồi nhập đúng | Bị chặn; sau thời gian khóa 15 phút được thử lại với mã mới |
| 9 | Đăng nhập role support | Chỉ thấy khách; chỉ bật/tắt trạng thái khách; không sửa staff/quyền, không tạo/xóa user |
| 10 | Dùng staff ở form khách của TV1 | Không được xác thực bằng form khách để vào admin |
| 11 | Với TV3 đã tích hợp: kiểm tra danh mục/sản phẩm/tồn kho/chi tiết đơn bằng role được cấp | Hiển thị đúng dữ liệu và dòng đơn; chuyển `pending → confirmed → shipped → completed`, không nhảy trạng thái sai |
| 12 | Nhờ người vận hành đối chiếu audit cho các thao tác vừa làm | Có sự kiện thành công/thất bại/bị chặn/đăng xuất/đổi mật khẩu; không chứa tên đăng nhập hoặc bí mật |

Thử khóa bằng tài khoản test riêng vì chính bài test sẽ khóa tài khoản khoảng 15 phút. Với mỗi bước, ghi thời gian, phiên bản, role, thao tác, kết quả mong đợi/thực tế và ảnh. Không chụp khóa thiết lập TOTP, mật khẩu hoặc cookie phiên. Ảnh lỗi chung cần kèm mô tả bước để phân biệt mã sai, mã dùng lại và đang bị khóa.

## 5. Những phần còn cần bằng chứng

- Tích hợp thật của `accounts`, `audit`, `catalog`, `orders`, đặc biệt quyền dòng đơn, dịch vụ chuyển trạng thái, tồn kho và audit CSDL.
- Staff thật trên Azure: đăng ký/đăng nhập MFA, session/cookie HTTPS, hết hạn và thu hồi thiết bị. Lần này chỉ đọc các trang công khai.
- DR-07: TV5 chạy `db_security_report` bằng tài khoản runtime thật và lưu `SHOW GRANTS`; không có `GRANT OPTION` hoặc `CREATE ROUTINE`. Link website không thay thế quyền truy cập này.
- MySQL: TLS, quyền runtime/migration và các tình huống đồng thời; Python 3.13/CI; Semgrep/pip-audit chưa được chạy lại ở lần kiểm tra này.

Điều kiện chốt TV2: sửa các lỗi thuộc TV2, thống nhất các phần TV1/TV3/TV4/TV5 còn thiếu, chạy lại test, rồi hoàn thành bảng kiểm Azure trên đúng commit triển khai và lưu minh chứng.
