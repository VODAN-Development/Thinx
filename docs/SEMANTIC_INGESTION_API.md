# THINX Semantic Ingestion API

## 1. Scope

This document describes the D-T1–D-T4 backend integration
for frontend and ETL developers.

The current implementation is verified with synthetic data.
Production EEPA ingestion is intentionally disabled.

All ingestion-related requests must use the existing
authenticated API client. Shared workspace operations
remain restricted to administrators. A repository administrator
(is_repository_admin) may call the ingestion endpoints for their
own connections and works in an upload folder of their own.

## 2. Workflow

1. Upload one synthetic dataset.
2. Retrieve source columns and the draft mapping schema.
3. Collect the four explicit researcher mapping decisions.
4. Request AI suggestions for the remaining columns.
5. Present the complete mapping for researcher review.
6. Apply the approved mapping.
7. Retain the returned decision_record_id.
8. Submit the approved dataset for semantic ingestion.
9. Display validation feedback and upload status.

The legacy cleaning notebooks and direct RDF uploader
must not be used in this semantic ingestion workflow.

## 3. Retrieve the mapping schema

GET /api/schema

The response contains the six-class draft mapping schema.

<!-- Ali begin: Reserved targets field: the schema response names the mandatory-concept targets -->

It also contains reserved_targets: the targets of the
mandatory concepts, which the review screen never offers
for another column.

<!-- Ali end: Reserved targets field -->

GET /api/file-columns

The response contains the uploaded source column names.

The draft schema is not the final official HDS ontology.
Its field-level sensitivity and requiredness flags must
not replace the server-side security and mandatory policy.

## 4. Researcher-controlled mandatory concepts

| Concept | Allowed target |
| --- | --- |
| incident_date | TraffickingEvent.date |
| incident_location | Location.name |
| trafficker | Agent.name, Agent.alias or Agent.id |
| interviewee_number | Interviewee.id |

All four decisions must be present in the request.

An unavailable concept must be explicitly represented
as null, rather than omitted or assigned a fabricated value.

Server configuration:

- DT2_MANDATORY_MODE=strict: the three core concepts
  are mandatory.
- DT2_MANDATORY_MODE=marked: missing core concepts
  may be recorded explicitly.
- DT2_REQUIRE_INTERVIEWEE=0: missing interviewee produces
  a warning.
- DT2_REQUIRE_INTERVIEWEE=1: missing interviewee blocks
  the mapping.

Interviewees must not automatically be classified as
victims, witnesses or reporting agents.

## 5. Request mapping suggestions

POST /api/suggest-mapping

Example request:

```json
{
  "columns": ["date", "place", "alias", "participant", "amount"],
  "mandatory_decisions": {
    "incident_date": {
      "source": "date",
      "target": "TraffickingEvent.date"
    },
    "incident_location": {
      "source": "place",
      "target": "Location.name"
    },
    "trafficker": {
      "source": "alias",
      "target": "Agent.alias"
    },
    "interviewee_number": {
      "source": "participant",
      "target": "Interviewee.id"
    }
  },
  "researcher_approved": true,
  "date_kind": "event",
  "interview_date_approved": false,
  "model": "llama3"
}
```

The AI receives only remaining columns and non-reserved
mapping targets. It cannot replace mandatory decisions.

<!-- Ali begin: One-to-one suggestion: how unsupported, repeated and unresolved AI answers are handled -->

Only targets that the ETL supports are offered, and each
target goes to one column at most. When the AI gives one
target to several columns, the column whose name is closest
to the target keeps it and the others are asked again, for
up to three rounds. A column without a unique answer after
the last round is left unmapped. Both cases are listed in
warnings.

<!-- Ali end: One-to-one suggestion -->

Supported date_kind values:

- event: the source represents an incident date.
- interview: the source represents an interview date
  explicitly approved as a stand-in.
- unknown: no incident date has been mapped.

An interview date must not be presented as an actual
incident date.

The response contains:

- mapping
- fixed_mapping
- approval_token
- remaining_columns
- missing_concepts
- warnings
- date_kind
- transformations_applied

No automatic value correction is applied.

The approval token expires after 30 minutes and is bound
to the source fingerprint, researcher and mandatory plan.

## 6. Review and apply the mapping

POST /api/apply-mapping

Send the original mapping request fields together with:

- mapping: the final researcher-reviewed mapping.
- approval_token: the token from the suggestion response.
- researcher_approved: true.

The frontend must obtain explicit final researcher
confirmation before sending this request.

Mandatory decisions cannot be changed using the old token.
Changing the dataset or mandatory plan requires a new
suggestion and approval request.

Optional mappings may be reviewed or removed.
Use null for an intentionally unmapped optional column.
<!-- Ali begin: Extra columns note: what happens to unmapped columns -->
An unmapped column is not dropped: each filled cell is kept as an
encrypted **thinx:ExtraField** on its incident, and the processing
warnings name the kept columns once per run (**"row": "all"**).
<!-- Ali end: Extra columns note -->

Successful response:

```json
{
  "success": true,
  "message": "Approved mapping applied.",
  "decision_record_id": "<server-generated UUID>",
  "warnings": []
}
```

Retain decision_record_id for ingestion.

Mapping application renames approved headers in the
workspace dataset and records source and mapped fingerprints.
Original source values are preserved.

The current workspace file is updated in place.
A separate immutable raw-data archive is not yet implemented.

## 7. ETL integration contract

The approved mapping adapter is:

backend/dt2_pipeline_input.py

Entry point:

load_approved_pipeline_input(
    workspace,
    decision_record_id,
    researcher_id
)

The adapter checks the approval record, researcher identity,
mapped dataset fingerprint and approved target columns.

Only approved target fields enter semantic processing.

Currently supported RDF generation targets:

| Mapping target | RDF generation support |
| --- | --- |
| TraffickingEvent.date | Yes |
| Location.name | Yes |
| Agent.name | Yes |
| Agent.alias | Yes |
| Agent.id | Yes |
| Interviewee.id | Yes |
| Ransom.amount | Yes |
| Attribute.type | Yes, with enabled value review |
| TraffickingEvent.case_id | Yes |
| Location.level | Yes |
| Location.transit_point | Yes |
| Location.interview_place | Yes |
| Location.birth_place | Yes |
| Location.nationality | Yes |
| Agent.role | Yes |
| Agent.contact_tool | Yes |
| Ransom.currency | Yes |
| Ransom.payment_method | Yes |
| TraffickingEvent.reported_at | Yes, full dates only |
| TraffickingEvent.interview_mode | Yes |
| TraffickingEvent.informant_type | Yes, supported knowledge basis |
| TraffickingEvent.victim_age | Yes, conditional age binning |
| Agent.nationality | Yes |
| Attribute.detention | Yes, affirmative flag |
| Attribute.beating | Yes, affirmative flag |
| Attribute.torture | Yes, affirmative flag |
| Attribute.killing | Yes, affirmative flag |
| Attribute.phone_confiscation | Yes, affirmative flag |
| Attribute.sexual_violence | Yes, affirmative flag |
| Attribute.extortion | Yes, affirmative flag |
| Attribute.starvation | Yes, Abuse characteristic |
| Attribute.forced_labour | Yes, Abuse characteristic |
| Attribute.tying | Yes, Captivity characteristic |

Only one trafficker identity field is accepted per row.

Other non-empty approved targets are rejected by the
current RDF generator rather than silently discarded.

The frontend should clearly indicate the 33 supported
ingestion targets. Four draft ID fields remain unsupported
as source mappings, one role field has been replaced,
and date_kind is mapping control metadata.

The integrated optional-field ETL preserves the approved
mapping contract and passes its RDF output through the
semantic validation and protected upload gate.

### Additional CDM-aligned mapping behaviour

- Coercion flag fields support affirmative and negative answers.
  Unknown does not generate a positive assertion.
  Unsupported values are omitted with a warning.
- Starvation and forced labour have separate mapping targets
  but currently generate the same Abuse characteristic.
- Reported dates require full dates. Partial or unreadable
  reported dates are omitted with a warning.
- Interview mode maps to the supported CDM source types.
- Participant and victim map to Personal experience;
  witness maps to Direct observation.
- Victim age is binned only for participant or victim
  interviewees. Missing interviewee type prevents age-range
  generation and produces a warning.
- Trafficker nationality and information-obtained location
  assertions are subject to restricted graph placement.
  Interview place names remain encrypted.
- After a verified upload, the server removes intermediate
  workspace files, including its uploaded data.xlsx copy.
  Failed uploads retain these files for retry.
- A retry after successful cleanup without an available
  approved source returns HTTP 400. A valid request with
  an approved source and an already existing dataset
  version returns HTTP 409. Neither request modifies the
  existing stored version.

Column mapping approval and individual value review are
different operations. The newly supported fields have ETL
checks and semantic validation but do not participate in the
individual AI-assisted approve/edit/reject workflow.

Do not create a second direct upload path.

## 8. Semantic ingestion

POST /api/push-to-allegrograph

Request:

```json
{
  "connection_id": "<configured connection ID>",
  "decision_record_id": "<approved mapping record UUID>"
}
```

The backend checks:

- authenticated researcher and authorised connection
- dataset approval record and fingerprint
- trusted server-side ingestion metadata
- pinned HDS CDM integrity
- RDF generation and sensitive value protection
- DPV restricted named graph separation
- combined SHACL validation
- required validation target coverage
- immutable N-Quads upload snapshot
- existing dataset version protection
- AllegroGraph upload graph counts

The frontend must not provide arbitrary consent metadata,
resource namespaces, secret keys or dataset version URIs.

## 9. Researcher-facing validation feedback

For HTTP 422, read validation_report from the response root.

For successful ingestion, read result.validation_report.

The report contains:

- status: blocked, passed_with_warnings or passed.
- can_upload: semantic validation outcome.
- summary: understandable validation summary.
- counts: Violation, Warning and Info totals.
- issues: up to 100 safe validation messages.
- issues_truncated: whether more issues exist.

Each issue contains:

- severity
- code
- field
- message
- recommended_action

Example issue:

```json
{
  "severity": "Violation",
  "code": "CONSENT_INVALID",
  "field": "Dataset consent",
  "message": "The consent reference is missing, repeated or invalid.",
  "recommended_action": "Contact the dataset administrator."
}
```

The frontend should distinguish warnings from blocking
violations and display the recommended actions.

Warnings do not block ingestion under the current policy.
A successful validation report is not, by itself, proof
of a successful database upload.

The UI must check success and result.upload_result.verified.

Raw SHACL values, focus-node identifiers, internal exception
details and technical coverage details are excluded from
the public validation report.

Some earlier mapping and RDF generation failures still
return general API error messages.

## 10. Ingestion HTTP status handling

| Status | Meaning |
| --- | --- |
| 200 | Upload verified |
| 400 | Invalid approval, metadata or generation request |
| 401 | Authentication required |
| 403 | Insufficient permissions |
| 404 | Connection not found |
| 409 | Dataset version already exists |
| 422 | SHACL validation blocked upload |
| 500 | Internal ingestion failure |
| 502 | AllegroGraph upload or verification failure |
| 503 | Trusted metadata configuration unavailable |

After an uncertain transport failure, inspect the repository
before retrying. Do not automatically delete existing data.

## 11. Server-side configuration

Required semantic configuration:

- DATA_ENCRYPTION_KEY
- ID_HMAC_KEY
- THINX_INGESTION_MANIFEST (optional; default manifest for hand-written setups)

The trusted manifest contains:

- synthetic_only
- source_sha256
- connection_id
- base_uri
- dataset_scope
- version_uri

A metadata.ttl file must exist beside the manifest.

The metadata must describe the dataset version and its
required ownership reference and, if there is one, its consent reference. The local THINX terms
use `https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#` in the tested implementation.
A missing data owner blocks upload. A missing consent is a warning,
because a dataset may have no separate consent document. A consent that
is given must be a dpv:Consent, there may be only one, and it must
reference exactly the same owner as the dataset version; multiple or
inconsistent consent-owner references block upload. Missing purpose
is a warning. ODRL implementation remains out of scope.
The configured resource base and version URI are distinct from the
vocabulary namespace; production URI ownership remains unresolved.

<!-- Ali begin: Ingestion targets: defaults, allowlist settings and manifests per connection -->
By default only local synthetic ingestion into a thinx_team_
repository is permitted. Other targets and real data are enabled with:

- ALLOW_REAL_DATA_INGESTION
- INGESTION_ALLOWED_HOSTS
- INGESTION_REPO_PREFIXES
- INGESTION_ALLOWED_REPOSITORIES

The app writes manifest.json and metadata.ttl for each connection in
connections/<connection ID>/ beside the default manifest. Two
administrator calls serve the form at Step 5:

- GET /api/connections/<id>/ingestion-details
- PUT /api/connections/<id>/ingestion-details with details and
  decision_record_id; it binds the details to the approved dataset.

POST /api/encrypted-values with connection_id, data_key, limit and
offset lists the encrypted values per incident; only the data_key
sent in the request decrypts them.
  approve_target: true approves a server and repository that the
  allowlist does not name

A draft, or a connection that now points to another server or
repository, blocks the upload until the details are confirmed. With
real data, reserved demo addresses such as example.test are refused.
<!-- Ali end: Ingestion targets -->

Never commit production secrets, real datasets or private
metadata to Git.

## 12. Integration responsibilities

Semantic backend:
- Maintain the mapping approval and validation contract.
- Maintain the ontology and stable identifier implementation.

Frontend:
- Collect and display researcher decisions.
- Retain the approval token and decision record ID.
- Display safe validation feedback.

ETL:
- Extend transformation coverage for agreed optional fields.
- Preserve approved values and semantic mappings.
- Integrate with the existing validation and upload gate.

Security and deployment:
- Confirm persistent key management and namespace ownership.
- Verify graph-level authorisation.
- Confirm real dataset metadata and server configuration.

### Actor vocabulary compatibility

The combined local SHACL profile accepts victim as an
actor type for explicitly typed VictimGroup resources
that are not Trafficker resources.

Invalid actor vocabulary values continue to produce
non-blocking warnings. Upstream HDS shapes, consent
requirements and privacy validation remain unchanged.

## 13. Known limitations

Additional future work:

- Extend individual AI-assisted value review to the
  newly supported CDM fields and coercion flag columns.
- Support evidence-backed manual date corrections with
  recorded researcher provenance.
- Support season expressions and source-supported
  reduced-precision date normalization.
- Integrate legacy pre-mapping data transformation tools
  with source fingerprint and provenance controls.


- Synthetic browser integration is verified; production deployment remains pending.
- AI mapping accuracy is not established by mocked AI tests.
- The generator supports 33 mapping targets across 39 draft fields. Four draft ID fields are not generated from source mappings, `Location.role` is replaced, and date-range transformation is not implemented. Individual value review remains limited to two fields.
- Restricted named graphs do not establish access control.
- Concurrent version protection is not atomic.
- Shared workspace isolation requires further review.
- Real-world entity resolution is not established by
  matching normalised names or aliases.
- The merged official HDS CDM is pinned and tested. Local extension namespace governance and old-graph compatibility remain open.
- Real EEPA data ingestion remains disabled.

## 14. Individual value review API

Enable this workflow using `value_review_required: true`
in the trusted synthetic ingestion manifest.

After column mapping approval, submit:

POST /api/value-review/suggest

Required request fields:

- connection_id
- decision_record_id

The response contains review_id, version_uri and issues.
Each issue contains the data row, field, original value,
issue kind, suggestion and allowed edit options.

POST /api/value-review/approve

Required request fields:

- connection_id
- decision_record_id
- review_id
- decisions

Each decision contains issue_id, action and value.

Supported actions:

- approve: accept the stored AI suggestion; value must be null.
- edit: select a permitted alternative value.
- reject: leave the flagged value unmapped; value must be null.

Missing source information cannot be approved or inferred.
Every flagged issue requires an individual decision.

The successful response returns value_decision_record_id.

For review-enabled ingestion, include this additional ID in
POST /api/push-to-allegrograph along with the connection ID
and approved column mapping record ID.

The server checks the researcher, dataset fingerprints,
connection and dataset version before applying accepted values.

Successful ingestion also returns accepted_value_count
and value_decision_record_id.

Review and approval endpoints are open to administrators, and
to repository administrators for their own connections. Decision records are
encrypted and stored in the application data directory
under value_reviews by default.

The supported review fields are TraffickingEvent.date and
Attribute.type.

Extending individual AI-assisted value review to the newly
supported CDM fields and coercion flag columns remains future
work. ETL warnings for these fields are not equivalent to
individual researcher value approval.
