"""Messages sent to an inbox: a site's contact page, an entry, a user.

Not a Django app. Its Postgres tables come from messaging/migrations/*.sql,
applied by `python -m messaging.migrate`, and it reaches Postgres through
psycopg, so it outlives Django when Django goes.
"""
