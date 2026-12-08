"""FR-08: create missing demo records without resetting operational data."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from catalog.models import Category, Product


CATEGORIES = (
    ("trai-cay-trong-nuoc", "Trái cây đặc sản Việt Nam"),
    ("trai-cay-nhap-khau", "Trái cây nhập khẩu cao cấp"),
    ("trai-cay-huu-co", "Trái cây hữu cơ – VietGAP"),
    ("hop-qua-combo", "Giỏ quà & Combo trái cây"),
)

PRODUCTS = (
    (
        "chuoi",
        "Chuối Laba Đà Lạt (Nải ~1,2 kg)",
        0,
        "25000.00",
        100,
        "Chuối Laba trồng tại cao nguyên Lâm Đồng, vỏ mỏng vàng óng, thịt dẻo thơm và vị ngọt thanh tự nhiên. "
        "Quy cách: 1 nải khoảng 1,2 kg tuyển chọn đều trái. "
        "Bảo quản nơi khô ráo thoáng mát 20–25°C hoặc ngăn mát tủ lạnh khi chín để giữ độ dẻo ngon.",
    ),
    (
        "thanh-long",
        "Thanh long ruột đỏ Long An (1 kg)",
        0,
        "35000.00",
        80,
        "Thanh long ruột đỏ thu hoạch tại vùng chuyên canh Long An theo quy trình an toàn, "
        "vỏ đỏ tươi, ruột tím đỏ đậm giàu chất chống oxy hóa và vị ngọt mát dễ ăn. "
        "Quy cách: túi 1 kg (2–3 trái). Bảo quản ngăn mát 5–8°C và dùng ngon nhất trong 5–7 ngày.",
    ),
    (
        "xoai",
        "Xoài Cát Hòa Lộc Tiền Giang (1 kg)",
        0,
        "65000.00",
        60,
        "Xoài Cát Hòa Lộc đặc sản Cái Bè – Tiền Giang với mùi thơm nồng đặc trưng, thịt vàng ươm, ít xơ, "
        "vị ngọt đậm và hậu thanh. Quy cách: 1 kg (2–3 trái chín cây tự nhiên). "
        "Để ở nhiệt độ phòng đến khi chín mềm rồi bảo quản ngăn mát 6–8°C.",
    ),
    (
        "sau-rieng-ri6",
        "Sầu riêng Ri6 Vĩnh Long (Quả ~2,2 kg)",
        0,
        "245000.00",
        24,
        "Sầu riêng Ri6 trồng tại cù lao Vĩnh Long, cơm vàng óng dày múi, hạt lép, vị béo ngậy và thơm đậm đà. "
        "Quy cách: nguyên quả khoảng 2,2 kg đã kiểm tra độ chín già tại vườn. "
        "Nên dùng ngay khi tách múi hoặc bọc kín bảo quản ngăn mát 4–6°C trong 2–3 ngày.",
    ),
    (
        "buoi-da-xanh",
        "Bưởi da xanh Bến Tre (Quả ~1,4 kg)",
        0,
        "78000.00",
        45,
        "Bưởi da xanh chính gốc Bến Tre, vỏ xanh mỏng dễ bóc, tép hồng ruby mọng nước, không hạt và vị ngọt dịu cân bằng. "
        "Quy cách: quả 1,3–1,5 kg tuyển chọn từng trái. "
        "Bảo quản nơi thoáng mát từ 7–10 ngày, trái càng xuống nước càng ngọt đậm.",
    ),
    (
        "vai-thieu-luc-ngan",
        "Vải thiều Lục Ngạn Bắc Giang (Hộp 1 kg)",
        0,
        "68000.00",
        50,
        "Vải thiều Lục Ngạn thu hái sáng sớm, cùi dày trắng trong, hạt nhỏ, mọng nước và hương thơm ngọt dịu đặc trưng. "
        "Quy cách: hộp 1 kg đóng gói thoáng khí giữ cuống tươi. "
        "Bảo quản ngăn mát 2–5°C trong hộp kín ẩm để giữ vỏ đỏ tươi 4–5 ngày.",
    ),
    (
        "tao",
        "Táo Envy New Zealand size lớn (Hộp 1 kg)",
        1,
        "90000.00",
        50,
        "Táo Envy nhập khẩu chính ngạch từ New Zealand, vỏ đỏ sọc ánh vàng sang trọng, "
        "thịt táo giòn tan, nhiều nước, vị ngọt đậm và chậm thâm khi cắt lát. "
        "Quy cách: hộp 1 kg (3–4 quả). Bảo quản ngăn mát 0–4°C giữ độ giòn suốt 2 tuần.",
    ),
    (
        "nho",
        "Nho đen không hạt Úc (Hộp 500 g)",
        1,
        "120000.00",
        40,
        "Nho đen không hạt Úc trái tròn căng mọng, lớp phấn tự nhiên dày, vỏ mỏng giòn nhẹ, vị ngọt sắc và không chát. "
        "Quy cách: hộp 500 g bảo quản lạnh xuyên suốt. "
        "Giữ nguyên cuống trong ngăn mát 0–4°C và chỉ rửa sạch ngay trước khi thưởng thức.",
    ),
    (
        "kiwi",
        "Kiwi vàng Zespri New Zealand (Hộp 500 g)",
        1,
        "110000.00",
        30,
        "Kiwi vàng Zespri Sungold nhập khẩu New Zealand, vỏ nâu mịn, ruột vàng rực giàu vitamin C, "
        "vị ngọt nhiệt đới hài hòa chút chua thanh dễ chịu. "
        "Quy cách: hộp 500 g (4–5 trái). Bảo quản ngăn mát 2–5°C hoặc để ngoài 1–2 ngày nếu thích ăn mềm.",
    ),
    (
        "cherry-do-my",
        "Cherry đỏ Washington Mỹ (Hộp 500 g)",
        1,
        "265000.00",
        25,
        "Cherry đỏ giống Bing thu hoạch tại bang Washington (Mỹ), quả to size 9.0, cuống xanh tươi, "
        "thịt chắc giòn, mọng nước và ngọt đậm. "
        "Quy cách: hộp 500 g có lỗ thoáng khí. Bảo quản liên tục ở 0–2°C, dùng ngon trong 5–7 ngày.",
    ),
    (
        "le-sua-han-quoc",
        "Lê sữa Hàn Quốc Singo (Hộp 2 quả ~1,1 kg)",
        1,
        "145000.00",
        36,
        "Lê Singo Hàn Quốc trái tròn lớn, vỏ vàng nâu mịn, thịt trắng tinh khiết giòn sần sật, "
        "lượng nước dồi dào và vị ngọt mát thanh họng. "
        "Quy cách: hộp 2 quả khoảng 1,1 kg bọc lưới chống dập. Bảo quản ngăn mát 2–5°C để thưởng thức lạnh.",
    ),
    (
        "cam-navel-uc",
        "Cam vàng Navel Úc (Túi 1 kg)",
        1,
        "89000.00",
        55,
        "Cam vàng Navel trồng tại lưu vực sông Murray (Úc), vỏ mỏng thơm tinh dầu, không hạt, "
        "múi cam mọng nước và vị ngọt đậm giàu vitamin C. "
        "Quy cách: túi 1 kg (3–4 trái). Bảo quản ngăn mát 4–8°C giữ độ tươi đến 2 tuần.",
    ),
    (
        "dau-tay-da-lat",
        "Dâu tây giống Nhật Đà Lạt (Hộp 300 g)",
        2,
        "155000.00",
        28,
        "Dâu tây canh tác thủy canh trong nhà kính đạt chuẩn VietGAP tại Đà Lạt, "
        "trái đỏ mọng đều màu, hương thơm dịu, thịt chắc và vị ngọt thanh không gắt. "
        "Quy cách: hộp 300 g lót đệm giảm chấn. Bảo quản ngăn mát 2–4°C và rửa nhẹ ngay trước khi ăn.",
    ),
    (
        "bo-034-lam-dong",
        "Bơ sáp 034 Lâm Đồng VietGAP (1 kg)",
        2,
        "75000.00",
        48,
        "Bơ 034 chuẩn giống Bảo Lộc – Lâm Đồng canh tác theo hướng hữu cơ VietGAP, "
        "trái thuôn dài, hạt nhỏ, thịt vàng xanh dẻo quánh và độ béo mịn cao. "
        "Quy cách: 1 kg (2–3 trái). Ủ nơi thoáng ở nhiệt độ phòng đến khi ấn nhẹ đầu cuống thấy mềm đều.",
    ),
    (
        "oi-ruby-huu-co",
        "Ổi Ruby ruột hồng hữu cơ (1 kg)",
        2,
        "52000.00",
        65,
        "Ổi Ruby trồng theo tiêu chuẩn hữu cơ không thuốc bảo vệ thực vật hóa học, "
        "ít hạt, ruột hồng san hô đẹp mắt, thịt giòn ngọt và thơm nhẹ. "
        "Quy cách: túi 1 kg (3–4 trái). Bảo quản ngăn mát 5–8°C giúp ổi giòn lâu đến 7 ngày.",
    ),
    (
        "dua-luoi-ichiba",
        "Dưa lưới Ichiba chuẩn VietGAP (Quả ~1,5 kg)",
        2,
        "125000.00",
        32,
        "Dưa lưới giống Nhật Ichiba trồng trong nhà màng công nghệ cao chuẩn VietGAP, "
        "vân lưới nổi đều, ruột cam mọng nước, độ ngọt cao và hương thơm mát dịu. "
        "Quy cách: nguyên quả khoảng 1,5 kg. Để chín thêm 1–2 ngày rồi ướp lạnh trước khi cắt thưởng thức.",
    ),
    (
        "hop-qua-nhap-khau",
        "Hộp quà trái cây nhập khẩu cao cấp (2,5 kg)",
        3,
        "490000.00",
        18,
        "Hộp quà thiết kế sang trọng với ruy băng lụa và thiệp chúc mừng, gồm Táo Envy, Nho đen Úc, "
        "Kiwi vàng Zespri, Cam Navel và Lê Hàn Quốc tuyển chọn loại 1. "
        "Quy cách: hộp cứng 2,5 kg lịch sự, phù hợp biếu tặng đối tác, gia đình và dịp lễ.",
    ),
    (
        "combo-gia-dinh-5-ngay",
        "Combo trái cây tươi gia đình 5 ngày (3,5 kg)",
        3,
        "295000.00",
        22,
        "Set trái cây cân bằng dinh dưỡng cho cả gia đình dùng trong 5 ngày: Xoài Cát Hòa Lộc, "
        "Cam Navel Úc, Chuối Laba Đà Lạt, Táo Envy và Ổi Ruby hữu cơ. "
        "Quy cách: thùng kraft thoáng khí 3,5 kg, phân loại sẵn theo độ chín để dùng dần mỗi ngày.",
    ),
)


class Command(BaseCommand):
    help = "Tạo dữ liệu Catalog còn thiếu; giữ nguyên mọi bản ghi đã có (FR-08)."
    requires_migrations_checks = True

    def add_arguments(self, parser):
        parser.add_argument(
            "--refresh-descriptions",
            action="store_true",
            help="Cập nhật tên và mô tả chuẩn cho các danh mục/sản phẩm mẫu đã tồn tại (không đổi giá, tồn kho, trạng thái).",
        )

    def handle(self, *args, **options):
        refresh_descriptions = bool(options.get("refresh_descriptions"))
        created_categories = updated_categories = 0
        created_products = updated_products = 0
        try:
            with transaction.atomic():
                categories = []
                for slug, name in CATEGORIES:
                    category = Category.objects.filter(slug=slug).first()
                    if category is None:
                        category = Category(slug=slug, name=name)
                        category.full_clean()
                        category.save()
                        created_categories += 1
                    elif refresh_descriptions and category.name != name:
                        category.name = name
                        category.full_clean()
                        category.save(update_fields=["name", "updated_at"])
                        updated_categories += 1
                    categories.append(category)

                for slug, name, category_index, price, stock, description in PRODUCTS:
                    category = categories[category_index]
                    product = Product.objects.filter(slug=slug).first()
                    if product is not None:
                        if product.category_id != category.pk:
                            raise CommandError(f"Sản phẩm mẫu '{slug}' đang thuộc danh mục khác.")
                        if refresh_descriptions and (
                            product.name != name or product.description != description
                        ):
                            product.name = name
                            product.description = description
                            product.full_clean()
                            product.save(update_fields=["name", "description", "updated_at"])
                            updated_products += 1
                        continue
                    product = Product(
                        slug=slug,
                        name=name,
                        category=category,
                        description=description,
                        price=Decimal(price),
                        stock=stock,
                        is_active=True,
                    )
                    product.full_clean()
                    product.save()
                    created_products += 1
        except (ValidationError, IntegrityError) as error:
            raise CommandError("Không thể tạo dữ liệu mẫu hợp lệ; giao dịch đã được hoàn tác.") from error

        kept_categories = len(CATEGORIES) - created_categories - updated_categories
        kept_products = len(PRODUCTS) - created_products - updated_products
        self.stdout.write(self.style.SUCCESS(
            f"Category: created={created_categories}, updated={updated_categories}, kept={kept_categories}; "
            f"Product: created={created_products}, updated={updated_products}, kept={kept_products}."
        ))
