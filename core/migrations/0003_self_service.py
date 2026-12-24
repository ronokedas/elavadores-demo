from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0002_alter_alert_company_alter_audit_company_and_more')]
    operations = [
        migrations.AddField(model_name='presentation', name='self_service',
                            field=models.BooleanField(default=False)),
    ]
