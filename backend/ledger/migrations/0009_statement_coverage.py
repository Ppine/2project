from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("ledger", "0008_transaction_foreign_amount")]

    operations = [
        migrations.AddField(model_name="statement", name="coverage_start", field=models.DateField(blank=True, null=True)),
        migrations.AddField(model_name="statement", name="coverage_end", field=models.DateField(blank=True, null=True)),
        migrations.AddField(model_name="statement", name="coverage_basis", field=models.CharField(blank=True, max_length=10)),
    ]
