"""How every Redis client of the backend authenticates.

Redis refuses connections from other containers while it has no password and
protected mode is on, so each client needs the same host, port, db and password.
They are built in one place, backend.redis_connection, so that a password set
in REDIS_PASSWORD reaches the cache, Celery and every pub/sub client alike.
"""
from backend.redis_connection import redis_kwargs, redis_url


def test_a_url_without_a_password_carries_no_credentials():
    assert redis_url("redis", "6379", "0", "") == "redis://redis:6379/0"


def test_a_url_with_a_password_carries_it_as_the_default_users_password():
    assert redis_url("redis", "6379", "0", "s3cret") == "redis://:s3cret@redis:6379/0"


def test_a_password_with_reserved_characters_is_percent_encoded_in_the_url():
    assert redis_url("redis", "6379", "0", "p@ss/w:rd") == "redis://:p%40ss%2Fw%3Ard@redis:6379/0"


def test_client_arguments_carry_the_password():
    assert redis_kwargs("redis", "6379", "2", "s3cret") == {
        "host": "redis",
        "port": 6379,
        "db": 2,
        "password": "s3cret",
    }


def test_client_arguments_send_no_password_when_none_is_set():
    assert redis_kwargs("redis", "6379", "0", "")["password"] is None
