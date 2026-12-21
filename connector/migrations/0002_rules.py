"""Rules that Postgres itself enforces, whatever the app does."""

from django.db import migrations

OWN_BUSINESS_ONLY = """
DO $$
DECLARE name text;
BEGIN
  FOREACH name IN ARRAY ARRAY['connector_connection', 'connector_bookingcalendar', 'connector_action', 'connector_activity'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', name);
    EXECUTE format($p$CREATE POLICY own_business ON %I
      USING (tenant_id = nullif(current_setting('app.tenant', true), '')::uuid)
      WITH CHECK (tenant_id = nullif(current_setting('app.tenant', true), '')::uuid)$p$, name);
  END LOOP;
END $$;
"""

KEEP_ACTION_EXACT = """
CREATE FUNCTION keep_action_exact() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF ROW(NEW.id, NEW.tenant_id, NEW.kind, NEW.payload, NEW.payload_hash, NEW.requested_by_id, NEW.created_at, NEW.expires_at)
     IS DISTINCT FROM
     ROW(OLD.id, OLD.tenant_id, OLD.kind, OLD.payload, OLD.payload_hash, OLD.requested_by_id, OLD.created_at, OLD.expires_at)
  THEN RAISE EXCEPTION 'a stored action cannot be changed'; END IF;
  IF OLD.state IN ('done', 'failed', 'refused', 'expired') THEN
    RAISE EXCEPTION 'a finished action cannot be changed';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER keep_action_exact BEFORE UPDATE ON connector_action
  FOR EACH ROW EXECUTE FUNCTION keep_action_exact();
"""

# The app's own account: only what it needs. It cannot change or remove lines in the owner's list.
RIGHTS = """
GRANT SELECT ON django_migrations, django_content_type TO connector_app;
GRANT SELECT, INSERT ON connector_tenant, connector_activity TO connector_app;
GRANT SELECT, INSERT, UPDATE ON
  connector_user, connector_grant, connector_bookingcalendar, connector_action TO connector_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON
  django_session, connector_invite, connector_claudeclient, connector_clauderequest, connector_claudecode,
  connector_claudetoken, connector_connectstate, connector_connection TO connector_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO connector_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("connector", "0001_tables"),
        ("sessions", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]
    operations = [
        migrations.RunSQL(OWN_BUSINESS_ONLY, migrations.RunSQL.noop),
        migrations.RunSQL(KEEP_ACTION_EXACT, migrations.RunSQL.noop),
        migrations.RunSQL(RIGHTS, migrations.RunSQL.noop),
    ]
