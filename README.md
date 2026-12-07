# Secure Fruit Shop – repo nhóm

Đồ án *An toàn ứng dụng Web và Cơ sở dữ liệu*: website bán trái cây an toàn bảo mật (Django + MySQL), triển khai trên Microsoft Azure.

- **Yêu cầu cần đạt:** [docs/YEU_CAU.md](docs/YEU_CAU.md)
- **Phân công 5 thành viên:** [docs/PHAN_CONG.md](docs/PHAN_CONG.md)
- **Quy trình làm việc:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Hướng dẫn nền tảng (đọc trước khi code):** [docs/NEN_TANG.md](docs/NEN_TANG.md)
- **TV2 – chạy và kiểm tra quản trị/TOTP:** [docs/TV2_KIEM_TRA.md](docs/TV2_KIEM_TRA.md)
- **TV2 – bàn giao sau sửa lỗi:** [docs/review-tv2/BAN_GIAO_SAU_SUA_LOI.md](docs/review-tv2/BAN_GIAO_SAU_SUA_LOI.md)
- **Site staging (tự cập nhật khi merge vào `main`):** xem mục *Environments → staging* ở trang repo, hoặc tab Actions → lần chạy "Deploy to staging" gần nhất.

## Chạy trên máy
Cần Python 3.13. Dev dùng SQLite (`config.settings.dev`).
```bash
python -m venv .venv
.venv/Scripts/pip install --require-hashes -r requirements.lock   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py seed_catalog          # danh mục và sản phẩm mẫu
.venv/Scripts/python manage.py createsuperuser       # tên ASCII, mật khẩu 12-128 ký tự
.venv/Scripts/python manage.py runserver
```
- Cửa hàng: `http://127.0.0.1:8000/san-pham/`, đăng ký/đăng nhập: `/accounts/register/`, `/accounts/login/`.
- Trang quản trị ở đường dẫn riêng (biến `DJANGO_ADMIN_URL`, mặc định khi dev là `/quan-tri-noi-bo/`), cần TOTP: xem [docs/TV2_KIEM_TRA.md](docs/TV2_KIEM_TRA.md) để cấp quyền đăng ký thiết bị (`authorize_admin_mfa`) và gán vai trò (`set_staff_role`).
- Trên Windows, `mysqlclient` có wheel sẵn cho Python 3.13; nếu lỗi, cài "Microsoft C++ Build Tools".

## Kiểm thử
```bash
python manage.py test                                   # toàn bộ test, gồm test tích hợp TV3
python -B -m unittest discover -s scripts -p "test_*.py"   # test offline của script DAST (QA-05)
python scripts/static_checks.py                         # QA-02: mẫu cấm + cấu hình production bắt buộc
```
CI (`.github/workflows/ci.yml`) chạy thêm: MySQL 8.4 có TLS với đúng quyền của tài khoản runtime (`scripts/ci_runtime_grants.py`), Bandit, Semgrep, pip-audit.

DAST trên staging (chỉ chạy khi được phép, có giới hạn số request):
```bash
python -B scripts/dast_staging.py --config <file ngoài repo> --execute --confirm-staging <origin>     --allow-mutations --register-accounts --await-cleanup-file <file> --output docs/minh-chung/tv3/dast-staging.json
```
Sau khi script báo `CLEANUP`, chạy job `deactivate_test_accounts --prefix dast_` rồi tạo file đã chỉ định.

## Docker
```bash
docker build -t fruitshop .
docker run --env-file deploy/staging.env.example -p 8080:8080 fruitshop   # giá trị giả: chỉ để thử khởi động
```
Biến môi trường của site: [deploy/staging.env.example](deploy/staging.env.example); của job migrate: [deploy/migrate-job.env.example](deploy/migrate-job.env.example).

## Hiện trạng (07/12/2026)
Hoàn tất toàn bộ yêu cầu FR-01..FR-10, SR-01..SR-20, DR-01..DR-11 và QA-01..QA-07: đăng ký/đăng nhập, sản phẩm, giỏ hàng, đặt hàng, đơn hàng, quản trị có TOTP MFA và phân quyền RBAC, bảo mật CSDL MySQL TLS/least-privilege, và nhật ký bảo mật. Các bản sửa rà soát cuối cùng trên PR #15 (bắt buộc `cart_version` khi đặt hàng HTTP và chặn trần `MAX_STOCK` trong admin) cùng luồng CI/CD triển khai Azure staging (`fruitshop-team`, `fruitshop-team-migrate`, `fruitshop-team-cleanup`, `fruitshop-team-dbreport`) đã được hoàn thiện; danh sách đối chiếu review ghi tại các issue #1–#4 và PR #15.
