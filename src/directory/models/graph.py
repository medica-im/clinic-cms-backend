import logging
from uuid import uuid4
from neomodel.contrib import spatial_properties as neomodel_spatial
from neomodel import (
    config,
    StructuredNode,
    ArrayProperty,
    BooleanProperty,
    StringProperty,
    IntegerProperty,
    DateTimeFormatProperty,
    DateTimeProperty,
    UniqueIdProperty,
    RelationshipTo,
    RelationshipFrom,
    Relationship,
    StructuredRel,
    ZeroOrMore,
    ZeroOrOne,
    OneOrMore,
    One,
    EmailProperty,
)
from access.roles import ROLES
from django.utils.translation import get_language

logger=logging.getLogger(__name__)

class PaymentMethod(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    label_fr = StringProperty()
    label_en = StringProperty()
    definition_fr = StringProperty()
    definition_en = StringProperty()


class ThirdPartyPayer(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    label_fr = StringProperty()
    label_en = StringProperty()
    definition_fr = StringProperty()
    definition_en = StringProperty()


class Convention(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    label = StringProperty()
    definition = StringProperty()


class Need(StructuredNode):
    uid = UniqueIdProperty()
    #: The key the console and entry-level MANAGES use: a uid differs per Neo4j server.
    slug = StringProperty()
    name_fr = StringProperty(unique_index=True)
    name_en = StringProperty(unique_index=True)
    definition_fr = StringProperty()
    definition_en = StringProperty()
    need = RelationshipTo('Need', 'PART_OF')


class EffectorType(StructuredNode):
    uid = UniqueIdProperty()
    label_fr = StringProperty(unique_index=True)
    label_en = StringProperty(unique_index=True)
    name_fr = StringProperty(unique_index=True)
    name_en = StringProperty(unique_index=True)
    slug_en = StringProperty(unique_index=True)
    slug_fr = StringProperty(unique_index=True)
    synonyms_fr = ArrayProperty(base_property=StringProperty())
    synonyms_en = ArrayProperty(base_property=StringProperty())
    definition_fr = StringProperty()
    definition_en = StringProperty()
    unique_ID = StringProperty(unique_index=True)
    # The MeSH concept's names; any type with a MeSH id has them, not only HCW.
    concept_en = StringProperty(unique_index=True)
    concept_fr = StringProperty(unique_index=True)
    # False: a category that only groups other types; entries never have it.
    # Absent on older nodes, which entries may have: read as true.
    assignable = BooleanProperty(default=True)
    # What its entries do; api.types.effector_type.Nature says what each means.
    nature = StringProperty(choices={n: n for n in ("profession", "service", "activity")})
    schema_org = StringProperty()
    immaterial = BooleanProperty(default=False)
    # The kind of place a profession is practised in ("cabinet médical"); a
    # type without one takes its nearest ancestor's (directory.facility_slug.slug_base).
    facility_noun_fr = StringProperty()
    need = RelationshipTo('Need', 'MANAGES')
    situation = RelationshipTo('Situation', 'MANAGES')
    effector_type = RelationshipTo(
        'EffectorType',
        'IS_A'
    )
    tag_category = RelationshipTo(
        'TagCategory',
        'HAS_TAG_CATEGORY'
    )


class HCW(EffectorType):
    hcw = RelationshipTo('HCW', 'IS_A')


class RPPS(HCW):
    pass


class MESH(StructuredNode):
    uid = UniqueIdProperty()
    label_fr = StringProperty(unique_index=True)
    label_en = StringProperty(unique_index=True)
    definition_en = StringProperty()
    definition_fr = StringProperty()
    concept_en = StringProperty(unique_index=True)
    concept_fr = StringProperty(unique_index=True)
    unique_ID = StringProperty(unique_index=True)
    is_a = RelationshipTo('MESH', 'IS_A')
    need = RelationshipTo('Need', 'MANAGES')
    situation = RelationshipTo('Situation', 'MANAGES')


class Situation(StructuredNode):
    uid = UniqueIdProperty()
    #: The key the console and entry-level MANAGES use: a uid differs per Neo4j server.
    slug = StringProperty()
    name_en = StringProperty(unique_index=True)
    name_fr = StringProperty(unique_index=True)
    definition_en = StringProperty()
    definition_fr = StringProperty()
    ICD_11 = ArrayProperty(StringProperty())
    synonyms_fr = ArrayProperty(base_property=StringProperty())
    synonyms_en = ArrayProperty(base_property=StringProperty())
    impacts_need = RelationshipTo('Need', 'IMPACTS')
    situation = RelationshipTo('Situation', 'PART_OF')


class OrganizationType(StructuredNode):
    uid = UniqueIdProperty()
    label_en = StringProperty(unique_index=True)
    label_fr = StringProperty(unique_index=True)
    name_en = StringProperty(unique_index=True)
    name_fr = StringProperty(unique_index=True)
    synonyms_fr = ArrayProperty(base_property=StringProperty())
    synonyms_en = ArrayProperty(base_property=StringProperty())
    organization_type = RelationshipTo(
        'OrganizationType',
        'PART_OF'
    )


class Website(StructuredNode):
    uid = UniqueIdProperty()
    url = StringProperty(unique_index=True)


class Organization(StructuredNode):
    uid = UniqueIdProperty()
    label_en = StringProperty()
    label_fr = StringProperty()
    name_en = StringProperty(unique_index=True)
    name_fr = StringProperty(unique_index=True)
    type = RelationshipTo(
        'OrganizationType',
        'IS_A'
    )
    organization = RelationshipTo(
        'Organization',
        'PART_OF'
    )
    commune = RelationshipTo(
        'Commune',
        'LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY',
        cardinality=One
    )
    website = RelationshipTo(
        'Website',
        'OFFICIAL_WEBSITE'
    )
    division = RelationshipTo(
        'Effector',
        'HAS_DIVISION'
    )


class EffectorFacility(StructuredRel):
    """
    Location relationship between an Effector and a Facility. Includes relevant
    directory.
    """
    #TODO switch uid to UniqueIdProperty() when we upgrade neo4j to version 5
    uid = StringProperty(default=uuid4)
    directories = ArrayProperty(base_property=StringProperty())
    thirdPartyPayment = ArrayProperty(base_property=StringProperty())
    active = BooleanProperty(
        index=True,
        default=True
    )
    carteVitale = BooleanProperty(
        index=True,
        default=None
    )


class Effector(StructuredNode):
    uid = UniqueIdProperty()
    label_en = StringProperty()
    label_fr = StringProperty()
    name_en = StringProperty()
    name_fr = StringProperty()
    slug_en = StringProperty()
    slug_fr = StringProperty()
    type = RelationshipTo('EffectorType', 'IS_A')
    organization = RelationshipTo('Organization', 'MEMBER_OF')
    facility = RelationshipTo(
        "Facility",
        "LOCATION",
        model = EffectorFacility
    )
    effector = RelationshipTo('Effector', 'PART_OF')
    #commune = RelationshipTo(
    #    'Commune',
    #    'LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY'
    #)
    updatedAt = IntegerProperty(default=0)
    createdAt = IntegerProperty(default=0)
    creator = RelationshipTo('access.neomodels.User', 'CREATED_BY')
    owner = RelationshipTo('access.neomodels.User', 'OWNED_BY')
    gender = StringProperty(
        choices=(("F","Feminine"), ("M","Masculine"),("N", "Neutral"))
    )
    creator_directory = StringProperty()

    @property
    def serialize(self):
        #language = get_language()
        #label=getattr(self, f'label_{language}', None)
        #name=getattr(self, f'name_{language}', None)
        return {
            'label': 'label',
            'name': 'name'
        }

    @property
    def types(self):
        language = get_language()
        logger.debug(f"{language=}")
        _types = []
        try:
            types_array = self.type.all()
        except Exception as e:
            logger.error(
                "\n**********************************************************\n"
                f"* {self.label_fr=} {e=} *\n"
                "**********************************************************\n")
            return []
        for _type in types_array:
            name=getattr(_type, f'concept_{language}', None)
            if not name:
                name=getattr(_type, f'name_{language}', None)
            if not name:
                name=getattr(_type, f'label_{language}', None)
            uid=getattr(_type, 'uid', None)
            _dict = {"name": name, "uid": uid}
            _types.append(_dict)
        logger.debug(f"{_types=}")
        return _types

    @property
    def communes(self):
        language = get_language()
        _communes = []
        for _facility in self.facility.all():
            try:
                _commune = _facility.commune[0]
            except:
                continue
            name=getattr(_commune, f'name_{language}', None)
            uid=getattr(_commune, 'uid', None)
            _dict = {"name": name, "uid": uid}
            _communes.append(_dict)
        return _communes


class CareHome(Effector):
    regular_permanent_bed = IntegerProperty(default=0)
    regular_temporary_bed = IntegerProperty(default=0)
    alzheimer_permanent_bed = IntegerProperty(
        default=0,
        help_text="Unité Alzheimer (unité de vie Alzheimer)",
    )
    alzheimer_temporary_bed = IntegerProperty(default=0)
    uvpha_permanent_bed = IntegerProperty(
        default=0,
        help_text="Unité de vie pour personnes handicapées âgées",
    )
    uhr_permanent_bed = IntegerProperty(
        default=0,
        help_text="Unité d’hébergement renforcée",
    )
    day_care = IntegerProperty(
        default=0,
        help_text="Accueil de jour",
    )
    usld_permanent_bed = IntegerProperty(
        default=0,
        help_text="Unité de soins de longue durée"
    )


class HealthWorker(Effector):
    rpps = IntegerProperty()
    spoken_languages = ArrayProperty(base_property=StringProperty())


class AdministrativeTerritorialEntityOfFrance(StructuredNode):
    uid = UniqueIdProperty()
    name_en = StringProperty(unique_index=False)
    name_fr = StringProperty(unique_index=False)
    slug_en = StringProperty(unique_index=False)
    slug_fr = StringProperty(unique_index=False)
    wikidata = StringProperty(unique_index=True)


class Commune(AdministrativeTerritorialEntityOfFrance):
    department = RelationshipTo(
        'DepartmentOfFrance',
        'LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY'
    )


class DepartmentOfFrance(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    code = StringProperty(unique_index=True)
    slug = StringProperty(unique_index=True)
    wikidata = StringProperty(unique_index=True)
    region = RelationshipTo(
        'RegionOfFrance',
        'LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY'
    )
    public_holiday_zone = RelationshipTo(
        'PublicHolidayZone',
        'PART_OF'
    )


class RegionOfFrance(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    code = StringProperty(unique_index=True)
    slug = StringProperty(unique_index=True)
    country = RelationshipTo(
        'Country',
        'LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY'
    )


class Country(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    code = StringProperty(unique_index=True)
    slug = StringProperty(unique_index=True)


class MunicipalArrondissement(AdministrativeTerritorialEntityOfFrance):
    commune = RelationshipTo('Commune', 'PART_OF')


class Facility(StructuredNode):
    uid = UniqueIdProperty()
    organization = RelationshipTo('Organization', 'PART_OF')
    organizations = RelationshipTo('Entry', 'PART_OF')
    commune = RelationshipTo(
        'Commune',
        'LOCATED_IN_THE_ADMINISTRATIVE_TERRITORIAL_ENTITY',
        # A building stands in one commune — see the async twin in agraph.py.
        cardinality=One
    )
    updated = IntegerProperty(default=0)
    createdAt = IntegerProperty()
    creator = RelationshipTo('access.neomodels.User', 'CREATED_BY')
    name = StringProperty()
    label = StringProperty()
    slug = StringProperty()
    location = neomodel_spatial.PointProperty(crs='wgs-84')
    entries = RelationshipFrom(
        'Entry',
        "HAS_FACILITY"
    )
    zoom = IntegerProperty(default=18)
    building = StringProperty()
    street = StringProperty()
    geographical_complement = StringProperty()
    zip = StringProperty()
    tooltip_permanent = BooleanProperty()
    tooltip_text = StringProperty()
    DIRECTIONS = {'top': 'Top', 'bottom': 'Bottom', 'left': 'Left', 'right': 'Right'}
    tooltip_direction = StringProperty(choices=DIRECTIONS)
    ban_id = StringProperty()
    ban_banId = StringProperty()
    #: The SIRET of the establishment this facility is; see directory/siret_rule.py.
    siret = StringProperty()


class Entry(StructuredNode):
    uid = UniqueIdProperty()
    slug = StringProperty(unique_index=True)
    active = BooleanProperty(
        index=True,
        default=True
    )
    deactivation_datetime = DateTimeFormatProperty(format="%Y-%m-%dT%H:%M:%S.%fZ")
    deactivation_reason = StringProperty()
    updatedAt = IntegerProperty(default=0)
    createdAt = IntegerProperty()
    owner = RelationshipTo('access.neomodels.User', 'OWNED_BY')
    creator = RelationshipTo('access.neomodels.User', 'CREATED_BY')
    redeemEmail = EmailProperty()
    effector = RelationshipTo('Effector', 'HAS_EFFECTOR')
    facility = RelationshipTo('Facility', 'HAS_FACILITY')
    effector_type = RelationshipTo('EffectorType', 'HAS_EFFECTOR_TYPE')
    organizations = RelationshipTo('Organization', 'MEMBER_OF')
    memberships = RelationshipTo('Entry', 'MEMBER_OF')
    carte_vitale = BooleanProperty(
        index=True,
        default=None
    )
    payment = ArrayProperty(base_property=StringProperty())
    third_party_payer = ArrayProperty(base_property=StringProperty())
    convention = StringProperty()
    access = StringProperty(default='anonymous')
    #: The SIREN of the legal unit this entry is (a porteur's); see directory/siret_rule.py.
    siren = StringProperty()
    #: The name and legal form (INSEE catégorie juridique) the company register holds for that SIREN.
    legal_name = StringProperty()
    legal_form = StringProperty()
    #: What the service offers, for whom and on what terms, in the site's language.
    description = StringProperty()
    #: Who the entry is for and how to reach it; null is unknown. See directory/facets.py.
    age_min = IntegerProperty()
    age_max = IntegerProperty()
    care_levels = ArrayProperty(base_property=StringProperty())
    who_can_contact = StringProperty()
    access_modes = ArrayProperty(base_property=StringProperty())
    audiences = ArrayProperty(base_property=StringProperty())
    offers = ArrayProperty(base_property=StringProperty())
    free = BooleanProperty()
    anonymous_care = BooleanProperty()
    appointments = RelationshipTo(
        'Appointment',
        'HAS_APPOINTMENT',
        cardinality=ZeroOrMore
    )
    tags = RelationshipFrom(
        'Tag',
        'TAGS'
    )


class Directory(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    entries = RelationshipTo('Entry', 'HAS_ENTRY')
    owner = RelationshipTo('Entry', 'OWNED_BY')
    # Whether the owner (the organization's entry) shows in this directory's
    # lists. Absent on older nodes: queries read coalesce(..., true).
    list_owner_entry = BooleanProperty(default=True)
    # The least role that may list this directory's entries when a site
    # reaches it as a sibling (GET /entries?directory=); lesser callers get a
    # 403. A site's own directory is always public. Absent on older nodes:
    # queries read coalesce(..., 'anonymous').
    minimum_role = StringProperty(
        default="anonymous",
        choices={r: r for r in ("anonymous", "staff", "administrator", "superuser")},
    )

    # Who sees « À corriger sur cette fiche » on an entry page in edit mode:
    # nobody (off), superusers, administrators and up, or the entry's owner or
    # creator and up. Absent on older nodes: queries read coalesce(..., 'off').
    quality_box = StringProperty(
        default="off",
        choices={r: r for r in ("off", "superuser", "administrator", "owner")},
    )


class Appointment(StructuredNode):
    uid = UniqueIdProperty()
    url = StringProperty()
    phone = StringProperty()
    entry = RelationshipFrom(
        'Entry',
        'HAS_APPOINTMENT',
        cardinality=One
    )



class Office(Appointment):
    pass


class HouseCall(Appointment):
    pass


class TagCategory(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    label = StringProperty(unique_index=True)
    labelShort = StringProperty()
    definition = StringProperty()
    synonyms = ArrayProperty(base_property=StringProperty())
    effector_type = RelationshipFrom(
        'EffectorType',
        'HAS_TAG_CATEGORY'
    )
    tags = RelationshipFrom(
        'Tag',
        'IS_A'
    )


class Tag(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    label = StringProperty()
    labelShort = StringProperty()
    definition = StringProperty()
    synonyms = ArrayProperty(base_property=StringProperty())
    tag_category = RelationshipTo(
        'TagCategory',
        'IS_A'
    )
    entry = RelationshipTo(
        'Entry',
        'TAGS'
    )


class PublicHolidayZone(StructuredNode):
    uid = UniqueIdProperty()
    name = StringProperty(unique_index=True)
    label = StringProperty(unique_index=True)
    departments = RelationshipFrom(
        'DepartmentOfFrance',
        'PART_OF'
    )