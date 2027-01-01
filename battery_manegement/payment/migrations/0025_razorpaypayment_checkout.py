import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payment", "0024_bazaarcommunicationpayment"),
        ("shiprocket", "0014_shipcheckout_shiporder_checkout"),
    ]

    operations = [
        migrations.AddField(
            model_name="razorpaypayment",
            name="checkout",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="razorpay_payment", to="shiprocket.shipcheckout"),
        ),
    ]
