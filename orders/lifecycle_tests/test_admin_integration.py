from unittest import mock

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.test import override_settings
from django.test import Client
from django.urls import reverse

from mfa.tests import MFATestBase
from mfa.shop_admin import OrderAdmin
from orders import services
from orders.models import Order, OrderItem
from . import LifecycleTestCase


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class OrdersAdminTests(LifecycleTestCase):
    verified_login = MFATestBase.verified_login

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.superuser = get_user_model().objects.create_superuser("admin_superuser", password="test-password")

    def setUp(self):
        super().setUp()
        self.order = self.placed()
        self.url = reverse("admin:orders_order_changelist")

    def assign_role(self, role):
        call_command("set_staff_role", self.staff.pk, role, verbosity=0)

    def action(self, name="confirm_orders", ids=None):
        return self.client.post(self.url, {"action": name, "_selected_action": ids or [self.order.pk], "index": "0"})

    def test_real_adapter_and_readonly_inline_are_registered(self):
        model_admin = admin.site._registry[Order]
        self.assertIsInstance(model_admin, OrderAdmin)
        self.assertEqual(model_admin.inlines[0].model, OrderItem)
        self.assertTrue(self.url.startswith("/" + settings.ADMIN_URL))
        self.assertFalse(self.url.startswith("/admin/"))

    def test_password_only_staff_and_superuser_cannot_call_service_from_admin(self):
        for actor in (self.staff, self.superuser):
            self.client.force_login(actor)
            with self.subTest(actor=actor), mock.patch("orders.services.transition_order") as transition:
                response = self.action()
            self.assertEqual(response.status_code, 302)
            transition.assert_not_called()
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, "pending")

    def test_orders_and_manager_roles_execute_all_three_real_actions(self):
        for role in ("orders", "manager"):
            self.assign_role(role)
            self.verified_login(self.staff)
            order = self.make_order()
            for action, expected in (("confirm_orders", "confirmed"), ("ship_orders", "shipped"), ("complete_orders", "completed")):
                with self.subTest(role=role, action=action):
                    response = self.action(action, [order.pk])
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(Order.objects.get(pk=order.pk).status, expected)

    def test_support_inventory_and_staff_without_permission_are_denied(self):
        for role in ("support", "inventory", None):
            if role:
                self.assign_role(role)
            else:
                self.staff.groups.clear()
                self.staff.user_permissions.clear()
            self.verified_login(self.staff)
            with self.subTest(role=role), mock.patch("orders.services.transition_order") as transition:
                self.assertEqual(self.action().status_code, 403)
                transition.assert_not_called()
            with self.assertRaises(PermissionDenied):
                services.transition_order(order_id=self.order.pk, actor=self.staff, target_status="confirmed")

    def test_admin_batch_has_independent_transactions_and_noop_no_extra_audit(self):
        self.assign_role("orders")
        self.verified_login(self.staff)
        noop = self.make_order(status="confirmed")
        invalid = self.make_order(status="shipped")
        before_noop = Order.objects.get(pk=noop.pk).updated_at
        with mock.patch("orders.events.record_order_transition", wraps=__import__("orders.events", fromlist=["record_order_transition"]).record_order_transition) as event:
            self.assertEqual(self.action(ids=[self.order.pk, noop.pk, invalid.pk]).status_code, 302)
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, "confirmed")
        self.assertEqual(Order.objects.get(pk=noop.pk).updated_at, before_noop)
        self.assertEqual(Order.objects.get(pk=invalid.pk).status, "shipped")
        self.assertEqual(event.call_count, 1)

    def test_busy_validation_subclass_does_not_abort_other_admin_orders(self):
        self.assign_role("orders")
        self.verified_login(self.staff)
        second = self.make_order()
        real = services.transition_order
        def busy(**kwargs):
            if kwargs["order_id"] == self.order.pk:
                raise services.OrderBusyError("busy")
            return real(**kwargs)
        with mock.patch("orders.services.transition_order", side_effect=busy):
            self.assertEqual(self.action(ids=[self.order.pk, second.pk]).status_code, 302)
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, "pending")
        self.assertEqual(Order.objects.get(pk=second.pk).status, "confirmed")

    def test_admin_cannot_edit_owner_total_or_inline_and_delete(self):
        self.assign_role("orders")
        self.verified_login(self.staff)
        url = reverse("admin:orders_order_change", args=[self.order.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        model_admin = admin.site._registry[Order]
        self.assertTrue(set(model_admin.get_readonly_fields(response.wsgi_request)) >= {f.name for f in Order._meta.fields})
        before = self.state()
        # The detail page is view-only: a forged save is refused outright.
        self.assertNotContains(response, 'name="_save"')
        self.assertEqual(self.client.post(url, {"user": self.other.pk, "total": "0", "status": "completed", "_save": "1"}).status_code, 403)
        # Supply a valid inline management form too: the adapter must reject a
        # forged save even after passing the ordinary formset validation layer.
        payload = {"user": self.other.pk, "total": "0", "status": "completed", "_save": "1"}
        formset = response.context["inline_admin_formsets"][0].formset
        for key, value in formset.management_form.initial.items():
            payload[f"{formset.prefix}-{key}"] = value
        for index, form in enumerate(formset.initial_forms):
            payload[f"{formset.prefix}-{index}-id"] = form.instance.pk
            payload[f"{formset.prefix}-{index}-order"] = self.order.pk
        self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:orders_order_delete", args=[self.order.pk])).status_code, 403)
        self.assertEqual(self.state(), before)
        inline = model_admin.inlines[0](Order, admin.site)
        self.assertFalse(inline.has_add_permission(response.wsgi_request))
        self.assertFalse(inline.has_change_permission(response.wsgi_request))
        self.assertFalse(inline.can_delete)
        with self.assertRaises(PermissionDenied):
            model_admin.save_model(response.wsgi_request, self.order, None, True)

    def test_admin_csrf_is_still_enforced_after_valid_mfa(self):
        self.assign_role("orders")
        client = Client(enforce_csrf_checks=True)
        self.verified_login(self.staff, client)
        before = self.state()
        with mock.patch("orders.services.transition_order") as service:
            self.assertEqual(client.post(self.url, {"action": "confirm_orders", "_selected_action": [self.order.pk]}).status_code, 403)
        service.assert_not_called()
        self.assertEqual(self.state(), before)
