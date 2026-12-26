from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("papers", "0002_harvest_runs"),
    ]

    operations = [
        migrations.RenameField(
            model_name="harvestrun",
            old_name="set_name",
            new_name="category",
        ),
        migrations.AlterField(
            model_name="harvestrun",
            name="category",
            field=models.CharField(max_length=50),
        ),
        # "cs:cs:IR" becomes "cs.IR", and "physics:hep-th" becomes "hep-th". Otherwise,
        # the next harvest would not find the last run and read everything again.
        migrations.RunSQL(
            "UPDATE papers_harvestrun SET category ="
            " replace(regexp_replace(category, '^[^:]*:', ''), ':', '.')",
            migrations.RunSQL.noop,
        ),
    ]
