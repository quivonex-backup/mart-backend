# Generated for grouped multi-company checkout support.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0013_alter_fcmtoken_token_alter_fcmtoken_user"),
        ("order", "0001_initial"),
        ("shiprocket", "0013_shiporder_delivered_date"),
    ]

    operations = [
        migrations.CreateModel(
            name="ShipCheckout",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("checkout_number", models.CharField(max_length=50, unique=True)),
                ("payment_method", models.CharField(choices=[("COD", "Cash On Delivery"), ("PREPAID", "Prepaid")], max_length=20)),
                ("subtotal", models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ("shipping_charge", models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ("total_amount", models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ("payment_status", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("address", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ship_checkouts", to="order.address")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ship_checkouts", to="accounts.user")),
            ],
        ),
        migrations.AddField(
            model_name="shiporder",
            name="checkout",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="orders", to="shiprocket.shipcheckout"),
        ),
    ]
