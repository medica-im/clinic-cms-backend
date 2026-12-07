"""A card may show an entry's label as its title, with the full name under it, as a setting of the directory.

Off by default: every directory keeps showing the label only in place of a name
over 30 characters, so no list changes the day this is deployed.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('directory', '0037_setting_for_every_directory'),
    ]

    operations = [
        migrations.AddField(
            model_name='setting',
            name='card_name_and_label',
            field=models.BooleanField(
                default=False,
                help_text="A card shows an entry's label as its title, with the full name smaller underneath, when both exist and differ. Off: the label replaces a name over 30 characters.",
            ),
        ),
    ]
