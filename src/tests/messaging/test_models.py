"""What the database itself refuses, whatever the code in front of it does."""

import pytest
from django.db import IntegrityError

pytestmark = pytest.mark.django_db(transaction=True)


def test_a_message_with_no_way_to_answer_is_refused():
    from messaging.models import Message

    with pytest.raises(IntegrityError):
        Message.objects.create(inbox_uid="i1", org_uid="org", body="Bonjour")


def test_a_message_with_a_phone_only_is_kept():
    from messaging.models import Message

    message = Message.objects.create(inbox_uid="i1", org_uid="org", body="Bonjour", sender_phone="+33612345678")

    assert (message.status, message.links, message.deleted_at) == ("new", [], None)
