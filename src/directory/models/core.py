from django.db import models
import time
from urllib.parse import urlparse
from django.contrib.sites.models import Site
from django.contrib.sites.requests import RequestSite
from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from the_big_username_blacklist import validate
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from accounts.models import GrammaticalGender
from facility.models import Organization
from directory.models.api import Timestamp, Endpoint
from django.contrib.sites.shortcuts import get_current_site
from django.core.cache import cache
from access.models import Role
import logging

logger=logging.getLogger(__name__)

def sync_set_timestamp(endpoint_name: str, site):
    # timestamp unit: millisecond
    timestamp = int(time.time_ns()/1000000)
    try:
        endpoint=Endpoint.objects.get(name=endpoint_name)
    except Endpoint.DoesNotExist as e:
        logger.error(e)
        return
    ts, _ = Timestamp.objects.get_or_create(endpoint=endpoint,site=site)
    ts.timestamp=timestamp
    ts.save()

def sync_clear_all_cache():
    endpoints = set()
    for ts in Timestamp.objects.all():
        endpoints.add(ts.endpoint.name)
    for endpoint in endpoints:
        sync_clear_cache(endpoint)
    sync_clear_effector_type_labels_cache()


def effector_type_labels_cache_key(language: str) -> str:
    """Labels belong to the whole backend: one cached answer per language."""
    return f"v2:effector-type-labels:{language}"


def sync_clear_effector_type_labels_cache():
    cache.delete_many([effector_type_labels_cache_key(language) for language in Label.Languages.values])

def sync_clear_cache(endpoint: str, key: str|None=None, site=None):
    sites: list[Site|RequestSite] = []
    if site:
        sites.append(site)
    else:
        for org in Organization.objects.select_related('site').filter(active=True).exclude(site__isnull=True).all():
            site = org.site
            if site:
                sites.append(site)
    if not sites:
        return
    for site in sites:
        cache_keys = [key or f"{endpoint}:{site.domain}"]
        dir_names = list(
            Directory.objects.filter(site=site).values_list("name", flat=True)
        )
        for r in Role.objects.all():
            cache_keys.append(f"{endpoint}:{site.domain}:{r.name}")
            # Directory-scoped variants, e.g. v2:entries:example.org:my-dir:staff
            for dn in dir_names:
                cache_keys.append(f"{endpoint}:{site.domain}:{dn}:{r.name}")
        logger.debug(f"{cache_keys}")
        for cache_key in cache_keys:
            logger.debug(f"Processing {cache_key} ...")
            deleted = cache.delete(cache_key)
            if (deleted):
                logger.warning(f"\n*** cache {cache_key} {deleted=} ***\n")
        sync_set_timestamp(endpoint, site)

def validate_slug(value):
    if not validate(value):
        raise ValidationError(
            _('%(value)s is not allowed'),
            params={'value': value},
        )


class Slug(models.Model):
    slug = models.SlugField(
        db_index=True,
        validators=[validate_slug]    
    )
    site = models.ForeignKey(
        Site,
        on_delete=models.CASCADE,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
    )

    def __str__(self):
        return "Slug %s %s %s" % (self.pk, self.slug, self.site.domain)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['slug', 'site'],
                name='unique_directory_slug_per_site'
            ),
            models.UniqueConstraint(
                fields=['slug', 'site', 'user'],
                name='unique_directory_slug_per_site_per_user'
            )
        ]


class RejectSlug(models.Model):
    """ slugs that must not be allowed
    In addition to the_big_username_blacklist, we must reject these slugs
    which are used for routes in the SvelteKit frontend
    """
    slug = models.SlugField(
        db_index=True,
        unique=True,    
    )

    def __str__(self):
        return "RejectSlug %s %s" % (self.pk, self.slug)


class EntrySlug(models.Model):
    """A slug an entry no longer carries, and the entry it belonged to.

    An entry's slug names its occupation (dupont-jean-mg-69), so changing the
    occupation gives it a new one. The old slug has been shared, so it is kept
    here and /e/<old slug> redirects to the entry's current slug. The slug
    generator skips these, so a former slug never leads to another entry.
    Also a record of who changed an entry's slug, and when.
    """

    slug = models.CharField(max_length=255, unique=True)
    entry_uid = models.CharField(max_length=64, db_index=True, help_text="uid of the Entry node")
    replaced_at = models.DateTimeField(auto_now_add=True)
    replaced_by = models.CharField(max_length=64, blank=True, help_text="uid of the User who changed it")

    class Meta:
        ordering = ["-replaced_at"]

    def __str__(self):
        return f"{self.slug} -> {self.entry_uid}"


class Directory(models.Model):
    """A directory grouping assets."""

    uid = models.UUIDField(
        null=True,
        blank=True,
        help_text= "uuid of corresponding neo4j Directory node"
    )
    name = models.CharField(
        max_length=255,
        unique=True
    )
    display_name = models.CharField(
        max_length=255,
        unique=True
    )
    presentation = models.TextField()
    slug = models.SlugField(
        max_length=255,
        blank=True,
        null=True,
        unique=True,
    )
    site = models.ForeignKey(
        Site,
        on_delete=models.CASCADE,
        related_name="directories",
    )
    postal_codes = ArrayField(
        models.CharField(
            max_length=5
        ),
        blank=True,
        null=True,
        help_text=(
            "limit address search results to postal codes starting with these "
            "strings")
    )
    department_default = models.BooleanField(
        default=False,
        help_text="Whether to use the department of the organization as default in the facility creation form.")
    commune_default = models.BooleanField(
        default=False,
        help_text="Whether to use the commune of the organization as default in the facility creation form.")

    def __str__(self):
        return f"Directory {self.name}"

    class Meta:
        verbose_name_plural = "Directories"


class AssetFacility(models.Model):
    asset = models.ForeignKey(
        "directory.Asset",
        on_delete=models.CASCADE,
    )
    facility = models.ForeignKey(
        "facility.Facility",
        on_delete=models.CASCADE,
    )
    directory = models.ManyToManyField(
        "directory.Directory",
        blank=True,
    )

    class Meta:
        managed = True
        db_table = 'asset_facility'
        constraints = [
            models.UniqueConstraint(fields=["asset", "facility"], name="unique_asset_facility"),
        ]


class Asset(models.Model):
    """An Asset can link an account, an addressbook contact (through a Facility)
    and a node in the neo4j graph (EffectorType, MESH or other categories of entities)."""

    facility = models.ManyToManyField(
        "facility.Facility",
        through = "directory.AssetFacility"  
    )
    neomodel_uid = models.UUIDField(
        null=True,
        blank=True,
    )
    name = models.CharField(
        max_length=255,
    )

    def __str__(self):
        return f"Asset {self.pk} {self.neomodel_uid}"


class InputField(models.Model):
    directory = models.OneToOneField(
        "directory.Directory",
        on_delete=models.CASCADE,
    )
    category = models.BooleanField(null=True)
    commune = models.BooleanField(null=True)
    department = models.BooleanField(null=True)
    facility = models.BooleanField(null=True)
    geocoder = models.BooleanField(null=True)
    organization = models.BooleanField(null=True)
    search = models.BooleanField(null=True)
    situation = models.BooleanField(null=True)
    tag = models.BooleanField(null=True)

    def __str__(self):
        return (
            f"InputField {self.directory.name} {self.geocoder=} "
            f"{self.situation=} {self.commune=} {self.category=} "
            f"{self.facility} {self.search=}"
        )


class Setting(models.Model):
    ALPHABETICAL = "AB"
    INVERSE_FREQUENCY = "IF"
    SORT_CATEGORY_CHOICES = [
        (ALPHABETICAL, "alphabetical"),
        (INVERSE_FREQUENCY, "inverse_frequency"),
    ]
    directory = models.OneToOneField(
        "directory.Directory",
        on_delete=models.CASCADE,
    )
    sort_category = models.CharField(
        max_length=2,
        choices=SORT_CATEGORY_CHOICES,
        default=ALPHABETICAL,
    )
    display_facility_organization = models.BooleanField(
        null=True,
        help_text="Display facilities which belong (True) or don't belong (False) to the organization or all facilities (null)."
    )
    display_association = models.BooleanField(
        default=False,
        help_text="Display association page."
    )
    LINK = "link"
    ADDRESS = "address"
    CARD_ADDRESS_CHOICES = [
        (LINK, "link"),
        (ADDRESS, "address"),
    ]
    card_address = models.CharField(
        max_length=7,
        choices=CARD_ADDRESS_CHOICES,
        default=LINK,
        help_text="What a card in the directory listing shows of the entry's place: a link to its facility or its full address."
    )
    list_navigation = models.BooleanField(
        default=False,
        help_text="Display navigation links (OSM, Google Maps) on the full address of a card."
    )
    card_name_and_label = models.BooleanField(
        default=False,
        help_text="A card shows an entry's label as its title, with the full name smaller underneath, when both exist and differ. Off: the label replaces a name over 30 characters."
    )
    type_slug = models.BooleanField(
        default=False,
        help_text="Use effector type slug in addressbook URL."
    )
    path = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text="URL path of the directory.",
    )
    def __str__(self):
        return (
            f'Setting sort_category: {self.get_sort_category_display()}, {self.display_facility_organization=}'  # type: ignore[attr-defined]
        )


class Label(models.Model):

    class GrammaticalNumber(models.TextChoices):
        SINGULAR = 'S', _('Singular')
        PLURAL = 'P', _('Plural')

    class Languages(models.TextChoices):
        ENGLISH = 'en', _('English')
        FRENCH = 'fr', _('French')

    class TermType(models.TextChoices):
        NAME = 'name', _('Name')
        LABEL = 'label', _('Label')
        SYNONYM = 'synonym', _('Synonym')
        OFFICER = 'officer', _('Officer category')

    label = models.CharField(max_length=255)
    uid = models.UUIDField(
        help_text="uid of neo4j EffectorType node"
    )
    gender = models.ManyToManyField(
        'accounts.GrammaticalGender',
        related_name='labels',
    )
    grammatical_number = models.CharField(
        max_length=1,
        choices=GrammaticalNumber.choices,
        blank=True,
    )
    language = models.CharField(
        max_length=2,
        choices=Languages.choices,
        default=Languages.ENGLISH,
    )
    term_type = models.CharField(
        max_length=7,
        choices=TermType.choices,
        default=TermType.NAME,
    )

    def __str__(self):
        return self.label

    def natural_key(self):
        return (self.label, self.language)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        sync_clear_effector_type_labels_cache()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["label", "uid", "grammatical_number", "language", "term_type"],
                name="unique_label_uid_number_language_term_type"
            )
        ]

    @staticmethod
    def get_label(uid: str, gender_code: str, number: str, language: str, term_type: str = "name") -> str|None:
        try:
            gender = GrammaticalGender.objects.get(code=gender_code)
        except GrammaticalGender.DoesNotExist:
            return
        try:
            label = Label.objects.get(
                uid=uid,
                gender=gender,
                grammatical_number=number,
                language=language,
                term_type=term_type,
            )
            return label.label
        except Label.DoesNotExist as e:
            logger.debug(f'{e} for {uid=}, {gender=}, {number=}, {language=}, {term_type=}')
            return

    @staticmethod
    async def async_get_label(uid: str, gender_code: str, number: str, language: str, term_type: str = "name") -> str|None:
        try:
            gender = await GrammaticalGender.objects.aget(code=gender_code)
        except GrammaticalGender.DoesNotExist:
            return
        try:
            label = await Label.objects.aget(
                uid=uid,
                gender=gender,
                grammatical_number=number,
                language=language,
                term_type=term_type,
            )
            return label.label
        except Label.DoesNotExist as e:
            logger.debug(f'{e} for {uid=}, {gender=}, {number=}, {language=}, {term_type=}')
            return

def validate_peer_origin(value):
    """A peer must be an https origin: scheme and host, nothing else.

    Scheme, because the export carries practitioners' phone numbers and emails
    between servers and plain http would put them on the wire in clear. Host
    only, because the clone code appends its own paths — an origin carrying a
    path, a query or credentials would produce URLs nobody wrote and nobody can
    predict, and this row is the one place an operator points the server at an
    arbitrary address.
    """
    parsed = urlparse(value or "")
    if parsed.scheme != "https":
        raise ValidationError(
            _('%(value)s must start with https://'), params={'value': value}
        )
    if not parsed.hostname:
        raise ValidationError(
            _('%(value)s has no host'), params={'value': value}
        )
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValidationError(
            _('%(value)s must be an origin only, with no path or query'),
            params={'value': value},
        )
    if parsed.username or parsed.password:
        raise ValidationError(
            _('%(value)s must not carry credentials'), params={'value': value}
        )


class PeerInstance(models.Model):
    """Another deployment of this app that entries may be cloned to or from.

    dev, staging and production are separate deployments with their own Postgres
    and Neo4j, so cloning an entry between them crosses a network boundary and
    the target has to be told where the source lives. Nothing else in the
    project knows that: `Organization.active` and `Site` describe *this* stack
    only, and a directory is a tenant within it, not a sibling server.

    A model rather than a setting because `inbound` is a security control that
    has to be usable in a hurry: production must be able to refuse staging by
    flipping a row in the admin, not by editing an env var and redeploying.
    """

    name = models.SlugField(
        max_length=64,
        unique=True,
        help_text="Short stable identifier, e.g. 'santelyon3-prod'.",
    )
    display_name = models.CharField(
        max_length=255,
        help_text="What the superuser sees in the instance picker.",
    )
    origin = models.URLField(
        unique=True,
        validators=[validate_peer_origin],
        help_text="https origin only, e.g. 'https://santelyon3.fr'.",
    )
    active = models.BooleanField(
        default=True,
        help_text="Unset to retire a peer without deleting its row.",
    )
    outbound = models.BooleanField(
        default=True,
        help_text="May this instance read entries FROM that one.",
    )
    inbound = models.BooleanField(
        default=True,
        help_text="May that instance read entries FROM this one.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_name"]
        verbose_name = "Peer instance"

    def __str__(self):
        return "%s (%s)" % (self.display_name, self.origin)

    def clean(self):
        validate_peer_origin(self.origin)
