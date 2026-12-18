"""A card shows the address where it used to, the day the setting is introduced.

Until `Setting.card_address` the list showed the full address on a CPTS site and
a link to the facility everywhere else, the choice being made on the
organization's category. The setting replaces that rule, so the migration that
adds it carries the rule over once: every directory of a CPTS site starts on
the address, every other on the link. Without it, deploying would turn the
address off on the sites that have it.

Each directory is judged by its site's own organization, a sibling directory
included: its cards were drawn under the same category.
"""
import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

# Facility is pinned too: left out, the state holds only the facility migrations
# directory 0035 depends on, an Organization from before columns the table has.
FACILITY = ("facility", "0037_remove_facility_node_remove_organization_node")
BEFORE = [("directory", "0035_neo4j_triggers_without_properties_by_key"), FACILITY]
AFTER = [("directory", "0036_setting_card_address"), FACILITY]


def migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


@pytest.fixture
def before_the_migration(transactional_db):
    apps = migrate(BEFORE)
    yield apps
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


def directory_of(apps, domain, category=None, *, active=True, name=None):
    """A directory with its setting, on a site whose organization has `category`."""
    Site = apps.get_model("sites", "Site")
    Category = apps.get_model("facility", "Category")
    Organization = apps.get_model("facility", "Organization")
    Directory = apps.get_model("directory", "Directory")
    Setting = apps.get_model("directory", "Setting")

    site, _ = Site.objects.get_or_create(domain=domain, defaults={"name": domain})
    if category:
        chosen, _ = Category.objects.get_or_create(
            name=category, defaults={"formatted_name": category, "definition": "", "slug": category}
        )
        Organization.objects.create(name=f"Org {domain}", site=site, category=chosen, active=active)
    directory = Directory.objects.create(
        name=name or f"dir-{domain}", display_name=name or f"dir-{domain}", presentation="", site=site
    )
    Setting.objects.create(directory=directory, list_navigation=True)
    return directory.name


def card_address(apps, name):
    return apps.get_model("directory", "Setting").objects.get(directory__name=name).card_address


def test_a_cpts_sites_directory_keeps_its_address(before_the_migration):
    name = directory_of(before_the_migration, "cpts.test", "cpts")

    assert card_address(migrate(AFTER), name) == "address"


def test_a_cpts_sites_sibling_directory_keeps_its_address_too(before_the_migration):
    own = directory_of(before_the_migration, "cpts.test", "cpts")
    sibling = directory_of(before_the_migration, "cpts.test", name="sante-mentale")

    apps = migrate(AFTER)

    assert (card_address(apps, own), card_address(apps, sibling)) == ("address", "address")


def test_any_other_category_starts_on_the_link(before_the_migration):
    name = directory_of(before_the_migration, "msp.test", "msp")

    assert card_address(migrate(AFTER), name) == "link"


def test_a_site_with_no_organization_starts_on_the_link(before_the_migration):
    name = directory_of(before_the_migration, "bare.test")

    assert card_address(migrate(AFTER), name) == "link"


def test_an_inactive_organization_does_not_count(before_the_migration):
    name = directory_of(before_the_migration, "old.test", "cpts", active=False)

    assert card_address(migrate(AFTER), name) == "link"


def test_the_map_buttons_setting_is_left_as_it_was(before_the_migration):
    name = directory_of(before_the_migration, "cpts.test", "cpts")

    apps = migrate(AFTER)

    assert apps.get_model("directory", "Setting").objects.get(directory__name=name).list_navigation is True
