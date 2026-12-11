"""How a message says where it came from and who wrote it, in French.

The same wording as the app's own screens (messages/fr.json, ROLE.*), for the
notification email, which has no access to them.
"""

_ROLES = {
    "registered": "Utilisateur enregistré",
    "staff": "Équipier",
    "administrator": "Administrateur",
    "superuser": "Super-utilisateur",
}
UNVERIFIED = "identité non vérifiée"


def origin_label(kind: str, origin: dict[str, str]) -> str:
    if kind == "entry":
        parts = (origin.get(key) for key in ("effector", "type", "facility"))
        return "Fiche annuaire : " + " · ".join(p for p in parts if p)
    if kind == "user":
        return "Message direct"
    return f"Page Contact de {origin.get('site', '')}"


def author_label(*, user_uid: str | None, role: str | None, name: str | None) -> str:
    """A signed-in sender is named by their account and role; a signed-out one is
    only who they say they are."""
    name = name or "Sans nom"
    if user_uid is None:
        return f"{name} · {UNVERIFIED}"
    return f"{name} · {_ROLES.get(role or '', 'Compte vérifié')}"
