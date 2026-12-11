"""A test never reaches the real database, whatever subset of the suite runs.

pytest-django builds its test database only for tests that declare one, by a
django_db marker or a database fixture in their signature. The autouse `roles`
fixture gives every test a database without declaring it, so a run in which
no test declared one built none and stayed on the real database
(tests/conftest.py now declares it for them).

This test declares nothing on purpose, and proves something only when run
alone: one declaring test anywhere in a session switches the whole session to
the test database.
"""


def test_an_undeclared_test_runs_on_the_test_database():
    from django.db import connection

    assert connection.settings_dict["NAME"].startswith("test_")


def test_a_test_asking_for_db_keeps_the_rollback_that_undoes_it(db):
    from django.db import connection

    assert connection.in_atomic_block
