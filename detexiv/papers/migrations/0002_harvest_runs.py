import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("papers", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="paper",
            name="changed_at",
            field=models.DateTimeField(
                default=django.utils.timezone.now,
                help_text="When this copy was last changed.",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="paper",
            name="indexed_at",
            field=models.DateTimeField(
                blank=True,
                help_text="When the search index last got this paper.",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="sourcerecord",
            name="deleted_at",
            field=models.DateTimeField(
                blank=True,
                help_text="When we learned that the source no longer has this paper.",
                null=True,
            ),
        ),
        migrations.CreateModel(
            name="HarvestRun",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "source",
                    models.CharField(choices=[("arxiv", "arXiv")], max_length=20),
                ),
                ("set_name", models.CharField(max_length=50, verbose_name="set")),
                (
                    "since",
                    models.DateField(
                        blank=True,
                        help_text="Older changes were left out. Without a date, this read everything.",
                        null=True,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("running", "Running"),
                            ("complete", "Complete"),
                            ("incomplete", "Incomplete"),
                            ("failed", "Failed"),
                        ],
                        default="running",
                        max_length=20,
                    ),
                ),
                ("started_at", models.DateTimeField(auto_now_add=True)),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                (
                    "source_date",
                    models.DateField(
                        blank=True,
                        help_text="The date at the source when this run started.",
                        null=True,
                    ),
                ),
                ("error", models.TextField(blank=True)),
                ("new", models.PositiveIntegerField(default=0)),
                ("changed", models.PositiveIntegerField(default=0)),
                ("unchanged", models.PositiveIntegerField(default=0)),
                ("deleted", models.PositiveIntegerField(default=0)),
                ("unreadable", models.PositiveIntegerField(default=0)),
                (
                    "with_tex_left",
                    models.PositiveIntegerField(
                        default=0, verbose_name="with TeX left"
                    ),
                ),
            ],
        ),
    ]
