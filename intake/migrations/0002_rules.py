"""Row security for notes, files and AI counts. Jobs and the month's spending hold no content and stay outside."""

from django.db import migrations

RULES = """
DO $$
DECLARE name text;
BEGIN
  FOREACH name IN ARRAY ARRAY['intake_file', 'intake_capture', 'intake_aiuse'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', name);
    EXECUTE format($p$CREATE POLICY own_business ON %I
      USING (tenant_id = nullif(current_setting('app.tenant', true), '')::uuid)
      WITH CHECK (tenant_id = nullif(current_setting('app.tenant', true), '')::uuid)$p$, name);
  END LOOP;
END $$;

CREATE FUNCTION keep_file_exact() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE may_change text[] := ARRAY['delete_after', 'gone_at', 'key_sealed'];
BEGIN
  IF to_jsonb(NEW) - may_change IS DISTINCT FROM to_jsonb(OLD) - may_change OR OLD.gone_at IS NOT NULL THEN
    RAISE EXCEPTION 'a stored file cannot be changed';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER keep_file_exact BEFORE UPDATE ON intake_file FOR EACH ROW EXECUTE FUNCTION keep_file_exact();

GRANT SELECT, INSERT, UPDATE ON intake_aiuse, intake_spendmonth, intake_aiswitch TO connector_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON intake_file, intake_capture, intake_job, intake_setaside TO connector_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO connector_app;
"""


class Migration(migrations.Migration):
    dependencies = [("intake", "0001_tables")]
    operations = [migrations.RunSQL(RULES, migrations.RunSQL.noop)]
