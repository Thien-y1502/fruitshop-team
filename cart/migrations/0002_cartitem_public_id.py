import uuid

from django.db import migrations, models


def populate_cartitem_public_ids(apps, schema_editor):
    CartItem = apps.get_model("cart", "CartItem")
    for item in CartItem.objects.filter(public_id__isnull=True).iterator():
        item.public_id = uuid.uuid4()
        item.save(update_fields=["public_id"])


class Migration(migrations.Migration):

    dependencies = [
        ("cart", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="cartitem",
            name="public_id",
            field=models.UUIDField(editable=False, null=True, verbose_name="Mã dòng giỏ hàng"),
        ),
        migrations.RunPython(populate_cartitem_public_ids, reverse_code=migrations.RunPython.noop),
        migrations.AlterField(
            model_name="cartitem",
            name="public_id",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True, verbose_name="Mã dòng giỏ hàng"),
        ),
    ]
