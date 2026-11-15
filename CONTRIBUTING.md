# Quy trình làm việc

## 1. Nhận việc
Mỗi việc là một **Issue** đã gán người (nhãn `tv1` … `tv5`). Chỉ sửa code trong vùng mình sở hữu (docs/PHAN_CONG.md); cần sửa vùng người khác thì nhắn người đó hoặc ghi rõ trong PR.

## 2. Làm việc trên nhánh riêng
```bash
git checkout main && git pull
git checkout -b tv1/dang-ky-dang-nhap
# code + test
python manage.py test
git add . && git commit -m "SR-05: gioi han dang nhap theo IP va tai khoan"
git push -u origin tv1/dang-ky-dang-nhap
```
- Tên nhánh: `tvN/ten-viec-ngan`.
- Commit message bắt đầu bằng mã yêu cầu (FR-xx, SR-xx, DR-xx).
- Không commit trực tiếp lên `main`.

## 3. Pull Request
- Mở PR vào `main`, điền mẫu PR, ghi `Refs #<số issue>` (trưởng nhóm đóng issue khi đủ việc).
- **CI phải xanh** (Tests, Security scans).
- **Không tự merge.** `main` được khóa: PR chỉ merge được sau khi trưởng nhóm (@Thien-y1502) review và Approve. Push thêm commit sau khi đã Approve thì phải duyệt lại.
- Sửa theo góp ý review: push tiếp lên **cùng nhánh**, không mở PR mới.
- Trưởng nhóm merge bằng "Squash and merge".

## 4. Sau khi merge
Workflow **Deploy to staging** tự chạy: test → build image → cập nhật site staging trên Azure → kiểm tra `/healthz`. Khoảng 5 phút sau site hiện phiên bản mới (mã commit ở trang chủ). Nếu workflow đỏ, người vừa merge xem log ở tab **Actions** và sửa ngay.

## 5. Quy tắc bảo mật
- **Không bao giờ** commit mật khẩu, khóa, token, file `.env`. Production đọc bí mật từ biến môi trường (Azure Key Vault).
- Chỉ thử tấn công trên bản chạy local. Không brute-force hay quét tự động site staging.
- Mỗi biện pháp bảo mật phải có test chứng minh (trường hợp được phép và bị từ chối).
