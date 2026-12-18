"""Every directory has a Setting row, the day this is deployed.

A directory made by hand may have none, and a missing row used to make its cards
follow another directory's setting (the mental health directory of Lyon 3 drew
the main directory's addresses). The row is now guaranteed, so the migration
that guarantees it for the directories already there gives them the value they
were drawn with: the address on a CPTS site, the link elsewhere. A row that
exists is left as it is.
"""
import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

FACILITY = ("facility", "0037_remove_facility_node_remove_organization_node")
BEFORE = [("directory", "0036_setting_card_address"), FACILITY]
AFTER = [("directory", "0037_setting_for_every_directory"), FACILITY]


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


def directory_of(apps, domain, category=None, *, name=None, card_address=None):
    """A directory on a site whose organization has `category`; with a setting row only when `card_address` is given."""
    Site = apps.get_model("sites", "Site")
    Category = apps.get_model("facility", "Category")
    Organization = apps.get_model("facility", "Organization")
    Directory = apps.get_model("directory", "Directory")
    Setting = apps.get_model("directory", "Setting")

    site, _ = Site.objects.get_or_create(domain=domain, defaults={"name": domain})
    if category and not Organization.objects.filter(site=site).exists():
        chosen, _ = Category.objects.get_or_create(
            name=category, defaults={"formatted_name": category, "definition": "", "slug": category}
        )
        Organization.objects.create(name=f"Org {domain}", site=site, category=chosen, active=True)
    directory = Directory.objects.create(
        name=name or f"dir-{domain}", display_name=name or f"dir-{domain}", presentation="", site=site
    )
    if card_address:
        Setting.objects.create(directory=directory, card_address=card_address, list_navigation=True)
    return directory.name


def setting(apps, name):
    return apps.get_model("directory", "Setting").objects.get(directory__name=name)


def test_a_cpts_directory_without_a_row_gets_one_on_the_address(before_the_migration):
    name = directory_of(before_the_migration, "cpts.test", "cpts")

    assert setting(migrate(AFTER), name).card_address == "address"


def test_a_cpts_sibling_without_a_row_gets_one_on_the_address(before_the_migration):
    directory_of(before_the_migration, "cpts.test", "cpts", card_address="address")
    sibling = directory_of(before_the_migration, "cpts.test", name="sante-mentale")

    assert setting(migrate(AFTER), sibling).card_address == "address"


def test_any_other_site_gets_the_link(before_the_migration):
    name = directory_of(before_the_migration, "msp.test", "msp")

    assert setting(migrate(AFTER), name).card_address == "link"


def test_a_site_with_no_organization_gets_the_link(before_the_migration):
    name = directory_of(before_the_migration, "bare.test")

    assert setting(migrate(AFTER), name).card_address == "link"


def test_a_row_that_exists_is_left_as_it_is(before_the_migration):
    name = directory_of(before_the_migration, "cpts.test", "cpts", card_address="link")

    row = setting(migrate(AFTER), name)

    assert (row.card_address, row.list_navigation) == ("link", True)


def test_the_new_row_has_the_other_defaults(before_the_migration):
    name = directory_of(before_the_migration, "cpts.test", "cpts")

    row = setting(migrate(AFTER), name)

    assert (row.sort_category, row.display_association, row.list_navigation, row.type_slug, row.path) == (
        "AB", False, False, False, "")
