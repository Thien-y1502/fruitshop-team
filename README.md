# Secure Fruit Shop – repo nhóm

Đồ án *An toàn ứng dụng Web và Cơ sở dữ liệu*: website bán trái cây an toàn bảo mật (Django + MySQL), triển khai trên Microsoft Azure.

- **Yêu cầu cần đạt:** [docs/YEU_CAU.md](docs/YEU_CAU.md)
- **Phân công 5 thành viên:** [docs/PHAN_CONG.md](docs/PHAN_CONG.md)
- **Quy trình làm việc:** [CONTRIBUTING.md](CONTRIBUTING.md)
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
Repo mới có **khung tối thiểu** (trang chủ, `/healthz`, pipeline CI/CD). Toàn bộ chức năng và biện pháp bảo mật là phần việc của nhóm theo bảng phân công.
