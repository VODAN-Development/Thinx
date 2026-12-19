"""Generate RDF from approved Thinx mappings.

No network access or database writes.
"""

import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
# Ali begin: Optional ETL imports: vocabulary file path and cached lookup
from functools import lru_cache
from pathlib import Path
# Ali end: Optional ETL imports
# Ali begin: Extra field imports: Excel time cells and an exact-heading hash for the node IRI
import hashlib
from datetime import time
# Ali end: Extra field imports

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD, DCTERMS, FOAF
# Ali begin: CDM value list imports: reading sh:in lists of the pinned CDM shapes
from rdflib.collection import Collection
from rdflib.namespace import SH
# Ali end: CDM value list imports

from data_protection import encrypt_value, stable_id

from thinx_semantic_profile import (
    HDS, THINX, PROV, SCHEMA, DCAT,
)


SUPPORTED_TARGETS = {
    "TraffickingEvent.date",
    "Location.name",
    "Agent.name",
    "Agent.alias",
    "Agent.id",
    "Interviewee.id",
    "Ransom.amount",
    "Attribute.type",
}

# Ali begin: Optional ETL targets: extra mapping targets, location categories and vocabulary lookup
OPTIONAL_TARGETS = {
    "TraffickingEvent.case_id",
    "Location.level",
    "Location.transit_point",
    "Location.interview_place",
    "Location.birth_place",
    "Location.nationality",
    "Agent.role",
    "Agent.contact_tool",
    "Ransom.currency",
    "Ransom.payment_method",
}

SUPPORTED_TARGETS = SUPPORTED_TARGETS | OPTIONAL_TARGETS

# Location targets that become CDM location assertions besides the incident location
LOCATION_CATEGORY_TARGETS = {
    "Location.transit_point": HDS.transitLocation,
    "Location.birth_place": HDS.birthPlace,
    "Location.nationality": HDS.nationalityCountry,
}

# Thinx location levels mapped onto the CDM's hds:locationPrecision values
CDM_PRECISION = {
    "country": "Country",
    "region": "Region",
    "city": "Settlement",
    "site": "Exact site",
}

VOCABULARY_FILE = Path(__file__).with_name("dt3_on_top_vocab_reference.json")


def vocabulary_key(text):
    return re.sub(r"[\s_]+", "-", text.strip().casefold())


@lru_cache(maxsize=None)
def vocabulary_lookup(scheme_prefix):
    """Codes and labels of one on-top vocabulary scheme, keyed for loose matching."""
    entries = json.loads(
        VOCABULARY_FILE.read_text(encoding="utf-8-sig")
    )["entries"]

    lookup = {}

    for entry in entries:
        if entry["scheme"].startswith(scheme_prefix):
            lookup[vocabulary_key(entry["code"])] = entry["code"]
            lookup[vocabulary_key(entry["label"])] = entry["code"]

    return lookup


def vocabulary_code(scheme_prefix, value):
    return vocabulary_lookup(scheme_prefix).get(
        vocabulary_key(text_value(value))
    )
# Ali end: Optional ETL targets

# Ali begin: Coercion flag targets: yes/no columns that each stand for one CDM incident characteristic
from dt2_schema_draft import COERCION_FLAG_FIELDS

COERCION_FLAG_TARGETS = {
    f"Attribute.{field}": label
    for field, label in COERCION_FLAG_FIELDS.items()
}

SUPPORTED_TARGETS = SUPPORTED_TARGETS | set(COERCION_FLAG_TARGETS)

FLAG_YES = {"yes", "y", "true", "1"}
FLAG_NO = {"no", "n", "false", "0", "unknown"}
# Ali end: Coercion flag targets

# Ali begin: CDM field targets: coding-sheet headings that map onto HDS CDM fields and values
CDM_FIELD_TARGETS = {
    "TraffickingEvent.reported_at",
    "Agent.nationality",
    "TraffickingEvent.interview_mode",
    "TraffickingEvent.informant_type",
    "TraffickingEvent.victim_age",
}

SUPPORTED_TARGETS = SUPPORTED_TARGETS | CDM_FIELD_TARGETS

# Interview mode code or wording -> CDM hds:sourceType value
SOURCE_TYPES = {
    "face-to-face": "Personal meeting",
    "in-person": "Personal meeting",
    "personal-meeting": "Personal meeting",
    "phone": "Phone conversation",
    "phone-call": "Phone conversation",
    "telephone": "Phone conversation",
    "phone-conversation": "Phone conversation",
    "whatsapp": "WhatsApp",
    "other": "Other",
}

# Interviewee type code -> CDM hds:basisOfKnowledge value; the other types have none
BASIS_OF_KNOWLEDGE = {
    "participant": "Personal experience",
    "victim": "Personal experience",
    "witness": "Direct observation",
}

# Interviewee type codes of the victim: only their age is written as the victim group's age range
VICTIM_TYPES = {"participant", "victim"}

# Highest age of each CDM hds:ageRange band
AGE_BANDS = (
    (4, "Under 5"),
    (11, "5-11"),
    (17, "12-17"),
    (24, "18-24"),
    (39, "25-39"),
    (59, "40-59"),
    (150, "60 and over"),
)
# Ali end: CDM field targets


def missing(value):
    return value is None or (
        isinstance(value, str) and not value.strip()
    )


def text_value(value):
    if isinstance(value, bool) or not isinstance(
        value, (str, int, float)
    ):
        raise ValueError("Unsupported source value type.")

    return str(value)


def protected_literal(value):
    text = text_value(value)

    if text.startswith("enc:v1:"):
        raise ValueError("Unexpected pre-encrypted source value.")

    return Literal(encrypt_value(text), datatype=XSD.string)


def resource_base(value):
    parsed = urlsplit(value)

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or any(c.isspace() for c in value)
    ):
        raise ValueError("Invalid resource base URI.")

    return value.rstrip("/") + "/"


def parse_date(value):
    """Preserve available precision without inventing dates."""

    if isinstance(value, datetime):
        return Literal(value, datatype=XSD.dateTime), "day"

    if isinstance(value, date):
        return Literal(value, datatype=XSD.date), "day"

    text = text_value(value).strip()

    try:
        if re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T"
            r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
            r"(?:\.[0-9]+)?"
            r"(?:Z|[+-][0-9]{2}:[0-9]{2})?",
            text,
        ):
            datetime.fromisoformat(
                text[:-1] + "+00:00"
                if text.endswith("Z")
                else text
            )
            return Literal(text, datatype=XSD.dateTime), "day"

        if re.fullmatch(r"[0-9]{4}", text):
            date(int(text), 1, 1)
            return Literal(text, datatype=XSD.gYear), "year"

        if re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
            date.fromisoformat(text + "-01")
            return Literal(text, datatype=XSD.gYearMonth), "month"

        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            date.fromisoformat(text)
            return Literal(text, datatype=XSD.date), "day"

    except ValueError:
        pass

    return None, None


# Ali begin: Optional ETL fields: RDF for the optional mapping targets of one row
def add_optional_fields(
    graph, row, *, index, event, event_key, base, dataset_scope, warnings
):
    """Add the optional targets of one row; unmatched values are kept encrypted and flagged."""

    def warn(concept, message):
        warnings.append({"row": index, "concept": concept, "message": message})

    def coded(predicate, raw_predicate, subject, scheme, value, concept):
        ### Known list entry: code literal. Otherwise: encrypted raw value plus a review warning.
        code = vocabulary_code(scheme, value)

        if code is None:
            graph.add((subject, raw_predicate, protected_literal(value)))
            warn(concept, "Unknown vocabulary value requires review.")
        else:
            graph.add((subject, predicate, Literal(code)))

        return code

    ### Case number: encrypted, kept to trace the incident back to its source row
    case = row.get("TraffickingEvent.case_id")

    if not missing(case):
        graph.add((event, THINX.caseNumber, protected_literal(case)))

    ### Level of the incident location, as the CDM's location precision
    level = row.get("Location.level")

    if not missing(level):
        code = vocabulary_code("Location level", level)
        precision = CDM_PRECISION.get(code) or next(
            (
                label for label in CDM_PRECISION.values()
                if vocabulary_key(label) == vocabulary_key(text_value(level))
            ),
            None,
        )

        if missing(row.get("Location.name")):
            warn("location_level", "Location level without an incident location.")
        elif precision is None:
            warn("location_level", "Unknown vocabulary value requires review.")
        else:
            assertion = URIRef(
                base + "location-assertion/"
                + stable_id("location-assertion", event_key)
            )
            ### Plain literal: the CDM's sh:in list holds untyped strings
            graph.add((assertion, HDS.locationPrecision, Literal(precision)))

    ### Interviewee node, recomputed the same way as in generate_rdf
    interviewee = None
    participant = row.get("Interviewee.id")

    if not missing(participant):
        interviewee = URIRef(
            base + "interviewee/"
            + stable_id(
                "interviewee",
                json.dumps([dataset_scope, text_value(participant)]),
            )
        )

    ### Transit point, birth place and nationality as CDM location assertions
    for target, category in LOCATION_CATEGORY_TARGETS.items():
        value = row.get(target)

        if missing(value):
            continue

        place_name = text_value(value)
        location = URIRef(
            base + "location/" + stable_id("location", place_name)
        )
        assertion = URIRef(
            base + "location-assertion/"
            + stable_id("location-assertion", json.dumps([event_key, target]))
        )

        graph.add((location, RDF.type, DCTERMS.Location))
        graph.add((location, RDFS.label, Literal(place_name)))
        graph.add((assertion, RDF.type, HDS.LocationAssertion))
        graph.add((assertion, RDFS.label, Literal(place_name)))
        graph.add((assertion, HDS.locationType, category))
        graph.add((
            assertion, HDS.standardisedLocation,
            Literal(str(location), datatype=XSD.string),
        ))
        graph.add((assertion, HDS.associatedEventOrStage, event))

        if category == HDS.transitLocation:
            graph.add((event, HDS.hasLocation, assertion))
        elif interviewee is not None:
            ### Birth place and nationality describe the interviewee, not the incident
            graph.add((assertion, HDS.associatedWith, interviewee))

    ### Interview place: opaque dataset-scoped IRI, the name itself encrypted
    interview_place = row.get("Location.interview_place")

    if not missing(interview_place):
        place = URIRef(
            base + "place/"
            + stable_id(
                "place",
                json.dumps([dataset_scope, text_value(interview_place)]),
            )
        )
        graph.add((event, THINX.interviewPlace, place))
        graph.add((
            place, THINX.interviewLocation,
            protected_literal(interview_place),
        ))

    ### Actor role and the trafficker's communication tool
    actors = list(graph.objects(event, HDS.involves))
    role = row.get("Agent.role")

    if not missing(role):
        if not actors:
            warn("actor_role", "Actor role without a trafficker.")
        else:
            for actor in actors:
                coded(
                    HDS.actorType, THINX.actorRoleRaw, actor,
                    "Actor type", role, "actor_role",
                )

    tool = row.get("Agent.contact_tool")

    if not missing(tool):
        coded(
            THINX.communicationTool, THINX.communicationToolRaw, event,
            "Communication tool", tool, "communication_tool",
        )

    ### Ransom currency and payment method, on the same ransom node as the amount
    currency = row.get("Ransom.currency")
    method = row.get("Ransom.payment_method")

    if missing(currency) and missing(method):
        return

    ransom = URIRef(base + "ransom/" + stable_id("ransom", event_key))
    graph.add((ransom, RDF.type, THINX.Ransom))
    graph.add((event, THINX.ransom, ransom))

    if not missing(currency):
        text = text_value(currency).strip()

        if re.fullmatch(r"[A-Za-z]{3}", text):
            graph.add((
                ransom, THINX.currency,
                Literal(text.upper(), datatype=XSD.string),
            ))
        else:
            graph.add((ransom, THINX.currencyRaw, protected_literal(currency)))
            warn("ransom_currency", "Currency is not a three-letter code and requires review.")

    if not missing(method):
        coded(
            THINX.paymentMethod, THINX.paymentMethodRaw, ransom,
            "Payment method", method, "payment_method",
        )
# Ali end: Optional ETL fields


# Ali begin: Coercion flags: a yes in a flag column links the event to that CDM incident characteristic
# Lower-case yes/no text of a flag cell; Excel booleans and 0/1 numbers included
def flag_answer(value):
    if isinstance(value, bool):
        return "true" if value else "false"

    if isinstance(value, (int, float)) and value in (0, 1):
        return str(int(value))

    return text_value(value).strip().casefold()


# Values the pinned CDM shapes allow for one property (its sh:in lists)
def cdm_allowed_values(shapes, path):
    values = set()

    for rule in shapes.subjects(SH.path, path):
        for head in shapes.objects(rule, SH["in"]):
            values |= {str(v) for v in Collection(shapes, head)}

    return values


# A CDM value that must be in the pinned shapes' list; a different CDM version stops the run
def cdm_value(allowed, path, value):
    if value not in allowed.get(path, ()):
        raise ValueError(f"Not a value of the pinned CDM: {value}")

    return Literal(value)


# The CDM's own characteristic term, or a node holding an allowed hds:characteristic value
def characteristic_node(graph, label, *, base, vocabulary, allowed):
    if label in vocabulary:
        return URIRef(vocabulary[label])

    node = URIRef(
        base + "incident-characteristic/"
        + vocabulary_key(label)
    )
    graph.add((node, RDF.type, HDS.IncidentCharacteristic))
    graph.add((node, RDFS.label, Literal(label, lang="en")))
    graph.add((node, HDS.characteristic, cdm_value(allowed, HDS.characteristic, label)))
    return node


# One CDM incident characteristic per flag answered yes; other answers than yes/no only warn
def add_coercion_flags(graph, row, *, index, event, base, vocabulary, allowed, warnings):
    for target, label in COERCION_FLAG_TARGETS.items():
        value = row.get(target)

        if missing(value):
            continue

        answer = flag_answer(value)

        if answer in FLAG_YES:
            graph.add((
                event,
                HDS.incidentCharacteristic,
                characteristic_node(
                    graph, label,
                    base=base, vocabulary=vocabulary, allowed=allowed,
                ),
            ))
        elif answer not in FLAG_NO:
            ### The cell value is not echoed: it may hold free text
            warnings.append({
                "row": index,
                "concept": "incident_characteristic",
                "message": f"{label} flag must be yes or no; value ignored.",
            })
# Ali end: Coercion flags


# Ali begin: CDM fields: reported date, trafficker nationality, interview mode and place, interviewee type and age
# Age in whole years from a number or a text such as '25' or '25 years'
def age_years(value):
    if isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else None

    match = re.fullmatch(
        r"\s*([0-9]{1,3})\s*(?:years?|yrs?|y)?\s*",
        text_value(value),
        flags=re.IGNORECASE,
    )
    return int(match.group(1)) if match else None


# CDM fields of one row; values outside the CDM lists only warn
def add_cdm_fields(
    graph, row, *, index, event, event_key, base, dataset_scope, allowed, warnings
):
    def warn(concept, message):
        warnings.append({"row": index, "concept": concept, "message": message})

    interviewee = None
    participant = row.get("Interviewee.id")

    if not missing(participant):
        interviewee = URIRef(
            base + "interviewee/"
            + stable_id(
                "interviewee",
                json.dumps([dataset_scope, text_value(participant)]),
            )
        )

    ### Reported date: hds:reportedAt takes a full date only
    reported = row.get("TraffickingEvent.reported_at")

    if not missing(reported):
        literal, precision = parse_date(reported)

        if literal is None or precision != "day":
            warn("reported_at", "Reported date is not a full date; left out.")
        else:
            graph.add((event, HDS.reportedAt, literal))

    ### Trafficker nationality: nationalityCountry assertion of each trafficker of the row
    nationality = row.get("Agent.nationality")

    if not missing(nationality):
        traffickers = [
            actor for actor in graph.objects(event, HDS.involves)
            if (actor, RDF.type, THINX.Trafficker) in graph
        ]

        if not traffickers:
            warn("trafficker_nationality", "Trafficker nationality without a trafficker.")
        else:
            place_name = text_value(nationality)
            location = URIRef(base + "location/" + stable_id("location", place_name))
            assertion = URIRef(
                base + "location-assertion/"
                + stable_id(
                    "location-assertion",
                    json.dumps([event_key, "Agent.nationality"]),
                )
            )
            graph.add((location, RDF.type, DCTERMS.Location))
            graph.add((location, RDFS.label, Literal(place_name)))
            graph.add((assertion, RDF.type, HDS.LocationAssertion))
            graph.add((assertion, RDFS.label, Literal(place_name)))
            graph.add((assertion, HDS.locationType, HDS.nationalityCountry))
            graph.add((
                assertion, HDS.standardisedLocation,
                Literal(str(location), datatype=XSD.string),
            ))
            graph.add((assertion, HDS.associatedEventOrStage, event))

            for actor in traffickers:
                graph.add((assertion, HDS.associatedWith, actor))

    ### Interview place: CDM informationObtainedLocation pointing at the opaque place IRI, no plain name
    interview_place = row.get("Location.interview_place")

    if not missing(interview_place):
        place = URIRef(
            base + "place/"
            + stable_id(
                "place",
                json.dumps([dataset_scope, text_value(interview_place)]),
            )
        )
        assertion = URIRef(
            base + "location-assertion/"
            + stable_id(
                "location-assertion",
                json.dumps([event_key, "Location.interview_place"]),
            )
        )
        graph.add((assertion, RDF.type, HDS.LocationAssertion))
        graph.add((assertion, HDS.locationType, HDS.informationObtainedLocation))
        graph.add((
            assertion, HDS.standardisedLocation,
            Literal(str(place), datatype=XSD.string),
        ))
        graph.add((assertion, HDS.associatedEventOrStage, event))

        if interviewee is not None:
            graph.add((assertion, HDS.associatedWith, interviewee))

    ### Interview mode: hds:InformationSource of the incident
    mode = row.get("TraffickingEvent.interview_mode")

    if not missing(mode):
        source_type = SOURCE_TYPES.get(
            vocabulary_code("Interview mode", mode)
            or vocabulary_key(text_value(mode))
        )

        if source_type is None:
            warn("interview_mode", "Unknown vocabulary value requires review.")
        else:
            source = URIRef(
                base + "information-source/"
                + stable_id("information-source", event_key)
            )
            graph.add((source, RDF.type, HDS.InformationSource))
            graph.add((source, HDS.sourceType, cdm_value(allowed, HDS.sourceType, source_type)))
            graph.add((event, HDS.informationSource, source))

    ### Interviewee type: hds:basisOfKnowledge of the interviewee as the incident's information source
    kind = row.get("TraffickingEvent.informant_type")

    if not missing(kind):
        code = vocabulary_code("Interviewee type", kind)
        basis = BASIS_OF_KNOWLEDGE.get(code)

        if code is None:
            warn("interviewee_type", "Unknown vocabulary value requires review.")
        elif interviewee is None:
            warn("interviewee_type", "Interviewee type without an interviewee number.")
        elif basis is not None:
            graph.add((interviewee, RDF.type, HDS.Person))
            graph.add((
                interviewee, HDS.basisOfKnowledge,
                cdm_value(allowed, HDS.basisOfKnowledge, basis),
            ))
            graph.add((event, HDS.hasInformationSource, interviewee))

    ### Age: CDM age band of the incident's victim group, only when the interviewee is the victim
    age = row.get("TraffickingEvent.victim_age")

    if not missing(age):
        years = age_years(age)
        code = None if missing(kind) else vocabulary_code("Interviewee type", kind)

        if years is None or years > AGE_BANDS[-1][0]:
            warn("age", "Age is not a number of years; left out.")
        elif code not in VICTIM_TYPES:
            ### Experts, resource persons and witnesses give no victim age; an unknown type already warns
            if missing(kind):
                warn("age", "Age left out: without an interviewee type it may not be the victim's age.")
        else:
            band = next(label for top, label in AGE_BANDS if years <= top)
            group = URIRef(
                base + "victim-group/"
                + stable_id("victim-group", event_key)
            )
            graph.add((group, RDF.type, HDS.VictimGroup))
            graph.add((group, HDS.actorType, Literal("victim")))
            graph.add((group, HDS.ageRange, cdm_value(allowed, HDS.ageRange, band)))
            graph.add((event, HDS.involves, group))
# Ali end: CDM fields


# Ali begin: Extra fields: unmapped source columns kept as encrypted key-value nodes on the incident
# Prefix that dt2_pipeline_input puts before the heading of an unmapped column
EXTRA_PREFIX = "extra:"


# Text of one extra cell; Excel dates, times and booleans included, which text_value refuses
def extra_text(value):
    if isinstance(value, bool):
        return "true" if value else "false"

    if isinstance(value, (datetime, date, time)):
        return value.isoformat()

    return str(value)


def add_extra_fields(graph, row, *, event, event_key, base):
    """Add one thinx:ExtraField per filled unmapped cell and return the headings stored."""
    stored = []

    for field, value in row.items():
        if not field.startswith(EXTRA_PREFIX) or missing(value):
            continue

        column = field[len(EXTRA_PREFIX):]
        ### Exact heading in the key: stable_id ignores case, so "Notes" and "notes" stay apart
        heading_key = hashlib.sha256(column.encode("utf-8")).hexdigest()
        node = URIRef(
            base + "extra-field/"
            + stable_id("extra-field", json.dumps([event_key, heading_key]))
        )

        graph.add((node, RDF.type, THINX.ExtraField))
        graph.add((node, THINX.sourceColumn, Literal(column)))
        graph.add((node, THINX.rawValue, protected_literal(extra_text(value))))
        graph.add((event, THINX.extraField, node))
        stored.append(column)

    return stored
# Ali end: Extra fields


def generate_rdf(
    approved,
    bundle,
    metadata_graph,
    *,
    base_uri,
    dataset_scope,
    version_uri,
    accepted_values=None,
):
    """Return a semantic graph and processing warnings."""

    from dt2_value_review import (
        collect_issues,
        validate_suggestion,
        canonical_vocabulary,
        vocabulary_options,
    )

    if accepted_values is None:
        accepted_values = {}

    if not isinstance(accepted_values, dict):
        raise ValueError("Invalid reviewed values.")

    issues = {
        issue["issue_id"]: issue
        for issue in collect_issues(approved)
    }

    for issue_id, value in accepted_values.items():
        if (
            issue_id not in issues
            or validate_suggestion(
                issues[issue_id], value
            ) != value
            or value is None
        ):
            raise ValueError("Invalid accepted value.")

    vocabulary = {}

    if any("Attribute.type" in row for row in approved["rows"]):
        vocabulary = vocabulary_options(bundle.ontology)

# Ali begin: Flag vocabulary: coercion flag columns also need the pinned CDM characteristics
    if any(
        target in row
        for row in approved["rows"]
        for target in COERCION_FLAG_TARGETS
    ):
        vocabulary = vocabulary_options(bundle.ontology)

    ### Controlled values of the pinned CDM shapes for the CDM fields and flags
    allowed = {
        path: cdm_allowed_values(bundle.shapes, path)
        for path in (
            HDS.characteristic, HDS.sourceType,
            HDS.basisOfKnowledge, HDS.ageRange,
        )
    }
# Ali end: Flag vocabulary

    base = resource_base(base_uri)
    version = URIRef(version_uri)

    if not isinstance(dataset_scope, str) or not dataset_scope.strip():
        raise ValueError("Stable dataset scope required.")

    if (
        version, RDF.type, THINX.DatasetVersion
    ) not in metadata_graph:
        raise ValueError("Dataset version metadata required.")

    if (version, RDF.type, DCAT.Dataset) not in metadata_graph:
        raise ValueError("Dataset version must be a DCAT Dataset.")

    mode = approved["mandatory_mode"]

    if mode not in ("strict", "marked"):
        raise ValueError("Invalid mandatory policy.")

    date_kind = approved["date_kind"]

    if date_kind not in ("event", "interview", "unknown"):
        raise ValueError("Invalid date kind.")

    if (
        date_kind == "interview"
        and approved["interview_date_approved"] is not True
    ):
        raise ValueError("Interview-date approval required.")

    graph = Graph()
    graph += bundle.ontology
    graph += metadata_graph

    graph.bind("hds", HDS)
    graph.bind("thinx", THINX)
    graph.bind("prov", PROV)
    graph.bind("schema", SCHEMA)

    warnings = []
# Ali begin: Extra fields state: headings of unmapped columns with at least one stored cell
    kept_columns = set()
# Ali end: Extra fields state

    for index, row in enumerate(approved["rows"], start=1):

        unsupported = [
            field for field, value in row.items()
            if field not in SUPPORTED_TARGETS
            # Ali begin: Extra field check: unmapped columns arrive under the extra prefix and are allowed
            and not field.startswith(EXTRA_PREFIX)
            # Ali end: Extra field check
            and not missing(value)
        ]

        if unsupported:
            raise ValueError(
                f"Row {index}: unsupported approved target."
            )

        event_key = json.dumps([str(version), index])

        event = URIRef(
            base + "incident/"
            + stable_id("incident", event_key)
        )

        graph.add((event, RDF.type, HDS.Incident))
        graph.add((event, HDS.incidentDomain, HDS.humanTrafficking))
        graph.add((event, DCTERMS.isPartOf, version))

        def absent(concept, required=True):
            if required:
                raise ValueError(
                    f"Row {index}: missing {concept}."
                )

            graph.add((
                event, THINX.missingConcept, Literal(concept)
            ))

            warnings.append({
                "row": index,
                "concept": concept,
                "message": "Source value not provided.",
            })

        # Incident date or explicitly approved interview stand-in.
        value = row.get("TraffickingEvent.date")

        if missing(value):
            absent("incident_date", mode == "strict")
        else:
            if date_kind == "unknown":
                raise ValueError("Mapped date has unknown date kind.")

            graph.add((
                event, THINX.dateKind, Literal(date_kind)
            ))

            parsed, precision = parse_date(value)

            reviewed_date = accepted_values.get(
                f"{index}:TraffickingEvent.date"
            )

            if parsed is None and reviewed_date is not None:
                graph.add((
                    event, THINX.rawDate,
                    protected_literal(value)
                ))

                parsed, precision = parse_date(reviewed_date)

                if parsed is None:
                    raise ValueError("Invalid reviewed date.")

            if parsed is None:
                # Preserve unreadable date text in encrypted form.
                graph.add((
                    event, THINX.rawDate, protected_literal(value)
                ))
                warnings.append({
                    "row": index,
                    "concept": "date",
                    "message": "Unparsed date requires review.",
                })
            else:
                predicate = (
                    SCHEMA.startDate
                    if date_kind == "event"
                    else THINX.interviewDate
                )

                graph.add((event, predicate, parsed))

                if date_kind == "event":
                    graph.add((
                        event, THINX.datePrecision,
                        Literal(precision)
                    ))

        # Event location remains queryable.
        place = row.get("Location.name")

        if missing(place):
            absent("incident_location", mode == "strict")
        else:
            place_name = text_value(place)

            location = URIRef(
                base + "location/"
                + stable_id("location", place_name)
            )

            graph.add((location, RDF.type, DCTERMS.Location))
            graph.add((location, RDFS.label, Literal(place_name)))
            # Preserve the shared geographical identifier.
            graph.add((event, SCHEMA.location, location))

            # Describe the incident-specific location assertion
            # using the official HDS CDM location model.
            assertion = URIRef(
                base + "location-assertion/"
                + stable_id("location-assertion", event_key)
            )

            graph.add((
                assertion, RDF.type, HDS.LocationAssertion
            ))

            graph.add((
                assertion, RDFS.label, Literal(place_name)
            ))

            graph.add((
                assertion,
                HDS.locationType,
                HDS.incidentLocation,
            ))

            graph.add((
                assertion,
                HDS.standardisedLocation,
                Literal(str(location), datatype=XSD.string),
            ))

            graph.add((
                assertion,
                HDS.associatedEventOrStage,
                event,
            ))

            graph.add((
                event, HDS.hasLocation, assertion
            ))

        # Trafficker names, aliases and source IDs are encrypted.
        actor_fields = [
            ("Agent.name", FOAF.name),
            ("Agent.alias", HDS.alias),
            ("Agent.id", THINX.traffickerRaw),
        ]

        actors = [
            (field, predicate, row[field])
            for field, predicate in actor_fields
            if not missing(row.get(field))
        ]

        if not actors:
            absent("trafficker", mode == "strict")
        else:
            if len(actors) != 1:
                raise ValueError(
                    "Multiple actor identity fields need explicit review."
                )

            field, predicate, value = actors[0]

            actor_key = text_value(value)

            # Source-local numeric IDs must not merge across datasets.
            if field == "Agent.id":
                actor_key = json.dumps([dataset_scope, actor_key])

            actor = URIRef(
                base + "actor/"
                + stable_id("actor", actor_key)
            )

            graph.add((actor, RDF.type, PROV.Agent))
            graph.add((actor, RDF.type, THINX.Trafficker))
            graph.add((actor, RDF.type, HDS.Actor))
            graph.add((actor, RDF.type, HDS.Person))

            graph.add((
                actor,
                HDS.sensitivity,
                HDS.SensitiveDataInstance,
            ))
            graph.add((actor, HDS.actorType, Literal("trafficker")))
            graph.add((actor, predicate, protected_literal(value)))
            graph.add((event, HDS.involves, actor))

        # Neutral interviewee, not automatically a victim or reporter.
        participant = row.get("Interviewee.id")

        if missing(participant):
            absent(
                "interviewee_number",
                approved["require_interviewee"],
            )
        else:
            participant_key = json.dumps([
                dataset_scope, text_value(participant)
            ])

            interviewee = URIRef(
                base + "interviewee/"
                + stable_id("interviewee", participant_key)
            )

            graph.add((interviewee, RDF.type, PROV.Agent))
            graph.add((interviewee, RDF.type, THINX.Interviewee))
            graph.add((event, THINX.interviewee, interviewee))

        # Controlled incident characteristics.
        if "Attribute.type" in row:
            characteristic = row["Attribute.type"]

            if missing(characteristic):
                warnings.append({
                    "row": index,
                    "concept": "incident_characteristic",
                    "message": "Source value not provided.",
                })
            else:
                graph.add((
                    event,
                    THINX.rawIncidentCharacteristic,
                    protected_literal(characteristic),
                ))

                label = canonical_vocabulary(characteristic)

                if label is None:
                    label = accepted_values.get(
                        f"{index}:Attribute.type"
                    )

                if label is None:
                    warnings.append({
                        "row": index,
                        "concept": "incident_characteristic",
                        "message": "Unknown vocabulary value requires review.",
                    })
# Ali begin: Unresolved marker: incidents whose kept raw characteristic has no CDM class yet
                    graph.add((
                        event, THINX.unresolvedConcept,
                        Literal("incident_characteristic"),
                    ))
# Ali end: Unresolved marker
                else:
                    graph.add((
                        event,
                        HDS.incidentCharacteristic,
                        URIRef(vocabulary[label]),
                    ))

        # Optional ransom amount: no currency is inferred.
        amount = row.get("Ransom.amount")

        if not missing(amount):
            try:
                number = Decimal(text_value(amount))

                if not number.is_finite() or number < 0:
                    raise ValueError()
            except (InvalidOperation, ValueError):
                # Ali begin: Unreadable ransom: ranges and text are kept encrypted instead of blocking the upload
                number = None
                # Ali end: Unreadable ransom

            ransom = URIRef(
                base + "ransom/"
                + stable_id("ransom", event_key)
            )

            graph.add((ransom, RDF.type, THINX.Ransom))
            # Ali begin: Raw ransom: the source text stays encrypted and is flagged for review
            if number is None:
                graph.add((ransom, THINX.amountRaw, protected_literal(amount)))
                warnings.append({
                    "row": index,
                    "concept": "ransom_amount",
                    "message": "Amount is not a single number; kept encrypted and requires review.",
                })
            else:
                graph.add((ransom, THINX.amount, Literal(number)))
            # Ali end: Raw ransom
            graph.add((event, THINX.ransom, ransom))

# Ali begin: Optional ETL call: adds the optional targets of this row
        add_optional_fields(
            graph, row,
            index=index, event=event, event_key=event_key,
            base=base, dataset_scope=dataset_scope, warnings=warnings,
        )
# Ali end: Optional ETL call

# Ali begin: Coercion flags call: characteristics answered yes in this row
        add_coercion_flags(
            graph, row,
            index=index, event=event, base=base,
            vocabulary=vocabulary, allowed=allowed, warnings=warnings,
        )
# Ali end: Coercion flags call

# Ali begin: CDM fields call: CDM fields and values of this row
        add_cdm_fields(
            graph, row,
            index=index, event=event, event_key=event_key,
            base=base, dataset_scope=dataset_scope,
            allowed=allowed, warnings=warnings,
        )
# Ali end: CDM fields call

# Ali begin: Extra fields call: filled cells of unmapped columns as encrypted key-value nodes
        kept_columns.update(add_extra_fields(
            graph, row, event=event, event_key=event_key, base=base,
        ))

    ### One dataset-level note, so the researcher sees which columns were kept outside the structure
    if kept_columns:
        warnings.append({
            "row": "all",
            "concept": "extra_columns",
            "message": (
                f"{len(kept_columns)} source column(s) outside the structure "
                f"kept as encrypted extra fields: {', '.join(sorted(kept_columns))}."
            ),
        })
# Ali end: Extra fields call

    return {
        "graph": graph,
        "warnings": warnings,
        "row_count": len(approved["rows"]),
    }
