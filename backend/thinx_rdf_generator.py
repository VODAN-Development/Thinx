"""Generate RDF from approved Thinx mappings.

No network access or database writes.
"""

import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD, DCTERMS, FOAF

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

    for index, row in enumerate(approved["rows"], start=1):

        unsupported = [
            field for field, value in row.items()
            if field not in SUPPORTED_TARGETS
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
                raise ValueError(
                    f"Row {index}: invalid ransom amount."
                )

            ransom = URIRef(
                base + "ransom/"
                + stable_id("ransom", event_key)
            )

            graph.add((ransom, RDF.type, THINX.Ransom))
            graph.add((ransom, THINX.amount, Literal(number)))
            graph.add((event, THINX.ransom, ransom))

    return {
        "graph": graph,
        "warnings": warnings,
        "row_count": len(approved["rows"]),
    }
