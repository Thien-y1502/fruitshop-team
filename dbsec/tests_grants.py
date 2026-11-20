"""DR-03/DR-07 (review 20/11, TV5): real grants are compared with the policy and fixed in a safe order."""
from django.test import SimpleTestCase

from dbsec.grants import compare, parse_grants, plan

DB = "shop"
ACCOUNT = "'shop_app'@'%'"
TABLES = ["audit_auditevent", "auth_user", "cart_cart", "django_migrations"]
COMPLIANT = [
    "GRANT USAGE ON *.* TO `shop_app`@`%`",
    "GRANT SELECT, INSERT ON `shop`.`audit_auditevent` TO `shop_app`@`%`",
    "GRANT SELECT, INSERT, UPDATE ON `shop`.`auth_user` TO `shop_app`@`%`",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON `shop`.`cart_cart` TO `shop_app`@`%`",
    "GRANT SELECT ON `shop`.`django_migrations` TO `shop_app`@`%`",
]


class GrantComparisonTests(SimpleTestCase):
    def test_compliant_grants_have_no_problems(self):
        self.assertEqual(compare(COMPLIANT, DB, TABLES), [])
        self.assertEqual(plan(COMPLIANT, DB, TABLES, ACCOUNT), [])

    def test_extra_delete_on_append_only_table_is_reported_and_revoked(self):
        lines = COMPLIANT[:1] + ["GRANT SELECT, INSERT, DELETE ON `shop`.`audit_auditevent` TO `shop_app`@`%`"] + COMPLIANT[2:]
        self.assertIn("audit_auditevent: extra DELETE", compare(lines, DB, TABLES))
        self.assertEqual(plan(lines, DB, TABLES, ACCOUNT),
                         ["REVOKE DELETE ON `shop`.`audit_auditevent` FROM 'shop_app'@'%'"])

    def test_database_and_server_wide_rights_and_grant_option_are_problems(self):
        lines = COMPLIANT + [
            "GRANT ALL PRIVILEGES ON `shop`.* TO `shop_app`@`%`",
            "GRANT SELECT ON `shop`.`cart_cart` TO `shop_app`@`%` WITH GRANT OPTION",
        ]
        problems = compare(lines, DB, TABLES)
        self.assertTrue(any("database-wide" in p for p in problems))
        self.assertTrue(any("WITH GRANT OPTION" in p for p in problems))
        self.assertTrue(compare(["GRANT SELECT ON *.* TO `shop_app`@`%`"], DB, []))
        statements = plan(lines, DB, TABLES, ACCOUNT)
        self.assertIn("REVOKE ALL PRIVILEGES ON `shop`.* FROM 'shop_app'@'%'", statements)

    def test_new_table_is_granted_before_any_revoke(self):
        lines = COMPLIANT + ["GRANT SELECT, INSERT, UPDATE, DELETE ON `shop`.`old_table` TO `shop_app`@`%`"]
        statements = plan(lines, DB, TABLES + ["orders_order"], ACCOUNT)
        self.assertTrue(statements[0].startswith("GRANT SELECT, INSERT, UPDATE ON `shop`.`orders_order`"))
        self.assertTrue(statements[-1].startswith("REVOKE"))
        self.assertIn("old_table", statements[-1])

    def test_missing_privilege_is_reported(self):
        self.assertIn("cart_cart: missing DELETE, INSERT, SELECT, UPDATE", compare(COMPLIANT[:3] + COMPLIANT[4:], DB, TABLES))

    def test_other_database_and_garbage_lines_are_problems(self):
        _, problems = parse_grants(["GRANT SELECT ON `other`.`t` TO `shop_app`@`%`", "nonsense"], DB)
        self.assertEqual(len(problems), 2)
