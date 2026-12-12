"""Types for cloning an entry between deployments."""
from pydantic import BaseModel, Field


class PeerInstanceOut(BaseModel):
    name: str
    display_name: str
    origin: str


class PeerIn(BaseModel):
    """One row of the peer list the console pushes."""
    name: str
    display_name: str
    origin: str
    outbound: bool
    inbound: bool


class PeerRecord(PeerIn):
    active: bool


class PeersApplied(BaseModel):
    created: list[str]
    updated: list[str]
    retired: list[str]


class ExportTokenRequest(BaseModel):
    target_origin: str
    entry_uids: list[str] | None = None
    #: One of the source site's directories; the site's own when absent.
    directory: str | None = None


class ExportTokenResponse(BaseModel):
    token: str
    expires_in: int
    directory: str
    source_origin: str
    #: The source's own organization Entry uid.
    #
    #: Travels in the response rather than only inside the token, because the
    #: token is opaque to the target by design — it is signed with the source's
    #: derived key, which the target does not have and must not need. Without
    #: this the target cannot recognise a MEMBER_OF edge pointing at the source
    #: organization, so it cannot remap it to its own, and a cloned entry
    #: arrives belonging to no organization: present in the API, absent from
    #: every listing that filters on membership.
    org_entry: str | None = None


class CloneMatch(BaseModel):
    kind: str                 # "exact" | "warn"
    reason: str               # rpps | ban_id | address | name | slug | name_gender
    local_uid: str
    local: dict
    incoming: dict
    differing_fields: list[str] = Field(default_factory=list)


class ObjectPlan(BaseModel):
    matches: list[CloneMatch] = Field(default_factory=list)
    default_resolution: str = "create"   # reuse | create
    auto: bool = True
    local_uid: str | None = None


class Blocker(BaseModel):
    reason: str
    detail: str
    local_slug: str | None = None


class EntryPreflight(BaseModel):
    source_uid: str
    name: str
    effector: ObjectPlan
    facility: ObjectPlan
    blockers: list[Blocker] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    auto_clonable: bool = False


class PreflightRequest(BaseModel):
    instance: str
    token: str
    entry_uids: list[str]


class Resolution(BaseModel):
    source_uid: str
    effector: str = "create"          # reuse | create
    effector_local_uid: str | None = None
    facility: str = "create"          # reuse | create
    facility_local_uid: str | None = None
    facility_slug_override: str | None = None


class ExecuteRequest(BaseModel):
    instance: str
    token: str
    resolutions: list[Resolution]
    #: One of this site's directories, the one cloned into; the site's own when absent.
    directory: str | None = None
    #: The source's organization Entry uid, from the export-token response.
    #: See ExportTokenResponse.org_entry for why it cannot come from the token.
    source_org_entry: str | None = None


class CloneResult(BaseModel):
    source_uid: str
    status: str                       # created | failed | skipped
    entry_uid: str | None = None
    entry_slug: str | None = None
    effector_uid: str | None = None
    facility_uid: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class ExecuteResponse(BaseModel):
    results: list[CloneResult]


class DirectorySnapshot(BaseModel):
    """What decides a directory's lists, by keys every server shares."""
    #: Need slugs (LISTS_NEED), sorted.
    lists_needs: list[str] = Field(default_factory=list)
    #: EffectorType name_fr (OFFERS_EFFECTOR_TYPE), sorted.
    offered_types: list[str] = Field(default_factory=list)
    list_owner_entry: bool = True
    minimum_role: str = "anonymous"
    quality_box: str = "off"
    #: The facet selectors its list offers (directory/facet_selectors.py), in the vocabulary's order.
    facet_selectors: list[str] = Field(default_factory=list)


class SettingDifference(BaseModel):
    key: str
    source: list[str] | bool | str
    here: list[str] | bool | str
    #: What the source names that does not exist here: skipped when applied.
    missing_here: list[str] = Field(default_factory=list)
    applied_by_default: bool


class DirectorySettingsApply(BaseModel):
    instance: str
    token: str
    directory: str | None = None
    keys: list[str]


class DirectorySettingsApplied(BaseModel):
    applied: list[str]
    warnings: list[str] = Field(default_factory=list)
