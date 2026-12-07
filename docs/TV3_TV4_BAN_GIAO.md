# Bàn giao TV3 → TV4 sau review 15/11/2026

Base khảo sát: `faff55a1eff5f493ebbe6104c354b337ce659f7a` (main, đã merge PR #12).
Review gốc: [TV5, Issue #3](https://github.com/Thien-y1502/fruitshop-team/issues/3#issuecomment-6893134672).
Nhánh sửa: `tv3/sua-review-1511`. Đây là bàn giao source và hợp đồng; chưa nghiệm thu site/staging/MySQL.

## 1. Phạm vi và phần đã sửa

- DR-03: OrderItem chỉ được đọc bằng SELECT thường. Hủy vẫn khóa User → Product theo PK → Order; đọc lại tập `(id, product_id, quantity)` sau khóa Order để kiểm tra sai lệch. Không đổi grants. Dòng đơn bất biến và mọi writer/lifecycle phải theo mutex owner/Order; không hỗ trợ writer sửa snapshot ngoài giao thức.
- QA-01: Checkout/Lifecycle URLConf test giữ `home`, lỗi, Accounts/Admin thật từ `config.urls`; không đăng ký trùng namespace khi TV4 đã mount. Thay khẳng định “chưa mount” bằng hợp đồng route Checkout, `home`, Admin thật và không có URL sửa đơn tùy ý.
- Catalog settings thêm app idempotent; test role/registry thích ứng cả trạng thái có/chưa có Orders.
- SR-19: thêm suite chấp nhận riêng với 5 event Audit DB thật, không mock, assertion không có username rõ. Các ca commit/rollback/replay/no-op thật vẫn nằm trong hai suite Orders. FAIL của Audit TV1 được giữ riêng, không bỏ assertion để làm xanh.
- QA-05: `scripts/dast_staging.py` và test offline bằng stdlib. Chưa gửi request staging.

Không sửa `config/`, `core/`, `templates/`, `static/`, `audit/`, `mfa/`, `dbsec/`, dependencies hoặc CI. Hai file DAST trong `scripts/` là ngoại lệ sở hữu QA-05 của TV3 đã được cho phép. TV4 vẫn sở hữu script kiểm tra tĩnh và phần còn lại của thư mục đó.

## 2. Việc TV4 cần thực hiện cùng lúc

Thêm **một lần** vào `INSTALLED_APPS` của cấu hình chung (TV3 không tự sửa):

```python
"catalog.apps.CatalogConfig",
"cart.apps.CartConfig",
"orders.apps.OrdersConfig",
```

Mount trong `config/urls.py` (giữ `home`, Accounts, Admin bí mật và handlers hiện tại):

```python
path("cart/", include("cart.urls")),
path("checkout/", include("orders.checkout_urls")),
path("orders/", include("orders.urls")),
```

Namespace tương ứng `cart`, `checkout`, `orders`, mỗi namespace chỉ mount một lần. Không mount `/admin/`, không thêm view/route staff ngoài Admin MFA của TV2. Catalog public views/URL/tìm kiếm/lọc thuộc TV4; manager `.active()` chỉ lọc `is_active`, vẫn giữ hàng đang bán có stock=0.

Đăng ký app và URL **cùng sáu template** sau, dùng `templates/base.html`/CSS chung, không inline script/style, không `safe` hoặc `mark_safe`:

| Template | Context thật | Hành vi cần hiển thị |
|---|---|---|
| `cart/detail.html` | `snapshot`, `form`, `item_id` (có thể None) | Dòng giỏ, cảnh báo, lỗi form; các form thêm/sửa/xóa |
| `orders/checkout_review.html` | `snapshot` (None khi lỗi POST), `form`, `error` (có thể None) | Xác nhận toàn giỏ, field `checkout_key`, lỗi nghiệp vụ/hạ tầng |
| `orders/checkout_receipt.html` | `receipt` | Biên nhận chỉ đọc, snapshot, tổng, link lịch sử; không checkout key |
| `orders/list.html` | `page` | 20 đơn/trang, điều hướng `?page=`, chỉ đơn của mình |
| `orders/detail.html` | `receipt`, `can_cancel` | Snapshot và form hủy nếu được gợi ý; backend vẫn kiểm tra lại |
| `orders/error.html` | `error` (chuỗi hoặc danh sách thông báo) | Lỗi 400/409/503; hỗ trợ cả chuỗi và danh sách, autoescape |

### Các đối tượng context

- `snapshot`: `cart_id` (None nếu chưa có giỏ), `items`, Decimal `total`, `has_unavailable_items`.
- Mỗi dòng giỏ: `item_id`, `product_id`, `name`, `slug`, `quantity`, Decimal `unit_price`, `line_total`, `stock`, `is_active`, tuple `issues`.
- `receipt`: `order_id`, `status`, `status_label`, `created_at`, Decimal `total`, `items`.
- Mỗi dòng receipt: `product_id`, `product_name`, `product_slug`, Decimal `unit_price`, `quantity`, `line_total`. Chỉ dùng snapshot của dòng đơn, không đọc lại tên/giá Product để hiển thị lịch sử.
- Mỗi `page` entry: `order_id`, `status`, `status_label`, `created_at`, `total`. Sắp `created_at DESC, id DESC`. Page sai/ngoài miền trả 404.
- Hiển thị giá VND nguyên bằng format tiếng Việt; không sửa dữ liệu hoặc làm tròn input để chấp nhận giá sai. Không đưa checkout key vào HTML biên nhận/lịch sử, log hoặc URL.

## 3. Routes, form và HTTP

| Method | URL name / path | Input được xử lý | Thành công |
|---|---|---|---|
| GET/HEAD | `cart:detail` `/cart/` | Không nhận Cart ID để chọn chủ | 200, không tạo giỏ |
| POST | `cart:add` `/cart/add/` | `product_id`, `quantity` | 302 về `cart:detail` |
| POST | `cart:update` `/cart/items/<item_id>/quantity/` | `quantity` tuyệt đối | 302 |
| POST | `cart:remove` `/cart/items/<item_id>/remove/` | ID ở URL | 302 |
| GET/HEAD | `checkout:review` `/checkout/` | Không mutation; UUIDv4 mới cho form | 200 |
| POST | `checkout:place` `/checkout/place/` | `checkout_key` bắt buộc | 303 tới `checkout:receipt`, kể cả replay |
| GET/HEAD | `checkout:receipt` `/checkout/receipt/<order_id>/` | ID ở URL | 200 đúng chủ |
| GET/HEAD | `orders:list` `/orders/` | `page`, mặc định 1 | 200 |
| GET/HEAD | `orders:detail` `/orders/<order_id>/` | ID ở URL | 200 đúng chủ |
| POST | `orders:cancel` `/orders/<order_id>/cancel/` | Chỉ ID từ URL | 303 tới `orders:detail`, kể cả no-op |

Mọi POST có `{% csrf_token %}`, action dùng `{% url %}`, không hardcode session/token. `QuantityForm` dùng `quantity`; input Product cho add nằm ở field riêng `product_id`. Add **cộng dồn**; update đặt **số tuyệt đối**. Không gửi user/cart/giá/tổng/status để server quyết định nghiệp vụ.

Không có GET `/cart/<cart_id>/`, URL sửa đơn hoặc endpoint staff tùy ý. CartItem/Order khác chủ trả **404**, kể cả staff/superuser tại URL khách. Chưa đăng nhập được redirect tới login (CSRF middleware có thể trả 403 trước view). Dùng login Accounts thật và giữ MFA Admin của TV2.

### Hiển thị lỗi

| Status | Nguồn / cách xử lý |
|---|---|
| 400 | Quantity/key/nghiệp vụ sai: hiển thị form errors, giữ key cũ, không sinh key thay thế |
| 403 | CSRF/permission: trang lỗi TV4, không lộ token/chi tiết kỹ thuật |
| 404 | Sai ID/vượt BIGINT/khác chủ/không tồn tại; template lỗi phải resolve được `home` |
| 405 | Method sai, giữ backend decorators; không dùng GET thay POST |
| 409 | Xung đột/khóa đã nhận diện; Cart là text, Orders là `orders/error.html`, Checkout giữ form/key |
| 503 | Chưa xác nhận kết quả commit: không hứa “chưa tạo đơn/chưa hoàn kho”; tải lại hoặc thử đúng key/hành động |

Không query lại DB từ template khi đang render lỗi commit không xác định. Không render exception/Traceback. Không tự retry Add; Checkout chỉ retry **cùng key**.

## 4. Luồng và bất biến giao diện

Đăng nhập → Cart → Checkout review → POST toàn giỏ DB → receipt → lịch sử → detail → POST hủy.

- Không giữ chỗ hoặc trừ kho trong Cart. Giá, stock và trạng thái hiển thị theo DB hiện tại.
- Product inactive đã trong giỏ vẫn hiện và xóa được. Chỉ giảm thật sự, sau giảm 1–100 và không vượt stock; bằng/tăng bị từ chối. Stock=0 chỉ xóa được. Không tự xóa dòng hoặc giảm quantity khi GET.
- Giỏ có dòng inactive/thiếu kho: Checkout từ chối **toàn bộ**, không tự bỏ dòng. Snapshot review không phải quyền cho phép checkout.
- Checkout đọc lại giá/kho/trạng thái dưới khóa, tối đa 5 pending, tổng trong miền. Bấm lại cùng key trả Order cũ; không trừ kho/xóa giỏ mới/phát Audit lần nữa.
- Hủy pending/confirmed hoàn đúng một lần; shipped/completed không hủy được. Không đưa hàng về Cart và không chạm timestamp Cart khi hủy.
- Chuyển `pending → confirmed → shipped → completed` chỉ qua Admin permission+MFA; staff không hủy thay khách qua `transition_order`.

## 5. Migrations, seed, logging và Admin

Sau khi app đã đăng ký, TV4/TV5 kiểm tra migration plan rồi dùng **tài khoản migrate riêng** để áp dụng migration theo quy trình deploy. Không chạy bằng tài khoản web, không sửa migration đã merge. Các thao tác dưới đây là hướng dẫn tương lai trên môi trường được nhóm cho phép, chưa thực hiện trên staging trong đợt này:

```text
python manage.py showmigrations catalog cart orders
python manage.py migrate --plan
python manage.py migrate
python manage.py seed_catalog
python manage.py seed_catalog
```

Seed tạo tối thiểu 2 danh mục/6 sản phẩm, chạy lặp giữ bản ghi đã có và không reset giá/kho/trạng thái; không tự chạy lúc startup. TV5 kiểm tra grants sau khi tạo bảng. Không seed/migrate vào production chỉ để kiểm thử.

TV4 cấu hình logger `security.orders` ở INFO với handler/formatter an toàn trong production. Khi Audit installed, TV3 gọi API legacy được TV1 hỗ trợ `record_event(actor, event_type, "Order", order_id)`, cùng transaction. TV1 phải cung cấp structured log **sau commit**, bảo đảm không log thành công sau rollback; không bổ sung fallback che lỗi Audit.

Không tạo `orders/admin.py`. `SecureAdminConfig` và adapter TV2 tự đăng ký model khi app installed. TV2/TV5 kiểm tra roles inventory/orders/manager và `tv2_integration_report`, MFA, readonly snapshot/total/owner. Test TV2 đang giả định thiếu app/permissions phải do TV2 thích ứng; TV3 không xóa/skip chúng để làm xanh.

## 6. QA-01: lệnh và phân loại suite cho TV5

Local dùng duy nhất `C:\Users\khoa1\.venvs\fruitshop-tv3\Scripts\python.exe -B` (3.13.17/Django 5.2.18). Trong CI Python 3.13, TV5 thêm các lệnh tương đương; TV3 không sửa workflow:

```text
python -B manage.py check
python -B manage.py makemigrations --check --dry-run
python -B manage.py test
python -B manage.py test catalog.tests --settings=catalog.testing.settings --noinput
python -B manage.py test cart.tests --settings=cart.testing.settings --noinput
python -B manage.py test orders.tests --settings=orders.testing.settings --noinput
python -B manage.py test orders.lifecycle_tests --settings=orders.testing.lifecycle_settings --noinput
python -B manage.py test orders.testing.audit_integration --settings=orders.testing.lifecycle_settings --testrunner=orders.testing.integration_runner.AuditIntegrationRunner --noinput
python -B -m unittest discover -s scripts -p test_dast_staging.py -v
```

| Nhóm | Vai trò / mức bằng chứng |
|---|---|
| Models/constraints/services/seed | Logic nghiệp vụ, database test thật; không chứng minh MySQL native locking/grants |
| HTTP Cart/Checkout/Orders | CSRF/method/IDOR/input/status/context; unit fixture dùng force_login/locmem không được gọi là acceptance authentication/UI |
| Catalog/Lifecycle admin | Adapter TV2 thật, MFA helper; việc HTTP Accounts/MFA end-to-end dùng suite integration thật riêng |
| `test_audit.py` trong hai suite | Unit API/fallback có mock được ghi rõ; nhóm installed/real commit dùng Audit DB thật; rollback lỗi engine SQLite |
| `orders.testing.audit_integration` | 5 event thật, actor/object ID và assertion không username rõ. Giữ FAIL TV1 nếu còn lỗi |
| `test_runner`, `test_mysql_settings` | Harness/offline guards, không mở MySQL/DNS |
| `scripts/test_dast_staging.py` | Offline stdlib, mock transport để kiểm tra script; không phải DAST staging |
| `mysql_tests` | Explicit module, sai backend phải lỗi; TransactionTestCase/connection riêng; chờ TV5 |

Bốn package SkipTest **tạm giữ khi app thật chưa installed**, tránh import model lỗi ở discovery chung. Suite độc lập dùng runner fail-closed, RUN>0, đủ module, không SKIP/xfail làm xanh. Sau TV4 đăng ký app, guards không còn kích hoạt; khi đó chạy tất cả suite với config chung/templates thật, không chỉ locmem. Không tính bốn package SKIP là test TV3 PASS.

MySQL future commands của TV5 dùng settings guard riêng và explicit concurrency modules. Hai test dùng SQLite authorizer có tag `sqlite_audit_fault`; phải chạy đầy đủ trên SQLite. Trên MySQL **loại rõ hai ca không áp dụng** bằng `--exclude-tag=sqlite_audit_fault`, báo số test chọn/loại, thay bằng fault injection/privilege test MySQL thật. Không SKIP hoặc giả lập row lock để tuyên bố nghiệm thu. Không dùng tài khoản DDL/full-privilege để chứng minh runtime grants.

Sau TV4 mount thật, chạy preflight/adapter acceptance **không dùng template fixture**:

```text
python -B manage.py test orders.testing.shared_integration --settings=config.settings.dev --testrunner=orders.testing.integration_runner.SharedIntegrationRunner --noinput
```

Runner này báo ERROR nếu thiếu app, route hoặc template; không tạo placeholder/skip. Hai ca HTTP adapter không thay thế đăng nhập thật/MFA thật hoặc nghiệm thu hiển thị mobile. Khi app chưa đăng ký, BLOCKED là kết quả đúng; chưa gọi là tích hợp đạt.

## 7. Checklist TV4 và các vấn đề ngoài phạm vi

- [ ] Đăng ký 3 app + mount 3 namespace đúng một lần + 6 template trong cùng PR.
- [ ] Trang Cart/Checkout/Orders render được (không 404 do thiếu route, không TemplateDoesNotExist).
- [ ] Login/redirect/menu/back-link về `home`, error pages 400/403/404/500/CSRF hoạt động.
- [ ] Mọi POST có CSRF; lỗi form giữ field/key, hỗ trợ error chuỗi/danh sách; autoescape XSS.
- [ ] IDOR A/B HTTP trả 404; staff/superuser ở URL khách không bypass.
- [ ] Preview giá VND/tiếng Việt, mobile 390px; snapshot lịch sử không đổi theo Product.
- [ ] Shared acceptance, bốn suite và test TV2 chạy được với settings/common URL thật; TV2 xử lý test giả định app vắng mặt.
- [ ] Admin thật có Category/Product/Order, roles/permissions và MFA đúng.
- [ ] Phối hợp TV5 migrate/seed idempotency trên database test riêng, grants và deployment.
- [ ] Cung cấp catalog search path, static asset thật và marker tổng receipt cho DAST bên dưới.

TV1: `AuditEvent.username` hiện còn plaintext, trái SR-19; suite mới phải FAIL cho đến khi TV1 sửa. `AuditEvent.Event.choices` chưa có 5 Order events; ORM hiện ghi được nhưng cần hợp đồng thống nhất. Không bỏ assertion hoặc chỉnh TV3 để che.

TV2: MFA application log hiện có username rõ trong context; tách với Audit DB. IP rõ là quan sát chính sách riêng, không tự quy thành lỗi SR-19. Các lỗi này đã được ghi nhận, không sửa trong PR TV3.

TV1/TV2: A08 thiếu structured `order_placed` log khi Audit installed; API legacy TV3 gọi đúng. Hợp đồng “đồng thời ghi log” được nêu trong PHAN_CONG; cần after-commit và dedup, không log thành công khi rollback.

TV5: xác minh hủy bằng MySQL 8.4 runtime account chỉ SELECT/INSERT OrderItem; đối chiếu SHOW GRANTS, không nới quyền. Chạy native concurrency/deadlock/timeout và rollback. SQLite ORM/query-shape tests không chứng minh quyền hoặc locking InnoDB đã đạt.

## 8. QA-05: chuẩn bị DAST, chưa chạy staging

Script có hơn 60 kiểm tra riêng cho TLS/HTTPS, headers/CSP, cookie/session, authentication, CSRF, IDOR, XSS/SQLi, quantity/ID, methods và file nhạy cảm. Mỗi mục có ID/description/PASS/FAIL/SKIP/reason/evidence (HTTP status, số byte, điều kiện); không lưu body, mật khẩu, cookie/session, CSRF hoặc checkout key. Không auto-follow redirect, không proxy; resolve một lần/pin IP public, giữ hostname SNI để verify certificate. Tối đa 120 request, interval tối thiểu 0.5 giây, timeout/body size có giới hạn. Không brute-force mật khẩu.

**Chưa được chạy network trong đợt này.** File config thực tế nằm ngoài repo; ví dụ không phải sự cho phép quét:

```json
{
  "origin": "https://fruitshop-staging.example.test",
  "authorization": {
    "environment": "staging",
    "origin": "https://fruitshop-staging.example.test",
    "explicitly_allowed": true,
    "reference": "GROUP-APPROVAL-ID"
  },
  "production_origins": ["https://fruitshop.example.test"],
  "interval": 1.0,
  "request_budget": 120,
  "catalog_path": "/products/",
  "static_path": "/static/css/site.css",
  "accounts": {
    "A": {"username_env": "DAST_A_USER", "password_env": "DAST_A_PASSWORD"},
    "B": {"username_env": "DAST_B_USER", "password_env": "DAST_B_PASSWORD"}
  },
  "fixtures": {"isolated": true, "disposable_product": true, "product_id": 123, "expected_total": "65000.00"}
}
```

Tên A/B phải khác nhau, prefix `dast_`, tài khoản do nhóm cấp riêng; mật khẩu chỉ lấy từ environment. Không tự tạo account vì chưa có API/quyền vô hiệu hóa được chứng minh. Thiếu khả năng xác minh deactivation phải ghi SKIP/BLOCKED; không giả định cleanup hoàn tất. Tài khoản tạm vẫn cần TV1/TV2/TV5 vô hiệu hóa và kiểm tra đăng nhập bị từ chối sau vòng thử.

Hai ca header IP giả chỉ chạy nếu TV1 cung cấp account `LOCKED` (cùng định dạng username_env/password_env), xác nhận account test đã bị khóa bằng `fixtures.prelocked_account_confirmed=true` và cho phép mutations. Mỗi header chỉ thử một lần với mật khẩu của fixture, không brute-force để tạo trạng thái khóa. Thiếu fixture thì BLOCKED; không dùng hai phép thử này để tuyên bố mọi ngưỡng SR-05 đã đạt. IDOR Cart kiểm tra riêng cả sửa và xóa.

Chạy dry-run offline bằng interpreter chỉ định:

```text
python -B scripts/dast_staging.py --config <file-ngoai-repo.json> --dry-run --output <thu-muc-bang-chung-rieng>/dast-dry-run.json
```

Dry-run không DNS/socket, mọi mục SKIP, **không phải QA-05 PASS**. Chỉ sau khi TV4 xong, nhóm cho phép đúng origin, xác nhận staging không trỏ production/tunnel và có fixture riêng, người có quyền mới chạy với `--execute --confirm-staging <dung-origin> --allow-mutations`, lưu JSON đã lọc vào `docs/minh-chung/`. Không chạy lệnh này trong đợt sửa source.

TV4 giữ form POST thật với action/field nêu trên để script đọc token/key; form xóa CartItem có action `/cart/items/<id>/remove/`. Receipt có thể thêm marker an toàn `data-order-total="65000.00"` lấy từ tổng **server**, không checkout key; nếu thiếu marker, script ghi BLOCKED thay vì so giá bằng một chuỗi tình cờ xuất hiện trên trang.

Script chỉ thao tác Product test đã được đánh dấu disposable trong config, chỉ khi Cart A đang rỗng. Cố dọn đúng Item/Order do lượt thử tạo, không xóa toàn giỏ/đơn. Commit không xác định hoặc cleanup không xác nhận phải báo BLOCKED để nhóm đối chiếu bằng tài khoản test; không coi redirect là bằng chứng stock/Audit/grants. TLS 1.0/1.1 bị client OpenSSL chặn trước handshake thì SKIP, không kết luận server từ chối. Tất cả phần này cần chạy staging thật và bằng chứng riêng trước nghiệm thu QA-05.
