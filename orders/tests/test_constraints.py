"""DR-11: actual constraints via ORM writes bypassing model validation."""
from decimal import Decimal
from uuid import uuid4

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, connection, models, transaction
from django.db.migrations.autodetector import MigrationAutodetector
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.state import ProjectState
from django.db.models.deletion import ProtectedError

from dbsec.privileges import runtime_grants
from orders.models import Order, OrderItem
from orders.tests import CheckoutTestCase


class OrderConstraintTests(CheckoutTestCase):
    def setUp(self):
        self.order = self.make_order()
        self.line = self.order.items.get()

    def reject(self, operation, *, length_error=False):
        errors = (IntegrityError, DataError) if length_error else IntegrityError
        with self.assertRaises(errors), transaction.atomic():
            operation()

    def test_backend_matches_contract(self):
        if connection.vendor == "mysql":
            self.assertFalse(connection.mysql_is_mariadb)
            self.assertEqual(connection.mysql_version[:2], (8, 4))
        else:
            self.assertEqual(connection.vendor, "sqlite")

    def test_user_key_unique_and_different_users_can_share_key(self):
        self.reject(lambda: Order.objects.create(user=self.owner, checkout_key=self.order.checkout_key, total=Decimal("0.00")))
        Order.objects.create(user=self.other, checkout_key=self.order.checkout_key, total=Decimal("0.00"))
        self.assertEqual(Order.objects.count(), 2)

    def test_product_unique_within_order_even_on_bulk_create(self):
        self.reject(lambda: OrderItem.objects.bulk_create([OrderItem(
            order=self.order, product=self.product, product_name="Xoài", product_slug="xoai",
            unit_price=Decimal("1.00"), quantity=1,
        )]))

    def test_total_and_unit_price_checks_reject_bad_stored_values(self):
        for model, field in ((Order, "total"), (OrderItem, "unit_price")):
            for value in (Decimal("-1.00"), Decimal("1.50"), Decimal("9999999999.50")):
                with self.subTest(model=model.__name__, value=value):
                    self.reject(lambda: model.objects.update(**{field: value}))
            self.reject(lambda: model.objects.update(**{field: Decimal("10000000000.00")}), length_error=True)

    def test_quantity_and_status_checks(self):
        for value in (-1, 0, 101):
            with self.subTest(quantity=value):
                self.reject(lambda: OrderItem.objects.update(quantity=value))
        self.reject(lambda: Order.objects.update(status="invalid"))

    def test_fractional_integer_expression_is_backend_specific(self):
        operation = lambda: OrderItem.objects.update(quantity=models.Value(1.5))
        if connection.vendor == "sqlite":
            self.reject(operation)
        else:
            operation()
            self.line.refresh_from_db()
            self.assertEqual(self.line.quantity, 2)

    def test_snapshot_length_checks(self):
        for field, maximum in (("product_name", 200), ("product_slug", 160)):
            with self.subTest(field=field):
                self.reject(lambda: OrderItem.objects.update(**{field: ""}))
                self.reject(lambda: OrderItem.objects.update(**{field: "á" * (maximum + 1)}), length_error=True)

    def test_not_null(self):
        for model, fields in (
            (Order, ("user_id", "checkout_key", "total", "status")),
            (OrderItem, ("order_id", "product_id", "product_name", "product_slug", "unit_price", "quantity")),
        ):
            for field in fields:
                with self.subTest(model=model.__name__, field=field):
                    self.reject(lambda: model.objects.update(**{field: None}))

    def test_foreign_key_checks(self):
        for model, field in ((Order, "user_id"), (OrderItem, "order_id"), (OrderItem, "product_id")):
            def operation():
                model.objects.update(**{field: 999999})
                connection.check_constraints(table_names=[model._meta.db_table])

            with self.subTest(model=model.__name__, field=field):
                self.reject(operation)

    def test_user_product_and_order_deletion_are_protected(self):
        for obj in (self.owner, self.product, self.order):
            with self.subTest(model=type(obj).__name__), self.assertRaises(ProtectedError):
                obj.delete()

    def test_non_finite_money_rejected_during_preparation_not_by_check(self):
        for model, field in ((Order, "total"), (OrderItem, "unit_price")):
            for value in (Decimal("NaN"), Decimal("Infinity")):
                with self.subTest(model=model.__name__, value=value), self.assertNumQueries(0):
                    with self.assertRaises(ValidationError):
                        model._meta.get_field(field).get_db_prep_value(value, connection)

    def test_schema_constraints_index_and_foreign_keys(self):
        for model in (Order, OrderItem):
            with connection.cursor() as cursor:
                constraints = connection.introspection.get_constraints(cursor, model._meta.db_table)
            for constraint in model._meta.constraints:
                self.assertIn(constraint.name, constraints)
                key = "unique" if isinstance(constraint, models.UniqueConstraint) else "check"
                self.assertTrue(constraints[constraint.name][key])
            foreign_keys = [entry["foreign_key"] for entry in constraints.values() if entry["foreign_key"]]
            if model is Order:
                self.assertIn((self.owner._meta.db_table, "id"), foreign_keys)
                self.assertTrue(constraints["orders_user_status_idx"]["index"])
            else:
                self.assertIn((Order._meta.db_table, "id"), foreign_keys)
                self.assertIn((self.product._meta.db_table, "id"), foreign_keys)

    def test_migration_matches_models(self):
        loader = MigrationLoader(connection)
        self.assertIn(("orders", "0001_initial"), loader.applied_migrations)
        changes = MigrationAutodetector(loader.project_state(), ProjectState.from_apps(apps)).changes(
            graph=loader.graph, trim_to_apps={"orders", "cart", "catalog"}
        )
        for label in ("orders", "cart", "catalog"):
            self.assertNotIn(label, changes)

    def test_existing_runtime_policy_protects_history(self):
        policy = runtime_grants([Order._meta.db_table, OrderItem._meta.db_table])
        self.assertEqual(policy["orders_order"], ("SELECT", "INSERT", "UPDATE"))
        self.assertEqual(policy["orders_orderitem"], ("SELECT", "INSERT"))

    def test_pending_limit_is_not_claimed_as_a_database_check(self):
        # Deliberate legacy/anomalous state, impossible via Checkout but not a
        # single-row CHECK invariant. The service must reject further creation.
        for _ in range(5):
            self.make_order()
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 6)
