# Secure Fruit Shop – repo nhóm

Đồ án *An toàn ứng dụng Web và Cơ sở dữ liệu*: website bán trái cây an toàn bảo mật (Django + MySQL), triển khai trên Microsoft Azure.

- **Yêu cầu cần đạt:** [docs/YEU_CAU.md](docs/YEU_CAU.md)
- **Phân công 5 thành viên:** [docs/PHAN_CONG.md](docs/PHAN_CONG.md)
- **Quy trình làm việc:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Hướng dẫn nền tảng (đọc trước khi code):** [docs/NEN_TANG.md](docs/NEN_TANG.md)
- **Site staging (tự cập nhật khi merge vào `main`):** xem mục *Environments → staging* ở trang repo, hoặc tab Actions → lần chạy "Deploy to staging" gần nhất.

## Chạy trên máy
```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Linux/macOS: .venv/bin/pip
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py runserver
.venv/Scripts/python manage.py test
```
Trên Windows, nếu `pip install mysqlclient` lỗi, cài "Microsoft C++ Build Tools" hoặc tạm bỏ dòng `mysqlclient` khi chạy local (dev dùng SQLite).

## Hiện trạng
- **Xong (TV5 – nền tảng):** mã hóa cột, kết nối MySQL TLS có xác minh, tách tài khoản migrate/ứng dụng với quyền theo bảng, Dockerfile an toàn + khóa hash, CI có Semgrep/Bandit/pip-audit, deploy tự động có bước migrate riêng.
- **Đang làm:** TV1–TV4 theo bảng phân công.
