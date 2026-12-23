"""Rights for the app's own account on the sign-in tables of our apps."""

from django.db import migrations

RULES = """
GRANT SELECT, INSERT, UPDATE ON api_device TO connector_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON
  api_apprequest, api_appcode, api_apptoken, api_recoverycode, api_secondcontact TO connector_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO connector_app;
"""


class Migration(migrations.Migration):
    dependencies = [("api", "0001_tables")]
    operations = [migrations.RunSQL(RULES, migrations.RunSQL.noop)]
