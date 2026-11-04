from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0002_auditevent_object_id_auditevent_object_type_and_more"),
    ]
    operations = [
        migrations.AddField(
            model_name="auditevent", name="identifier_hash",
            field=models.CharField(blank=True, db_index=True, max_length=64),
        ),
        migrations.CreateModel(
            name="AuditMinuteCounter",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event", models.CharField(max_length=40)),
                ("minute", models.DateTimeField()),
                ("count", models.PositiveBigIntegerField(default=0)),
            ],
            options={"constraints": [models.UniqueConstraint(fields=["event", "minute"], name="tv1_minute_uniq")]},
        ),
    ]
