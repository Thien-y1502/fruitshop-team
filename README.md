# Vườn Quả Việt – Secure Fruit Shop

Website bán trái cây được xây dựng theo hướng **an toàn từ thiết kế** (Django 5.2 LTS), là đồ án môn *An toàn ứng dụng Web và Cơ sở dữ liệu*. Repo để học: clone về là chạy được ngay trên máy bằng SQLite, không cần tài khoản cloud.

> **Hiện trạng (12/2026):** bản demo trên Azure và Vercel đã tắt. Mọi hướng dẫn dưới đây chạy hoàn toàn trên máy cá nhân. Repo không chứa mật khẩu, khóa hay token thật nào; các giá trị trong `config/settings/dev.py` và `deploy/*.env.example` là giá trị giả, chỉ dùng để chạy local.

| Trang chủ | Danh sách sản phẩm |
|---|---|
| ![Trang chủ](docs/images/readme/01_trang_chu.png) | ![Danh sách sản phẩm](docs/images/readme/02_danh_sach_san_pham.png) |
| **Chi tiết sản phẩm** | **Đăng ký tài khoản** |
| ![Chi tiết sản phẩm](docs/images/readme/03_chi_tiet_san_pham.png) | ![Đăng ký](docs/images/readme/04_dang_ky.png) |
| **Đăng nhập khách hàng** | **Đăng nhập quản trị (mật khẩu + TOTP)** |
| ![Đăng nhập](docs/images/readme/05_dang_nhap.png) | ![Quản trị TOTP](docs/images/readme/06_quan_tri_totp.png) |

---

## 1. Có gì trong dự án

**Chức năng:** danh mục 4 nhóm × 18 sản phẩm có ảnh, tìm kiếm, đăng ký/đăng nhập, giỏ hàng, đặt hàng, hủy đơn hoàn kho, trang quản trị cho nhân viên với vai trò riêng.

**Bảo mật chính (mỗi mục đều có test tự động):**

| Nhóm | Biện pháp |
|---|---|
| Tấn công web | Chống SQL Injection (chỉ ORM), XSS (auto-escape + CSP không `unsafe-inline`), CSRF, IDOR (trả 404), sửa giá phía client |
| Tài khoản | Mật khẩu băm Argon2id, chặn dò mật khẩu theo IP / tài khoản, thông báo lỗi chung, tên đăng nhập chỉ ASCII |
| Quản trị | Đường dẫn admin bí mật (`/admin/` trả 404), **xác thực 2 bước TOTP (RFC 6238)**, chống dùng lại mã, phân quyền chống leo thang |
| Phiên & trình duyệt | Cookie `__Host-` + Secure + HttpOnly + SameSite=Strict, HSTS, X-Frame-Options, COOP/COEP/CORP… |
| Cơ sở dữ liệu | Đối chiếu đủ **10/10 lỗ hổng CSDL**: tách tài khoản migrate/runtime, quyền DML tối thiểu theo từng bảng, khóa TOTP mã hóa cột bằng Fernet, TLS `VERIFY_IDENTITY` khi chạy MySQL |
| Chuỗi cung ứng | Thư viện ghim hash (`--require-hashes`), image Docker ghim digest, container chạy user không phải root, GitHub Actions ghim SHA |

Chi tiết từng yêu cầu và tiêu chí nghiệm thu: [docs/YEU_CAU.md](docs/YEU_CAU.md).

**Công nghệ:** Python, Django 5.2 LTS, SQLite (chạy local/test), MySQL 8.4 (production), gunicorn, giao diện render phía server (không framework JS, không CDN).

---

## 2. Chạy trên máy (khoảng 5 phút)

### Cần chuẩn bị
- **Python 3.12 hoặc 3.13** (CI dùng 3.13; đã thử chạy local với 3.12). Kiểm tra: `python --version`.
- **Git**.
- Trên Windows, `mysqlclient` có sẵn wheel; nếu cài báo lỗi build, cài thêm *Microsoft C++ Build Tools*. Trên Ubuntu cần `sudo apt-get install libmysqlclient-dev pkg-config`.

### Windows (PowerShell)
```powershell
git clone https://github.com/Thien-y1502/fruitshop-team.git
cd fruitshop-team
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_catalog      # tạo 4 danh mục, 18 sản phẩm mẫu
.\.venv\Scripts\python.exe manage.py runserver
```

### macOS / Linux
```bash
git clone https://github.com/Thien-y1502/fruitshop-team.git
cd fruitshop-team
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.lock
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_catalog
.venv/bin/python manage.py runserver
```

Mở trình duyệt:

| Trang | Địa chỉ |
|---|---|
| Cửa hàng | http://127.0.0.1:8000/ |
| Sản phẩm | http://127.0.0.1:8000/san-pham/ |
| Đăng ký / đăng nhập khách | http://127.0.0.1:8000/accounts/register/ · http://127.0.0.1:8000/accounts/login/ |
| Quản trị (cần TOTP, xem mục 3) | http://127.0.0.1:8000/quan-tri-noi-bo/login/ |

Tài khoản khách: tự đăng ký ngay trên web (tên đăng nhập không dấu, mật khẩu 12–128 ký tự, không quá phổ biến).

---

## 3. Vào trang quản trị (mật khẩu + mã 6 số)

Trang quản trị luôn yêu cầu xác thực 2 bước, kể cả khi chạy local. Cách nhanh nhất để tạo một quản trị viên kèm thiết bị TOTP:

```powershell
.\.venv\Scripts\python.exe manage.py provision_admin --username quantri --email quantri@example.com --superuser --generate-password --provision-totp
```

Lệnh in ra một dòng JSON gồm `password`, `totp_secret` và `provisioning_uri`. Mật khẩu và khóa này chỉ hiện **một lần**, hãy lưu lại.

1. Mở **Google Authenticator** hoặc **Microsoft Authenticator** → *Thêm tài khoản* → *Nhập khóa thiết lập* → dán `totp_secret` (loại *dựa trên thời gian*).
2. Mở http://127.0.0.1:8000/quan-tri-noi-bo/login/, nhập `quantri`, mật khẩu vừa in ra và mã 6 số đang hiện trong app.
3. Nhập sai mã sẽ bị từ chối; mỗi mã chỉ dùng được một lần; sai 5 lần sẽ bị khóa 15 phút.

Muốn thử quy trình đăng ký thiết bị qua giao diện, tạo nhân viên hỗ trợ có quyền hạn chế, thu hồi thiết bị…: xem [docs/TV2_KIEM_TRA.md](docs/TV2_KIEM_TRA.md).

---

## 4. Chạy kiểm thử

```powershell
.\.venv\Scripts\python.exe manage.py test                                    # 801 test Django
.\.venv\Scripts\python.exe -B -m unittest discover -s scripts -p "test_*.py" # 43 test cho công cụ DAST
.\.venv\Scripts\python.exe scripts/static_checks.py                          # quét tĩnh mẫu code cấm + cấu hình bắt buộc
```

Kết quả mong đợi: `Ran 801 tests ... OK`, `Ran 43 tests ... OK`, `QA-02 preliminary scan PASS`. Dòng `WARN ... grant_runtime_privileges.py` là mục cần review thủ công có chủ đích (lệnh cấp quyền MySQL), không phải lỗi.

CI trên GitHub (`.github/workflows/ci.yml`) chạy thêm: MySQL 8.4 thật có TLS với đúng quyền của tài khoản runtime (thử 6 câu SQL phá hoại và kiểm tra MySQL trả lỗi 1142), Bandit, Semgrep, pip-audit.

---

## 5. Cấu trúc thư mục

```text
accounts/   đăng ký, đăng nhập, chặn dò mật khẩu
audit/      nhật ký bảo mật chỉ ghi thêm (không lưu tên đăng nhập)
cart/       giỏ hàng
catalog/    danh mục, sản phẩm, dữ liệu mẫu (seed_catalog)
orders/     đặt hàng, hủy đơn, chuyển trạng thái đơn
mfa/        TOTP, đăng nhập quản trị, phân quyền nhân viên
dbsec/      bảo mật CSDL: mã hóa Fernet, chính sách quyền MySQL theo bảng, cấu hình TLS
core/       middleware bảo mật, header, cô lập tên miền
config/     settings dev / production
scripts/    quét tĩnh, kiểm thử MySQL runtime trong CI, công cụ DAST
deploy/     file biến môi trường mẫu, proxy Vercel Edge (tham khảo)
docs/       yêu cầu, phân công, báo cáo, minh chứng
```

---

## 6. Triển khai lên cloud (tham khảo)

Bản demo cũ chạy trên Azure Container Apps + Azure Database for MySQL (mạng riêng) và Vercel Edge làm lớp biên. Các tài nguyên đó đã xóa; repo giữ lại cấu hình để tham khảo:

- `Dockerfile`: build nhiều tầng, chạy bằng user không phải root, mã nguồn chỉ đọc.
- `deploy/staging.env.example`, `deploy/migrate-job.env.example`: danh sách biến môi trường production (giá trị giả).
- `config/settings/production.py`: từ chối khởi động nếu cấu hình không an toàn (SECRET_KEY ngắn, user CSDL là root, mật khẩu CSDL < 20 ký tự…).
- `.github/workflows/deploy.yml`: quy trình deploy qua OIDC (không lưu mật khẩu cloud trên GitHub). Workflow này **chỉ chạy khi bấm tay** và tự bỏ qua nếu repo chưa cấu hình biến Azure.

Thử image Docker trên máy:
```bash
docker build -t fruitshop .
docker run --env-file deploy/staging.env.example -p 8080:8080 fruitshop   # giá trị giả, chỉ để thử khởi động
```

---

## 7. Tài liệu và nhóm thực hiện

- Yêu cầu và tiêu chí nghiệm thu: [docs/YEU_CAU.md](docs/YEU_CAU.md)
- Phân công 5 thành viên: [docs/PHAN_CONG.md](docs/PHAN_CONG.md)
- Kiến trúc nền tảng: [docs/NEN_TANG.md](docs/NEN_TANG.md)
- Quản trị và TOTP: [docs/TV2_KIEM_TRA.md](docs/TV2_KIEM_TRA.md)
- Quy trình đóng góp: [CONTRIBUTING.md](CONTRIBUTING.md)

> **Lưu ý:** đây là đồ án học tập. `SECRET_KEY` và `FIELD_ENCRYPTION_KEY` trong `config/settings/dev.py` được công khai có chủ đích để chạy local; tuyệt đối không dùng lại cho môi trường thật.

---

## 8. Lời cảm ơn / Acknowledgements

**Tiếng Việt:** Nhóm xin chân thành cảm ơn Google Antigravity cùng các mô hình Gemini 4 Argon và Gemini 4 Carbon đã được cấp quyền sử dụng miễn phí trong quá trình thực hiện đồ án. Antigravity đã hỗ trợ nhóm kiểm thử lại độ chính xác của mã nguồn và gợi ý cách tổ chức mã nguồn gọn gàng, rõ ràng hơn. Đây là kỹ năng *Clean Code* mà sinh viên chúng tôi cần rèn luyện để chuẩn bị cho công việc sau này.

**English:** This work was supported in part by complimentary access to Google Antigravity, Gemini 4 Argon, and Gemini 4 Carbon. Antigravity helped our team re-verify the correctness of the source code and gave guidance on organizing the codebase more cleanly — a *Clean Code* skill that we, as students, need to learn for our future careers.
