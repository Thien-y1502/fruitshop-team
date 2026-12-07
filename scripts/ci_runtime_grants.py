"""CI only (TV5, DR-03/SR-09): run the real business flows as the *runtime* MySQL account.

The unit tests run with an account that may do anything, so they cannot catch a
query that the least-privilege runtime account is not allowed to run (for
example SELECT ... FOR UPDATE on an append-only table, MySQL error 1142).
This script runs after ``manage.py release`` (migrate + grant_runtime_privileges)
and connects with the runtime account only. It refuses to run anywhere but a
throwaway CI database on the loopback interface.
"""
import os
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def guard():
    if os.environ.get("CI_RUNTIME_GRANTS") != "1":
        raise SystemExit("Set CI_RUNTIME_GRANTS=1: this script writes test data")
    if os.environ.get("DB_HOST") not in {"127.0.0.1", "::1"} or not os.environ.get("DB_NAME", "").startswith("ci_"):
        raise SystemExit("Only a loopback ci_* database is allowed")


def expect_denied(label, action):
    from django.db import DatabaseError, transaction

    try:
        with transaction.atomic():
            action()
    except DatabaseError as error:
        code = error.args[0] if error.args else None
        if code not in (1142, 1143):
            raise SystemExit(f"FAIL {label}: unexpected database error {code}")
        print(f"PASS {label}: denied ({code})")
        return
    raise SystemExit(f"FAIL {label}: the runtime account was allowed")


def main():
    guard()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.core.management import call_command
    from django.db import connection, transaction
    from django.test import RequestFactory

    from accounts.lockout import release, reserve_login_attempt, reserve_registration
    from audit.models import AuditEvent
    from audit.services import record_event
    from cart import services as cart_services
    from catalog.models import Category, Product
    from orders import services as order_services
    from orders.models import Order, OrderItem

    with connection.cursor() as cursor:
        cursor.execute("SELECT CURRENT_USER()")
        current = cursor.fetchone()[0]
    if not current.startswith(os.environ["DB_USER"] + "@"):
        raise SystemExit("FAIL: not connected as the runtime account")
    print("connected as", current)
    # The runtime account checks its own grants against dbsec.privileges (fails on any extra right).
    call_command("db_security_report")

    users = get_user_model().objects
    suffix = uuid4().hex[:8]
    customer = users.create_user(f"ci_customer_{suffix}", password=uuid4().hex + "Aa1!")
    staff = users.create_user(f"ci_staff_{suffix}", password=uuid4().hex + "Aa1!", is_staff=True)
    staff.user_permissions.add(*Permission.objects.filter(
        content_type__app_label="orders", codename__in=["view_order", "change_order"]))
    category = Category.objects.create(name=f"CI {suffix}", slug=f"ci-{suffix}")
    product = Product.objects.create(category=category, name=f"CI {suffix}", slug=f"ci-p-{suffix}",
                                     price=Decimal("65000.00"), stock=10, is_active=True)
    request = RequestFactory().post("/", REMOTE_ADDR="192.0.2.10")

    # Customer login/registration counters (atomic reservation, no locking reads needed).
    reservation = reserve_login_attempt(request, customer.username)
    assert reservation, "login reservation failed"
    release(reservation)
    assert reserve_registration(request), "registration reservation failed"
    print("PASS login and registration throttling")

    # Cart -> checkout -> cancel, the flow that broke on DR-03 before.
    cart_services.add_item(actor=customer, product_id=product.pk, quantity=2)
    placed = order_services.checkout(actor=customer, checkout_key=uuid4(), request=request)
    product.refresh_from_db()
    assert product.stock == 8, product.stock
    order_services.cancel_order(order_id=placed.order_id, actor=customer, request=request)
    product.refresh_from_db()
    assert product.stock == 10, product.stock
    print("PASS checkout and cancellation with stock refund")

    cart_services.add_item(actor=customer, product_id=product.pk, quantity=1)
    second = order_services.checkout(actor=customer, checkout_key=uuid4())
    for status in ("confirmed", "shipped", "completed"):
        order_services.transition_order(order_id=second.order_id, actor=staff, target_status=status)
    print("PASS staff order transitions")

    # Admin stock edit locks the product row (catalog_product has full DML).
    with transaction.atomic():
        Product.objects.select_for_update().get(pk=product.pk)
    print("PASS product row lock")

    event = record_event(request, AuditEvent.Event.LOGIN_FAILED, username="someone")
    assert event.subject_hmac and not hasattr(event, "username")
    print("PASS audit insert")

    # Least privilege really holds for the runtime account (DR-03).
    expect_denied("delete audit row", lambda: AuditEvent.objects.filter(pk=event.pk).delete())
    expect_denied("update audit row", lambda: AuditEvent.objects.filter(pk=event.pk).update(object_id="x"))
    expect_denied("update order line", lambda: OrderItem.objects.filter(order_id=second.order_id).update(quantity=99))
    expect_denied("delete order", lambda: Order.objects.filter(pk=second.order_id)._raw_delete(Order.objects.db))
    expect_denied("delete user", lambda: users.filter(pk=customer.pk)._raw_delete(users.db))
    expect_denied("create table", lambda: connection.cursor().execute("CREATE TABLE ci_should_fail (id INT)"))

    call_command("daily_cleanup")
    call_command("deactivate_test_accounts", "--prefix", "ci_customer_")
    customer.refresh_from_db()
    assert not customer.is_active
    print("PASS daily cleanup and test account deactivation")
    print("ALL RUNTIME GRANT CHECKS PASSED")


if __name__ == "__main__":
    main()
