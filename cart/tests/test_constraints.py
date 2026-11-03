"""Database writes intentionally bypass full_clean, never use custom SQL."""
from decimal import Decimal

from django.apps import apps
from django.db import IntegrityError, connection, models, transaction
from django.db.migrations.autodetector import MigrationAutodetector
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.state import ProjectState
from django.db.models.deletion import ProtectedError

from cart.models import Cart, CartItem
from cart.tests import CartTestCase
from dbsec.privileges import FORBIDDEN, runtime_grants


class CartConstraintTests(CartTestCase):
    def setUp(self):
        self.item = self.make_item()
        self.cart = self.item.cart

    def reject(self, operation):
        with self.assertRaises(IntegrityError), transaction.atomic():
            operation()

    def test_backend_matches_contract(self):
        if connection.vendor == "mysql":
            self.assertFalse(connection.mysql_is_mariadb)
            self.assertEqual(connection.mysql_version[:2], (8, 4))
        else:
            self.assertEqual(connection.vendor, "sqlite")

    def test_one_cart_per_user_enforced_in_database(self):
        self.reject(lambda: Cart.objects.create(user=self.owner))
        self.assertEqual(Cart.objects.count(), 1)

    def test_one_item_per_product_and_cart_even_with_bulk_insert(self):
        self.reject(lambda: CartItem.objects.bulk_create([
            CartItem(cart=self.cart, product=self.product, quantity=2)
        ]))
        self.assertEqual(CartItem.objects.count(), 1)

    def test_quantity_range_enforced_without_validation(self):
        for value in (-1, 0, 101):
            with self.subTest(quantity=value):
                self.reject(lambda: CartItem.objects.update(quantity=value))
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 3)

    def test_integer_expression_conversion_is_backend_specific(self):
        operation = lambda: CartItem.objects.update(quantity=models.Value(1.5))
        if connection.vendor == "sqlite":
            self.reject(operation)
        else:
            self.assertEqual(connection.vendor, "mysql")
            operation()
            self.item.refresh_from_db()
            self.assertEqual(self.item.quantity, 2)

    def test_not_null_enforced(self):
        self.reject(lambda: Cart.objects.update(user_id=None))
        for field in ("cart_id", "product_id", "quantity"):
            with self.subTest(field=field):
                self.reject(lambda: CartItem.objects.update(**{field: None}))

    def test_orphan_foreign_keys_rejected(self):
        for model, field in ((Cart, "user_id"), (CartItem, "cart_id"), (CartItem, "product_id")):
            def operation():
                model.objects.update(**{field: 999999})
                connection.check_constraints(table_names=[model._meta.db_table])

            with self.subTest(model=model.__name__, field=field):
                self.reject(operation)

    def test_user_cart_and_product_deletion_protected(self):
        for obj in (self.owner, self.cart, self.product):
            with self.subTest(model=type(obj).__name__), self.assertRaises(ProtectedError):
                obj.delete()
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(CartItem.objects.count(), 1)

    def test_later_inventory_change_does_not_remove_or_rewrite_items(self):
        type(self.product).objects.filter(pk=self.product.pk).update(stock=0, is_active=False)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 3)

    def test_constraint_failure_rolls_back_prior_changes(self):
        original = Cart.objects.values().get(pk=self.cart.pk)
        def operation():
            self.cart.save(update_fields=["updated_at"])
            CartItem.objects.update(quantity=0)

        self.reject(operation)
        self.assertEqual(Cart.objects.values().get(pk=self.cart.pk), original)

    def test_schema_has_real_constraints_and_foreign_keys(self):
        for model in (Cart, CartItem):
            with connection.cursor() as cursor:
                constraints = connection.introspection.get_constraints(cursor, model._meta.db_table)
            for constraint in model._meta.constraints:
                self.assertIn(constraint.name, constraints)
                key = "unique" if isinstance(constraint, models.UniqueConstraint) else "check"
                self.assertTrue(constraints[constraint.name][key])
            foreign_keys = [entry["foreign_key"] for entry in constraints.values() if entry["foreign_key"]]
            if model is Cart:
                self.assertIn((self.owner._meta.db_table, "id"), foreign_keys)
            else:
                self.assertIn((Cart._meta.db_table, "id"), foreign_keys)
                self.assertIn((self.product._meta.db_table, "id"), foreign_keys)

    def test_migration_matches_models(self):
        loader = MigrationLoader(connection)
        self.assertIn(("cart", "0001_initial"), loader.applied_migrations)
        changes = MigrationAutodetector(loader.project_state(), ProjectState.from_apps(apps)).changes(
            graph=loader.graph, trim_to_apps={"cart", "catalog"}
        )
        self.assertNotIn("cart", changes)
        self.assertNotIn("catalog", changes)

    def test_runtime_policy_is_dml_only(self):
        for privileges in runtime_grants([Cart._meta.db_table, CartItem._meta.db_table]).values():
            self.assertEqual(privileges, ("SELECT", "INSERT", "UPDATE", "DELETE"))
            self.assertFalse(FORBIDDEN.intersection(privileges))
