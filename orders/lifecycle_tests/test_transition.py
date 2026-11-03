from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied, ValidationError

from orders import lifecycle, services
from orders.models import Order
from . import LifecycleTestCase


class TransitionTests(LifecycleTestCase):
    def test_three_forward_edges_do_not_touch_inventory_or_snapshots(self):
        order = self.placed()
        before = self.state()
        for target in ("confirmed", "shipped", "completed"):
            with self.subTest(target=target):
                result = self.transition(order, target)
                self.assertEqual((result.order_id, result.status, result.changed), (order.pk, target, True))
                after = self.state()
                for key in before:
                    if key != "orders.Order":
                        self.assertEqual(before[key], after[key])
                changed = {key for key in before["orders.Order"][0] if before["orders.Order"][0][key] != after["orders.Order"][0][key]}
                self.assertEqual(changed, {"status", "updated_at"})

    def test_supported_current_target_is_noop_without_event(self):
        order = self.placed()
        for target in ("confirmed", "shipped", "completed"):
            self.transition(order, target)
            before = self.state()
            with mock.patch("orders.events.record_order_transition") as event:
                result = self.transition(order, target)
            self.assertFalse(result.changed)
            self.assertEqual(before, self.state())
            event.assert_not_called()

    def test_invalid_edges_all_rejected_without_write(self):
        valid = {("pending", "confirmed"), ("confirmed", "shipped"), ("shipped", "completed")}
        for source in Order.Status.values:
            for target in ("confirmed", "shipped", "completed"):
                if (source, target) in valid or source == target:
                    continue
                with self.subTest(source=source, target=target):
                    order = self.make_order(status=source)
                    before = self.state()
                    with self.assertRaises(ValidationError):
                        self.transition(order, target)
                    self.assertEqual(self.state(), before)

    def test_pending_cancelled_unknown_and_nonstring_targets_are_invalid(self):
        order = self.make_order()
        for target in ("pending", "cancelled", "", "CONFIRMED", None, [], 1):
            with self.subTest(target=target), self.assertRaises(ValidationError):
                self.transition(order, target)

    def test_permission_denied_before_order_lookup(self):
        with mock.patch.object(Order.objects, "filter", side_effect=AssertionError("Leaked order lookup")):
            with self.assertRaises(PermissionDenied):
                services.transition_order(actor=self.other, order_id=0, target_status="confirmed")

    def test_invalid_or_missing_staff_order_is_validation_error(self):
        for value in (0, -1, "bad", True, 2**63, 9223372036854775807):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                services.transition_order(actor=self.staff, order_id=value, target_status="confirmed")

    def test_group_name_does_not_grant_permission(self):
        self.other.is_staff = True
        self.other.save(update_fields=["is_staff"])
        self.other.groups.add(Group.objects.create(name="orders"))
        with self.assertRaises(PermissionDenied):
            self.transition(self.make_order(), actor=self.other)

    def test_cached_permission_is_not_trusted(self):
        self.assertTrue(self.staff.has_perm("orders.change_order"))
        self.staff.user_permissions.clear()
        with self.assertRaises(PermissionDenied):
            self.transition(self.make_order())

    def test_new_permission_is_read_despite_stale_negative_cache(self):
        self.other.is_staff = True
        self.other.save(update_fields=["is_staff"])
        self.assertFalse(self.other.has_perm("orders.change_order"))
        self.other.user_permissions.add(Permission.objects.get(content_type__app_label="orders", codename="change_order"))
        self.assertTrue(self.transition(self.make_order(), actor=self.other).changed)

    def test_actor_disabled_or_demoted_in_database_is_denied(self):
        order = self.make_order()
        for changes in ({"is_active": False}, {"is_staff": False}):
            with self.subTest(changes=changes):
                get_user_model().objects.filter(pk=self.staff.pk).update(**changes)
                with self.assertRaises(PermissionDenied):
                    self.transition(order)
                get_user_model().objects.filter(pk=self.staff.pk).update(is_active=True, is_staff=True)

    def test_permission_revoked_after_preliminary_lookup_is_checked_again(self):
        order = self.make_order()
        original = lifecycle._lock_order
        def revoke(*args):
            locked = original(*args)
            self.staff.user_permissions.clear()
            return locked
        with mock.patch("orders.lifecycle._lock_order", side_effect=revoke), self.assertRaises(PermissionDenied):
            self.transition(order)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "pending")

    def test_disabled_owner_does_not_prevent_authorized_staff_action(self):
        order = self.make_order()
        get_user_model().objects.filter(pk=self.owner.pk).update(is_active=False)
        self.assertTrue(self.transition(order).changed)

    def test_owner_changed_after_preliminary_lookup_aborts_and_rolls_back(self):
        order = self.make_order()
        before = self.state()
        real = lifecycle._lock_users
        def swap(*args):
            user = real(*args)
            Order.objects.filter(pk=order.pk).update(user=self.other)
            return user
        with mock.patch("orders.lifecycle._lock_users", side_effect=swap), self.assertRaises(services.OrderConflictError):
            self.transition(order)
        self.assertEqual(self.state(), before)

    def test_noop_still_requires_permission(self):
        order = self.make_order(status="confirmed")
        with self.assertRaises(PermissionDenied):
            self.transition(order, actor=self.other)

    def test_confirmation_frees_pending_slot_for_real_checkout(self):
        orders = [self.make_order() for _ in range(5)]
        self.transition(orders[0])
        self.placed()
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 5)
