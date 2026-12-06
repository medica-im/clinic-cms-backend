"""Every directory gets the Setting row it was missing.

A directory made by hand could have none, and its cards then followed another
directory's setting. The row is guaranteed from now on (directory/creation.py);
this gives the directories already there theirs, with the value their cards
were drawn with: the address on a CPTS site, the link elsewhere. Rows that
exist are left as they are.
"""
from django.db import migrations


def give_every_directory_a_setting(apps, schema_editor):
    Directory = apps.get_model("directory", "Directory")
    Setting = apps.get_model("directory", "Setting")
    Organization = apps.get_model("facility", "Organization")
    for directory in Directory.objects.filter(setting__isnull=True):
        on_cpts = Organization.objects.filter(site=directory.site, active=True, category__name="cpts").exists()
        Setting.objects.create(directory=directory, card_address="address" if on_cpts else "link")


class Migration(migrations.Migration):

    dependencies = [
        ("directory", "0036_setting_card_address"),
        ("facility", "0036_organization_invitation_resend_after_days"),
    ]

    operations = [
        migrations.RunPython(give_every_directory_a_setting, migrations.RunPython.noop),
    ]
