"""Generate the 18-slide TV2 deliverable. Requires python-pptx==1.0.2 only for authoring."""
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/slides/TV2_bao_mat_quan_tri.pptx"
EVIDENCE = ROOT / "docs/minh-chung/tv2"
GREEN = RGBColor.from_string("136A46")
INK = RGBColor.from_string("19382A")
MUTED = RGBColor.from_string("50685A")
BG = RGBColor.from_string("F4F8F0")

SLIDES = [
    ("SECURE FRUIT SHOP", "TV2 • Quản trị, TOTP và phân quyền", [
        "Đồ án An toàn ứng dụng Web và Cơ sở dữ liệu",
        "Django 5.2 LTS • SQLite local • MySQL production theo TV5",
        "Bản trình bày TV2: kèm ảnh local và trạng thái chờ tích hợp toàn nhóm."]),
    ("Phạm vi TV2", "Từ yêu cầu đến bằng chứng", [
        "SR-11 → SR-14: MFA, cổng admin, phân quyền và URL riêng.",
        "FR-07: adapter quản trị danh mục, sản phẩm và đơn hàng.",
        "DR-07: chống leo quyền CSDL, phối hợp SHOW GRANTS với TV5.",
        "QA-07 + DL-02: mô hình mối đe dọa, ma trận quyền, slide."]),
    ("Tài sản & ranh giới tin cậy", "QA-07", [
        "Bảo vệ: mật khẩu băm, khóa TOTP, phiên, quyền và trạng thái đơn.",
        "Trình duyệt và dữ liệu POST/header không đáng tin cậy.",
        "Mật khẩu → TOTP → cổng phiên MFA → permission theo đối tượng.",
        "Tài khoản web, tài khoản CSDL ứng dụng và migrate là các chủ thể riêng."]),
    ("Mô hình mối đe dọa", "Tấn công → kiểm soát → test", [
        "Mật khẩu staff bị lộ → TOTP bắt buộc → test phiên chỉ mật khẩu.",
        "Phát lại OTP → lưu bước dùng + cập nhật nguyên tử → test stale object.",
        "POST nâng quyền → field giới hạn + kiểm tra khi lưu → test giả mạo.",
        "Leo quyền MySQL → DML theo bảng → test chính sách + SHOW GRANTS thật."]),
    ("Thuật toán TOTP", "SR-11 • RFC 6238", [
        "Bước thời gian: floor(UnixTime / 30), HMAC và dynamic truncation.",
        "Đăng nhập: SHA1, 6 số; tương thích Authenticator qua khóa thủ công.",
        "Chấp nhận lệch ±1 bước; so sánh bằng hmac.compare_digest.",
        "Kiểm tra đủ 18 vector chuẩn SHA1/SHA256/SHA512 và vector HOTP."]),
    ("Khóa & chống phát lại", "Bảo vệ trong CSDL", [
        "Khóa TOTP lưu bằng Fernet của TV5; không lưu Base32 dạng rõ.",
        "Chỉ chấp nhận bước mới hơn last_step của thiết bị.",
        "UPDATE có điều kiện ràng buộc bước, trạng thái và ciphertext.",
        "Khóa hỏng, thiết bị bị vô hiệu hóa hoặc request đọc dữ liệu cũ đều thất bại."]),
    ("Thiết lập thiết bị có kiểm soát", "SR-12", [
        "Mặc định tắt; chỉ bật TOTP_ENROLLMENT_ENABLED trong thời gian thiết lập.",
        "Xác thực mật khẩu staff trước khi phát khóa tạm đã mã hóa.",
        "Phiên tạm hết hạn sau 10 phút, ràng buộc mật khẩu và tài khoản.",
        "Xác nhận mã → tiêu thụ mã → vào admin. Không ghi đè thiết bị có sẵn."]),
    ("Đăng nhập quản trị", "Ảnh local • TV2-01", "01_dang_nhap_quan_tri.png"),
    ("Demo: TOTP sai bị chặn", "Ảnh local • TV2-02", "02_sai_totp.png"),
    ("Sau khi qua hai bước", "Ảnh local • TV2-03", "03_trang_quan_tri.png"),
    ("Chống dò mã & bảo vệ phiên", "SR-11 / SR-12", [
        "5 lần sai/15 phút/tài khoản; 40 yêu cầu/15 phút/IP.",
        "Khóa bộ đếm HMAC; không tin IP do client tự khai trong header.",
        "Đổi mã session khi login; proof ký gắn user, thiết bị, hash mật khẩu.",
        "MFA tối đa 30 phút; thu hồi thiết bị chặn phiên cũ ngay ở yêu cầu tiếp."]),
    ("Ma trận phân quyền", "Vai trò × hành động × đối tượng", [
        "Support: chỉ xem/bật/tắt khách; không sửa staff, quyền hoặc mật khẩu khách.",
        "Inventory: quản lý sản phẩm/kho; Orders: chuyển đơn theo service TV3.",
        "Manager: tập quyền của ba vai trò; không được tự cấp đặc quyền.",
        "Superuser: quản lý staff; vẫn bắt buộc MFA và không được xóa user."]),
    ("Demo: chống leo thang quyền", "SR-13 • kiểm tra trực tiếp POST", [
        "Gửi is_superuser/is_staff/groups trong POST sửa khách: không được cấp quyền.",
        "Gửi URL sửa staff khác hoặc đổi mật khẩu khách: bị từ chối.",
        "Kiểm tra lại ở save_model nếu caller bỏ qua form.",
        "Chạy: manage.py test mfa.tests.UserPermissionsTests -v 2."]),
    ("Quản trị sản phẩm & đơn", "FR-07 • chờ TV3 để chạy với dữ liệu thật", [
        "Adapter tự đăng ký Category/Product/Order khi app TV3 có mặt.",
        "Đơn và dòng đơn chỉ đọc; không tạo/xóa/sửa giá hoặc chủ đơn.",
        "Action: confirmed → shipped → completed, gọi transition_order của TV3.",
        "Test hợp đồng hiện đạt; quy trình và tồn kho thật cần nghiệm thu sau tích hợp."]),
    ("Leo thang đặc quyền CSDL", "DR-07 • phối hợp TV5", [
        "Ứng dụng chỉ DML theo bảng; không GRANT OPTION/CREATE ROUTINE/DDL.",
        "User không DELETE; audit/admin log/order item chỉ SELECT và INSERT.",
        "Tài khoản migrate tách riêng khỏi tài khoản chạy website.",
        "Cần bổ sung SHOW GRANTS bằng tài khoản ứng dụng MySQL; SQLite chưa chứng minh được."]),
    ("Kết quả kiểm tra local", "Xem kết quả lệnh đính kèm để biết số test hiện tại", [
        "Django check đạt; migration không còn thay đổi chưa ghi nhận.",
        "Toàn bộ test local đạt; có vector chuẩn, CSRF, session và POST nâng quyền.",
        "Bandit phạm vi mfa/config: không có Medium/High.",
        "Máy hiện có Python 3.12.9; cần chạy lại Python 3.13/CI theo đề bài."]),
    ("Kiểm tra lại & bàn giao", "Tài liệu và công cụ đã có", [
        "Đọc docs/TV2_KIEM_TRA.md: lệnh chạy, bảng kiểm tra và kết quả mong đợi.",
        "Tạo superuser → bật thiết lập → Authenticator → tắt thiết lập → thử đúng/sai.",
        "Test cấm xóa, sửa staff và cấp quyền; kiểm tra role support bằng giao diện.",
        "Dùng tv2_integration_report --strict để phát hiện app/API còn thiếu."]),
    ("Trạng thái nghiệm thu", "Những bằng chứng còn cần của toàn nhóm", [
        "TV1: audit CSDL và form khách; TV3: model/service sản phẩm, đơn, tồn kho.",
        "TV4: hoàn thiện web/settings/header; TV5: SHOW GRANTS, CI và Azure.",
        "Nguồn: RFC 6238; Django 5.2 admin và authentication backend.",
        "Slide TV2 và ảnh local sẵn sàng; cập nhật bằng chứng toàn nhóm trước khi nộp."]),
]


def textbox(slide, text, x, y, w, h, size=22, color=INK, bold=False):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = shape.text_frame
    frame.word_wrap = True
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    paragraph.font.name = "Aptos"
    paragraph.font.size = Pt(size)
    paragraph.font.color.rgb = color
    paragraph.font.bold = bold
    return shape


def main():
    presentation = Presentation()
    presentation.slide_width, presentation.slide_height = Inches(13.333), Inches(7.5)
    for index, (title, subtitle, body) in enumerate(SLIDES, 1):
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = BG
        textbox(slide, "SECURE FRUIT SHOP  /  TV2", .65, .25, 11, .4, 12, GREEN, True)
        textbox(slide, title, .65, .85, 12, .95, 34, INK, True)
        textbox(slide, subtitle, .68, 1.75, 12, .6, 17, MUTED)
        if isinstance(body, list):
            for number, line in enumerate(body):
                y = 2.65 + number * .86
                textbox(slide, f"{number + 1:02}", .7, y, .6, .5, 16, GREEN, True)
                textbox(slide, line, 1.45, y - .04, 10.9, .8, 22)
        else:
            path = EVIDENCE / body
            if path.exists():
                from PIL import Image
                with Image.open(path) as picture:
                    width, height = picture.size
                scale = min(11.8 / width, 4.25 / height)
                w, h = width * scale, height * scale
                slide.shapes.add_picture(str(path), Inches((13.333 - w) / 2), Inches(2.45), width=Inches(w), height=Inches(h))
            else:
                textbox(slide, f"Chưa chụp ảnh: {body}. Chạy capture_tv2_evidence.py.", .8, 3.2, 11.8, 1.5)
        textbox(slide, "Local evidence • trạng thái tích hợp ghi trong tài liệu TV2", .7, 7.05, 11, .3, 10, MUTED)
        textbox(slide, f"{index:02} / {len(SLIDES)}", 12, 7.03, 1, .3, 11, GREEN)
        slide.notes_slide.notes_text_frame.text = (
            "Đối chiếu docs/TV2_KIEM_TRA.md và docs/TV2_MO_HINH_MOI_DE_DOA.md. "
            "Không suy ra kết quả Azure/MySQL/TV3 từ kiểm tra local. "
            "Nguồn: https://www.rfc-editor.org/rfc/rfc6238 ; "
            "https://docs.djangoproject.com/en/5.2/ref/contrib/admin/ ; "
            "https://docs.djangoproject.com/en/5.2/topics/auth/customizing/"
        )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    presentation.save(OUT)
    print(f"Created {OUT.relative_to(ROOT)} ({len(presentation.slides)} slides)")


if __name__ == "__main__":
    main()
