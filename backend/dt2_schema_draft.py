"""
D-T2 draft schema for researcher confirmation testing.

Based on the proposed six-class structure.
Not yet integrated into the shared ontology or dsip_team's ETL.
"""

def make_class(description, field_names):
    return {
        "description": description,
        "fields": [
            {
                "name": name,
                "type": "string",
                "required": name == "id",
                "sensitive": False,
                "gdpr_category": None,
                "description": f"Draft field: {name}"
            }
            for name in field_names
        ]
    }


DRAFT_CDM_SCHEMA = {
    "TraffickingEvent": make_class(
        "One trafficking event associated with a case",
        ["id", "case_id", "date", "date_kind"]
    ),

    "Location": make_class(
        "A location associated with an event",
        ["id", "name", "level", "role",
# dsip_team begin: Role-specific location targets: one source column per CDM location category
         "transit_point", "interview_place", "birth_place", "nationality"]
# dsip_team end: Role-specific location targets
    ),

    "Attribute": make_class(
        "An event attribute such as beating or detention",
        ["id", "type"]
    ),

    "Agent": make_class(
        "An actor involved in the event",
        ["id", "role", "name", "alias", "contact_tool"]
    ),

    "Ransom": make_class(
        "Ransom information associated with an event",
        ["id", "amount", "currency", "payment_method"]
    ),

    "Interviewee": make_class(
        "A neutral interview participant identified by an interviewee number",
        ["id"]
    )
}

# Draft date semantics; enforcement will be added separately.
DRAFT_CDM_SCHEMA["TraffickingEvent"]["fields"][3].update({
    "default": "unknown",
    "allowed_values": ["event", "interview", "unknown"]
})

# dsip_team begin: Field descriptions: what each target holds, with the ETL's vocabulary values, so the AI can tell fields apart
FIELD_DESCRIPTIONS = {
    "TraffickingEvent.id": "Identifier of the trafficking event record. Not yet used by the ETL.",
    "TraffickingEvent.case_id": "Case or file number that links the incident to its source record.",
    "TraffickingEvent.date": "Date of the trafficking incident, as a year, a year-month or a full date.",
    "TraffickingEvent.date_kind": "Whether the mapped date is the event date or the interview date used as a stand-in: event, interview or unknown.",
    "Location.id": "Identifier of a location record. Not yet used by the ETL.",
    "Location.name": "Place where the incident happened: a site, town, region or country.",
    "Location.level": "Precision of the incident location: Country, Region, City or town, or Site.",
    "Location.role": "Role of the location in the event. Not yet used by the ETL.",
    "Location.transit_point": "Place passed through on the route, such as a transit town, border crossing or country.",
    "Location.interview_place": "Place where the interview was held.",
    "Location.birth_place": "Place or country where the interviewee was born.",
    "Location.nationality": "Country of the interviewee's nationality or citizenship.",
    "Attribute.id": "Identifier of an event attribute record. Not yet used by the ETL.",
    "Attribute.type": "Form of coercion or abuse in the event: Detention, Beating, Torture, Killing, Phone confiscation, Sexual violence, Rape, Forced pregnancy, Forced labour or Extortion.",
    "Agent.id": "Identifier of the trafficker in the source data.",
    "Agent.role": "Kind of actor involved: Trafficker, Smuggler, Guard, Chief of place, Broker or Driver.",
    "Agent.name": "Name of the trafficker.",
    "Agent.alias": "Nickname or alias of the trafficker.",
    "Agent.contact_tool": "Means the trafficker used to communicate: Phone call, SMS, WhatsApp, Telegram, Facebook Messenger, In person or Through an intermediary.",
    "Ransom.id": "Identifier of a ransom record. Not yet used by the ETL.",
    "Ransom.amount": "Ransom amount demanded or paid, as a number.",
    "Ransom.currency": "Currency of the ransom as a three-letter code, such as USD, EUR or ERN.",
    "Ransom.payment_method": "How the ransom was paid: Cash, Hawala, Mobile money, Bank transfer or Through relatives.",
    "Interviewee.id": "Number or code that identifies the interviewee within the dataset.",
}

for _entity, _definition in DRAFT_CDM_SCHEMA.items():
    for _field in _definition["fields"]:
        _field["description"] = FIELD_DESCRIPTIONS.get(
            f"{_entity}.{_field['name']}", _field["description"]
        )
# dsip_team end: Field descriptions
