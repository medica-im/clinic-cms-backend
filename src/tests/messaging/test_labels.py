"""How a message says where it came from and who wrote it, in a notification.

A signed-in sender is named by their account and their role on the site. A
signed-out sender's name is only what they typed: anyone can type « Dr Marie
Durand », so it always says so.
"""

import pytest

from messaging.labels import author_label, origin_label

pytestmark = pytest.mark.no_db


@pytest.mark.parametrize(
    "kind, origin, label",
    [
        ("site", {"site": "msp.example"}, "Page Contact de msp.example"),
        (
            "entry",
            {"site": "msp.example", "effector": "Marie Durand", "type": "Médecin généraliste", "facility": "MSP de Vedène"},
            "Fiche annuaire : Marie Durand · Médecin généraliste · MSP de Vedène",
        ),
        ("user", {"site": "msp.example"}, "Message direct"),
    ],
)
def test_the_origin_names_the_form_it_came_through(kind, origin, label):
    assert origin_label(kind, origin) == label


@pytest.mark.parametrize(
    "role, label",
    [
        ("registered", "Marie Durand · Utilisateur enregistré"),
        ("staff", "Marie Durand · Équipier"),
        ("administrator", "Marie Durand · Administrateur"),
        ("superuser", "Marie Durand · Super-utilisateur"),
        (None, "Marie Durand · Compte vérifié"),
    ],
)
def test_a_signed_in_sender_is_named_with_their_role(role, label):
    assert author_label(user_uid="u1", role=role, name="Marie Durand") == label


def test_a_signed_out_sender_is_marked_unverified():
    assert author_label(user_uid=None, role=None, name="Marie Durand") == "Marie Durand · identité non vérifiée"
