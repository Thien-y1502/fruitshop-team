"""DR-11: writes bypassing full_clean must still obey database constraints."""
from decimal import Decimal

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, connection, models, transaction
from django.db.migrations.autodetector import MigrationAutodetector
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.state import ProjectState
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from catalog.models import Category, Product


class CatalogConstraintTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Trái cây", slug="trai-cay")
        self.product = Product.objects.create(
            category=self.category, name="Xoài", slug="xoai", price=Decimal("65000.00"), stock=10
        )

    def assert_database_rejects(self, operation, *, length_error=False):
        error = (IntegrityError, DataError) if length_error else IntegrityError
        with self.assertRaises(error), transaction.atomic():
            operation()

    def test_backend_matches_declared_contract(self):
        if connection.vendor == "mysql":
            self.assertFalse(connection.mysql_is_mariadb)
            self.assertEqual(connection.mysql_version[:2], (8, 4))
        else:
            self.assertEqual(connection.vendor, "sqlite")

    def test_database_rejects_negative_overflow_and_fractional_prices(self):
        for value in (Decimal("-1.00"), Decimal("9999999999.01"), Decimal("1.50")):
            with self.subTest(price=value):
                self.assert_database_rejects(lambda: Product.objects.filter(pk=self.product.pk).update(price=value))
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, Decimal("65000.00"))

    def test_database_rejects_stock_outside_portable_range(self):
        for value in (-1, 2147483648):
            with self.subTest(stock=value):
                self.assert_database_rejects(lambda: Product.objects.filter(pk=self.product.pk).update(stock=value))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_database_rejects_duplicate_category_slug(self):
        self.assert_database_rejects(lambda: Category.objects.create(name="Khác", slug=self.category.slug))

    def test_bulk_insert_cannot_bypass_unique_product_slug(self):
        self.assert_database_rejects(lambda: Product.objects.bulk_create([
            Product(category=self.category, name="Khác", slug=self.product.slug, price=Decimal("1.00"))
        ]))
        self.assertEqual(Product.objects.count(), 1)

    def test_database_rejects_empty_names_and_slugs(self):
        for model in (Category, Product):
            for field in ("name", "slug"):
                with self.subTest(model=model.__name__, field=field):
                    self.assert_database_rejects(lambda: model.objects.update(**{field: ""}))

    def test_database_rejects_overlong_strings(self):
        for model, field, maximum in (
            (Category, "name", 100), (Category, "slug", 100),
            (Product, "name", 200), (Product, "slug", 160), (Product, "description", 2000),
        ):
            with self.subTest(model=model.__name__, field=field):
                self.assert_database_rejects(
                    lambda: model.objects.update(**{field: "á" * (maximum + 1)}), length_error=True
                )

    def test_not_null_is_enforced(self):
        for field in ("category_id", "price", "stock", "name", "slug", "description", "is_active"):
            with self.subTest(field=field):
                self.assert_database_rejects(lambda: Product.objects.update(**{field: None}))

    def test_missing_foreign_key_is_rejected_by_database(self):
        def orphan():
            Product.objects.filter(pk=self.product.pk).update(category_id=self.category.pk + 10000)
            connection.check_constraints(table_names=[Product._meta.db_table])

        self.assert_database_rejects(orphan)
        self.product.refresh_from_db()
        self.assertEqual(self.product.category_id, self.category.pk)

    def test_category_with_products_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.category.delete()
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())

    def test_empty_category_can_be_deleted(self):
        category = Category.objects.create(name="Rỗng", slug="rong")
        category.delete()
        self.assertFalse(Category.objects.filter(slug="rong").exists())

    def test_unreferenced_product_can_be_deleted(self):
        self.product.delete()
        self.assertEqual(Product.objects.count(), 0)
        self.assertEqual(Category.objects.count(), 1)

    def test_constraint_failure_rolls_back_entire_transaction(self):
        def operation():
            Category.objects.create(name="Không được giữ", slug="rollback")
            Product.objects.filter(pk=self.product.pk).update(stock=-1)

        self.assert_database_rejects(operation)
        self.assertFalse(Category.objects.filter(slug="rollback").exists())

    def test_schema_contains_real_checks_unique_and_foreign_key(self):
        for model in (Category, Product):
            with connection.cursor() as cursor:
                constraints = connection.introspection.get_constraints(cursor, model._meta.db_table)
            for constraint in model._meta.constraints:
                with self.subTest(model=model.__name__, constraint=constraint.name):
                    self.assertIn(constraint.name, constraints)
                    key = "unique" if isinstance(constraint, models.UniqueConstraint) else "check"
                    self.assertTrue(constraints[constraint.name][key])
            if model is Product:
                foreign_keys = [item["foreign_key"] for item in constraints.values() if item["foreign_key"]]
                self.assertIn((Category._meta.db_table, "id"), foreign_keys)

    def test_models_match_committed_migration(self):
        loader = MigrationLoader(connection)
        self.assertIn(("catalog", "0001_initial"), loader.applied_migrations)
        changes = MigrationAutodetector(loader.project_state(), ProjectState.from_apps(apps)).changes(
            graph=loader.graph, trim_to_apps={"catalog"}
        )
        self.assertNotIn("catalog", changes)

    def test_non_finite_decimal_is_rejected_before_query_execution(self):
        for value in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
            with self.subTest(price=value), self.assertNumQueries(0):
                with self.assertRaises(ValidationError):
                    Product.objects.filter(pk=self.product.pk).update(price=value)

    def test_decimal_conversion_differs_from_input_validation(self):
        value = Decimal("0.001")
        if connection.vendor == "sqlite":
            self.assert_database_rejects(lambda: Product.objects.filter(pk=self.product.pk).update(price=value))
        else:
            self.assertEqual(connection.vendor, "mysql")
            Product.objects.filter(pk=self.product.pk).update(price=value)
            self.product.refresh_from_db()
            self.assertEqual(self.product.price, Decimal("0.00"))

    def test_integer_expression_conversion_is_backend_specific(self):
        # Value bypasses IntegerField's Python int() conversion; no custom SQL.
        value = models.Value(1.5)
        if connection.vendor == "sqlite":
            self.assert_database_rejects(lambda: Product.objects.filter(pk=self.product.pk).update(stock=value))
        else:
            self.assertEqual(connection.vendor, "mysql")
            Product.objects.filter(pk=self.product.pk).update(stock=value)
            self.product.refresh_from_db()
            self.assertEqual(self.product.stock, 2)
