from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("ledger", "0009_statement_coverage")]

    operations = [
        migrations.AlterField(
            model_name="agenttoken",
            name="scope",
            field=models.CharField(choices=[("read", "읽기 전용"), ("confirm", "읽기 + 서비스 확인 저장"),
                                            ("app", "앱 (읽기 + 알림 전송)")], default="read", max_length=10),
        ),
    ]
