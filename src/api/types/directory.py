from typing import Literal

from pydantic import BaseModel, Field

# The roles of directory.models Directory.minimum_role, least first.
MinimumRole = Literal["anonymous", "staff", "administrator", "superuser"]

# Who sees « À corriger sur cette fiche » on an entry page (directory.models Directory.quality_box):
# nobody, superusers, administrators and up, or the entry's owner or creator and up.
QualityBox = Literal["off", "superuser", "administrator", "owner"]

# What a card in the list shows of an entry's place (directory.models Setting.card_address).
CardAddress = Literal["link", "address"]

# The selectors over who an entry is for and who may contact it (directory/facet_selectors.py).
FacetSelector = Literal["age", "access", "care_levels", "audiences", "free", "anonymous"]


class DirectoryInputField(BaseModel):
    """Which selectors the directory offers; null: not decided."""
    category: bool | None
    commune: bool | None
    department: bool | None
    facility: bool | None
    geocoder: bool | None
    organization: bool | None
    search: bool | None
    situation: bool | None
    tag: bool | None


class DirectorySetting(BaseModel):
    sort_category_display: str
    display_facility_organization: bool | None
    display_association: bool
    card_address: CardAddress
    list_navigation: bool
    card_name_and_label: bool
    type_slug: bool
    path: str


class Directory(BaseModel):
    """A directory as every page reads it (GET /directory), the site's own or a sibling."""
    name: str
    display_name: str
    # What its page calls it (directory/title.py); null: the page uses display_name.
    title: str | None = None
    presentation: str
    slug: str | None
    postal_codes: list[str] | None
    inputField: DirectoryInputField | None
    setting: DirectorySetting | None
    department_default: bool
    commune_default: bool
    # The facet selectors its list offers; none until someone enables them.
    facet_selectors: list[FacetSelector] = []


class AvailableDirectory(BaseModel):
    name: str
    display_name: str


class DirectoryOwner(BaseModel):
    uid: str
    label: str | None = None


class OfferedEffectorType(BaseModel):
    uid: str
    label: str | None = None


class DirectorySettings(BaseModel):
    """A directory as the "Annuaires" page shows it (Neo4j node)."""
    uid: str
    name: str
    display_name: str | None = None
    title: str | None = None
    owner: DirectoryOwner | None = None
    list_owner_entry: bool = True
    # Empty: every type is offered (directory/offered_types.py).
    effector_types: list[OfferedEffectorType] = []
    # The site's own directory: always public, so it takes no minimum role.
    main: bool = False
    # The least role that may list it when reached as a sibling (?directory=).
    minimum_role: MinimumRole = "anonymous"
    # Off until someone turns it on.
    quality_box: QualityBox = "off"
    # How its cards show an entry's place, and whether the full address carries map buttons.
    card_address: CardAddress = "link"
    list_navigation: bool = False
    # Whether a card titles an entry with its label and shows the full name under it, or only swaps a long name for its label.
    card_name_and_label: bool = False
    # The facet selectors its list offers; none until someone enables them.
    facet_selectors: list[FacetSelector] = []


class DirectorySettingsUpdate(BaseModel):
    """Only the fields sent are changed."""
    list_owner_entry: bool | None = None
    minimum_role: MinimumRole | None = None
    quality_box: QualityBox | None = None
    card_address: CardAddress | None = None
    list_navigation: bool | None = None
    card_name_and_label: bool | None = None
    # The whole list, in any order: an empty one turns them all off.
    facet_selectors: list[FacetSelector] | None = None
    # Sent blank or null: removed.
    title: str | None = Field(default=None, max_length=120)


class OfferedEffectorTypePost(BaseModel):
    effector_type: str
