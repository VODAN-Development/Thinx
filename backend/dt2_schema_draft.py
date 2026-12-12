"""
D-T2 draft schema for researcher confirmation testing.

Based on the proposed six-class structure.
Not yet integrated into the shared ontology or Ali's ETL.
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


# Ali begin: Coercion flag fields: one yes/no target per incident characteristic of the pinned HDS CDM
COERCION_FLAG_FIELDS = {
    "detention": "Detention",
    "beating": "Beating",
    "torture": "Torture",
    "killing": "Killing",
    "phone_confiscation": "Phone confiscation",
    "sexual_violence": "Sexual violence",
    "extortion": "Extortion",
    "starvation": "Abuse",
    "forced_labour": "Abuse",
    "tying": "Captivity",
}

# What a flag column asks about, where it differs from its CDM value
COERCION_FLAG_MEANINGS = {
    "starvation": "starvation or dehydration (food or water withheld)",
    "forced_labour": "forced labour",
    "tying": "tying of hands and feet",
}
# Ali end: Coercion flag fields


DRAFT_CDM_SCHEMA = {
    "TraffickingEvent": make_class(
        "One trafficking event associated with a case",
        ["id", "case_id", "date", "date_kind",
# Ali begin: Reported date target: CDM hds:reportedAt
         "reported_at",
# Ali end: Reported date target
# Ali begin: Incident source and victim targets: on the incident, so the interviewee schema stays neutral
         "interview_mode", "informant_type", "victim_age"]
# Ali end: Incident source and victim targets
    ),

    "Location": make_class(
        "A location associated with an event",
        ["id", "name", "level", "role",
# Ali begin: Role-specific location targets: one source column per CDM location category
         "transit_point", "interview_place", "birth_place", "nationality"]
# Ali end: Role-specific location targets
    ),

    "Attribute": make_class(
        "An event attribute such as beating or detention",
        ["id", "type",
# Ali begin: Coercion flag targets: Attribute.<flag> takes a yes/no column of that coercion
         *COERCION_FLAG_FIELDS]
# Ali end: Coercion flag targets
    ),

    "Agent": make_class(
        "An actor involved in the event",
        ["id", "role", "name", "alias", "contact_tool",
# Ali begin: Trafficker nationality target: CDM nationalityCountry assertion of the trafficker
         "nationality"]
# Ali end: Trafficker nationality target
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

# Ali begin: Field descriptions: what each target holds, with the ETL's vocabulary values, so the AI can tell fields apart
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
    "Attribute.type": "Form of coercion or abuse in the event: Detention, Beating, Torture, Killing, Phone confiscation, Sexual violence, Rape, Forced pregnancy, Forced labour or Extortion. Only for a column whose cells name the coercion; a column of yes/no answers about one coercion takes the matching Attribute flag field instead.",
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

# Ali begin: Coercion flag descriptions: tell the AI that these fields take yes/no columns named after the coercion
for _flag, _label in COERCION_FLAG_FIELDS.items():
    _meaning = COERCION_FLAG_MEANINGS.get(_flag, _label.lower())
    FIELD_DESCRIPTIONS[f"Attribute.{_flag}"] = (
        f"Yes/No column that says whether {_meaning} happened to the "
        f"victim, usually headed with that wording. "
        f"Yes records the CDM incident characteristic {_label}."
    )
# Ali end: Coercion flag descriptions

# Ali begin: CDM field descriptions: headings of the coding sheet that match a CDM field or value
FIELD_DESCRIPTIONS.update({
    "TraffickingEvent.reported_at": "Date the incident was reported, such as the date of the interview. A full date only.",
    "Agent.nationality": "Nationality of the trafficker or smuggler, as a country.",
    "TraffickingEvent.interview_mode": "How the interview that reported the incident was held: face-to-face, phone, WhatsApp or other.",
    "TraffickingEvent.informant_type": "Type of interviewee who reported the incident: participant, victim, witness, resource person, expert or professional.",
    "TraffickingEvent.victim_age": "Age in years of the victim of the incident, such as the interviewee's age when the interviewee is the victim.",
})
# Ali end: CDM field descriptions

for _entity, _definition in DRAFT_CDM_SCHEMA.items():
    for _field in _definition["fields"]:
        _field["description"] = FIELD_DESCRIPTIONS.get(
            f"{_entity}.{_field['name']}", _field["description"]
        )
# Ali end: Field descriptions
