## Làm gì

SR-11, SR-12, SR-13, SR-14, FR-07: bổ sung quản trị bắt buộc mật khẩu + TOTP, khóa thiết bị mã hóa, chống phát lại và dò mã, phiên MFA, đăng ký thiết bị có cờ, chống leo quyền/xóa user và đường dẫn admin từ môi trường. Adapter sản phẩm/đơn gọi service TV3; kèm QA-07 và PowerPoint 18 slide cho DL-02.

Sửa 5 lỗi review: bật log MFA INFO, audit tự đổi mật khẩu, áp dụng giới hạn mật khẩu 12–128 thống nhất, cấp quyền chỉ xem dòng đơn và từ chối SECRET_KEY production dưới 50 ký tự. Có 13 test hồi quy mới; log chỉ chứa event/ID.

Các thay đổi ngoài vùng TV2 cần TV1/TV4 review: settings chung (validators/log/session/app/backend), production (SR-17/cookie/admin URL), URLconf. Không sửa cấu hình kết nối/mã hóa TV5. Chi tiết: `docs/review-tv2/BAN_GIAO_SAU_SUA_LOI.md`.

## Kiểm tra

- [x] Django check và migration consistency đạt.
- [x] 120 test local đạt, gồm 103 test TV2; SQLite riêng, Python 3.12.9.
- [x] 6 probe review độc lập đạt; có trường hợp được phép và bị từ chối.
- [x] Bandit phạm vi mã/script dự án: 0 Medium/High.
- [x] Không đưa database, .env, token/khóa thật, .venv hoặc file khóa Office vào commit. Khóa/mật khẩu trong test là dữ liệu kiểm thử công khai/cố định, không phải thông tin đăng nhập production.
- [ ] CI Python 3.13, Semgrep, pip-audit trên GitHub: chờ kết quả job thật.
- [ ] Tích hợp accounts/audit TV1, catalog/orders và transition_order TV3; `tv2_integration_report --strict` hiện báo PENDING đúng thiết kế.
- [ ] SHOW GRANTS bằng tài khoản runtime TV5 và nghiệm thu MFA/FR-07 trên Azure sau deploy.

Chỉ merge sau khi CI xanh và một thành viên khác Approve theo CONTRIBUTING.md. Khi deploy cần DJANGO_ADMIN_URL riêng và SECRET_KEY đủ dài; migrate MFA; bật cờ TOTP tạm để staff đăng ký thiết bị rồi tắt. Role orders/manager đã cấp trước sửa cần được cấp lại bằng command để nhận view_orderitem.
