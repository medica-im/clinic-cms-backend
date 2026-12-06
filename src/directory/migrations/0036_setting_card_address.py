"""What a card shows of the entry's place becomes a setting of the directory.

It used to follow the organization's category: the full address on a CPTS site,
a link to the facility elsewhere. Every directory of a CPTS site therefore
starts on the address, every other on the link, so that no list changes the day
this is deployed.
"""
from django.db import migrations, models


def keep_the_address_on_cpts_sites(apps, schema_editor):
    Setting = apps.get_model("directory", "Setting")
    Setting.objects.filter(
        directory__site__organization__active=True,
        directory__site__organization__category__name="cpts",
    ).update(card_address="address")


class Migration(migrations.Migration):

    dependencies = [
        ('directory', '0035_neo4j_triggers_without_properties_by_key'),
        ('facility', '0036_organization_invitation_resend_after_days'),
    ]

    operations = [
        migrations.AddField(
            model_name='setting',
            name='card_address',
            field=models.CharField(
                choices=[('link', 'link'), ('address', 'address')],
                default='link',
                help_text="What a card in the directory listing shows of the entry's place: a link to its facility or its full address.",
                max_length=7,
            ),
        ),
        migrations.AlterField(
            model_name='setting',
            name='list_navigation',
            field=models.BooleanField(
                default=False,
                help_text='Display navigation links (OSM, Google Maps) on the full address of a card.',
            ),
        ),
        migrations.RunPython(keep_the_address_on_cpts_sites, migrations.RunPython.noop),
    ]
