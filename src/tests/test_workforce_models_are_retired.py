"""The SQL workforce tree is gone, with the library it was built on.

Before Neo4j, professions and people were a SQL tree (workforce.NetworkNode /
NetworkEdge, on django-postgresql-dag). The graph replaced it: API v2 reads
conventions, payment methods and third-party payers from Neo4j, and on every
backend the tree was empty and no user, facility or organization pointed into
it (counted 2026-12-18). The workforce app stays installed, as migration
history only: accounts and facility migrations depend on it.
"""

import importlib.util
from types import SimpleNamespace

import pytest
from django.apps import apps


def test_the_dag_library_is_not_installed():
    assert importlib.util.find_spec("django_postgresql_dag") is None


@pytest.mark.parametrize(
    "model", ["accounts.User", "facility.Facility", "facility.Organization"]
)
def test_nothing_points_into_the_tree(model):
    fields = {f.name for f in apps.get_model(model)._meta.get_fields()}
    assert "node" not in fields


def test_the_workforce_app_holds_no_model():
    assert list(apps.get_app_config("workforce").get_models()) == []


def test_a_signed_in_member_is_registered_not_staff_by_the_old_tree(monkeypatch):
    import access.utils

    roles = {name: name for name in ("superuser", "administrator", "staff", "registered", "anonymous")}
    monkeypatch.setattr(access.utils, "get_role_objs", lambda: roles)
    user = SimpleNamespace(is_superuser=False, is_authenticated=True, is_anonymous=False, is_active=True)
    assert access.utils.get_role(SimpleNamespace(user=user)) == "registered"
