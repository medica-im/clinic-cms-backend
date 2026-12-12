"""Messages and the lists that judge them.

inbox_uid and org_uid are Neo4j uids: no foreign key leaves this app.
"""
import uuid

from django.db import models
from django.db.models import Q


class Message(models.Model):
    class Status(models.TextChoices):
        NEW = "new"
        READ = "read"
        ANSWERED = "answered"
        ARCHIVED = "archived"

    uid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inbox_uid = models.CharField(max_length=64, db_index=True)
    org_uid = models.CharField(max_length=64)
    # Where the message was sent from, as it was when it was sent: an entry can be
    # renamed or deleted, and the message must still say where it came from.
    # {site} for every kind; an entry adds {effector, type, facility}.
    origin_kind = models.CharField(max_length=8, default="site")
    origin = models.JSONField(default=dict)
    sender_user_uid = models.CharField(max_length=64, null=True, blank=True)
    # The sender's role on the site at the time; null for someone signed out.
    sender_role = models.CharField(max_length=16, null=True, blank=True)
    # The account's name, or what a signed-out sender typed.
    sender_name = models.CharField(max_length=100, null=True, blank=True)
    sender_email = models.CharField(max_length=254, null=True, blank=True)
    sender_phone = models.CharField(max_length=32, null=True, blank=True)
    body = models.TextField()
    # [{url, host, host_ascii, flagged}]
    links = models.JSONField(default=list)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEW)
    quarantine_reason = models.CharField(max_length=32, null=True, blank=True)
    # The sender's address under a monthly key (messaging.intake.ip_hash), never the address.
    ip_hash = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    # What the sender sees, WhatsApp-like: reached a recipient (listed or emailed), first opened.
    delivered_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    # The sender's own copy: deleted by them, apart from deleted_at, which is the recipient's.
    sender_deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(sender_email__isnull=False) | Q(sender_phone__isnull=False) | Q(sender_user_uid__isnull=False),
                name="messaging_message_answerable",
            ),
        ]
        indexes = [
            models.Index(
                fields=["inbox_uid", "-created_at"],
                condition=Q(deleted_at__isnull=True),
                name="messaging_message_inbox",
            ),
        ]


class MessageSeen(models.Model):
    """A reader who opened a message, and when. The first of them is the message's read time."""

    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="seen")
    user_uid = models.CharField(max_length=64)
    seen_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["message", "user_uid"], name="messaging_seen_once_per_reader"),
        ]


class BlockedSender(models.Model):
    inbox_uid = models.CharField(max_length=64, db_index=True)
    email = models.CharField(max_length=254, null=True, blank=True)
    ip_hash = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class UrlBlocklistEntry(models.Model):
    class Kind(models.TextChoices):
        HOST = "host"
        URL = "url"

    kind = models.CharField(max_length=4, choices=Kind.choices)
    value = models.TextField()
    source = models.CharField(max_length=32)
    synced_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["kind", "value", "source"], name="messaging_blocklist_entry_unique"),
        ]
        indexes = [models.Index(fields=["kind", "value"], name="messaging_blocklist_lookup")]


class DisposableDomain(models.Model):
    domain = models.CharField(max_length=253, primary_key=True)
    synced_at = models.DateTimeField(auto_now_add=True)
