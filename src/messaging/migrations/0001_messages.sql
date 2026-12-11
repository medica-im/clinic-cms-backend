-- inbox_uid and org_entry_uid are Neo4j uids: no foreign key leaves this package.
CREATE TABLE messaging_messages (
    uid uuid PRIMARY KEY,
    inbox_uid text NOT NULL,
    org_entry_uid text NOT NULL,
    sender_user_uid text,
    sender_email text,
    sender_phone text,
    body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 5000),
    links jsonb NOT NULL DEFAULT '[]',
    status text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'read', 'answered', 'archived')),
    quarantine_reason text,
    ip_hash text,
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CONSTRAINT messaging_messages_answerable CHECK (sender_email IS NOT NULL OR sender_phone IS NOT NULL)
);

CREATE INDEX messaging_messages_inbox ON messaging_messages (inbox_uid, created_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX messaging_messages_created_at ON messaging_messages (created_at);

CREATE TABLE messaging_blocked_senders (
    id bigserial PRIMARY KEY,
    inbox_uid text NOT NULL,
    email text,
    ip_hash text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (email IS NOT NULL OR ip_hash IS NOT NULL)
);

CREATE INDEX messaging_blocked_senders_inbox ON messaging_blocked_senders (inbox_uid);

CREATE TABLE messaging_url_blocklist (
    kind text NOT NULL CHECK (kind IN ('host', 'url')),
    value text NOT NULL,
    source text NOT NULL,
    synced_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, value, source)
);

CREATE TABLE messaging_disposable_domains (
    domain text PRIMARY KEY,
    synced_at timestamptz NOT NULL DEFAULT now()
);
