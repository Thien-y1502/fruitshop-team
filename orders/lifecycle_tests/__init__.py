import unittest
from uuid import uuid4

from django.apps import apps

if not apps.is_installed("orders"):
    raise unittest.SkipTest(
        "Orders is not installed. Run orders.lifecycle_tests with "
        "--settings=orders.testing.lifecycle_settings; this skip is not lifecycle validation."
    )

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission

from orders.tests import CheckoutTestCase
from orders.models import Order
from orders import services


class LifecycleTestCase(CheckoutTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.staff = get_user_model().objects.create_user("orders_staff", is_staff=True)
        cls.staff.user_permissions.add(Permission.objects.get(content_type__app_label="orders", codename="change_order"))

    def placed(self, *, actor=None, lines=None):
        user = actor or self.owner
        self.make_cart(actor=user, lines=lines)
        return Order.objects.get(pk=services.checkout(actor=user, checkout_key=uuid4()).order_id)

    def transition(self, order, target="confirmed", *, actor=None):
        return services.transition_order(order_id=order.pk, actor=actor or self.staff, target_status=target)

    def cancel(self, order, *, actor=None):
        return services.cancel_order(order_id=order.pk, actor=actor or self.owner)
