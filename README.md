# THINX — Human Trafficking Research Platform

**Data Science in Practice · Leiden University · FieldLab 2026**

THINX supports humanitarian and social-science research by converting researcher-coded spreadsheets into machine-actionable RDF, using a shared Humanitarian Data Space (HDS) Common Data Model (CDM). The platform combines researcher-controlled mapping, local AI suggestions, semantic validation, AllegroGraph storage and SPARQL querying.

**Integration snapshot (9 December 2026):** Synthetic semantic ingestion and D-T1–D-T4 were verified on `Doruk-Ali-ETL-final` at `29f5a3e`. The pinned HDS CDM is the merged upstream `main` commit `70ec36ad9d66747aaa0edfde702813f1be4363c4`. The final backend regression, live local cross-dataset ingestion and category-based privacy placement checks passed. Earlier browser, local AI, researcher value review and EEPA FDP metadata discovery evidence remains documented separately. Production ingestion, production namespace governance, graph-level authorisation and final FDP publication remain outstanding. See [E2E verification](docs/E2E_VERIFICATION.md). This README does not certify production readiness.

**PR #10 update (12 December 2026):** The team integration snapshot `36bc74e` extends semantic mapping to 33 supported targets across 39 draft fields. Independent Docker regression verification passed 316 backend tests and 11 ontology loader tests. The pinned HDS CDM remains unchanged. The initial live test exposed a cleanup-related retry regression. After the local correction, 317 backend tests, 11 ontology loader tests and the separate live cross-dataset AllegroGraph test passed. Browser ingestion at `f7c9891` and independent RDF verification subsequently passed. The browser test exposed a non-blocking actor vocabulary mismatch, corrected in `0ee2a70`. The final candidate passed 320 backend tests, 11 ontology loader tests and a separate live AllegroGraph test. Browser refresh persistence has not yet been independently recorded for this snapshot.

## Contents

- [Deployment](#deployment)
- [Researcher workflow](#researcher-workflow)
- [Querying data](#querying-data)
- [Semantic architecture](#semantic-architecture)
- [Ontology inventory](#ontology-inventory)
- [Security](#security)
- [Verification](#verification)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)

## Deployment

### 1. Prerequisites

Install Git, Docker Engine with Docker Compose v2 (Docker Desktop on Windows/macOS) and a modern browser. Linux is recommended for central deployment. For local testing, the earlier deployment guide recommends at least 4 GB RAM without AI and 16 GB with AI; allow at least 20 GB free storage and additional space for datasets and model downloads. The full stack configures an 8 GB AllegroGraph shared-memory limit; allocate sufficient Docker resources for the actual workload. Ports 80 and 443 must be available.

```sh
docker --version
docker compose version
git --version
```

### 2. Obtain the integration source

For development from the team repository (use the reviewed integration commit or branch after publication):

```sh
git clone https://github.com/amomen9/Thinx.git
cd Thinx
git log -1 --oneline
```

Check out the reviewed integration branch or commit before deploying; the default branch may not yet contain this snapshot. For the final release, use the reviewed branch or tag in [VODAN-Development/Thinx](https://github.com/VODAN-Development/Thinx) once the team has published it. Do not mix files from different branches.

### 3. Configure `.env`

Copy the existing template. Do not overwrite an existing deployment's configuration.

```sh
# Linux / macOS
cp .env.example .env
```

```powershell
# Windows PowerShell
Copy-Item .env.example .env
```

Edit `.env` locally. Replace all secret placeholders with independently generated values. For example, on a machine with Python installed, run the following locally; use a different output for each secret or key. Use `python` instead of `python3` if that is the installed command.

```sh
# Run separately for SECRET_KEY and ID_HMAC_KEY
python3 -c "import secrets; print(secrets.token_hex(32))"
# Run separately for CONNECTION_ENCRYPTION_KEY and DATA_ENCRYPTION_KEY
python3 -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
# AllegroGraph password
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

| Variable | Value or purpose |
| --- | --- |
| `SECRET_KEY` | Unique random application secret; required. |
| `CONNECTION_ENCRYPTION_KEY` | Unique Fernet-compatible key; required. |
| `DATA_ENCRYPTION_KEY` | Separate Fernet-compatible key for semantic ingestion. Used for connections that have no data key of their own. |
| `ID_HMAC_KEY` | Stable secret, at least 32 characters, for deterministic identifiers. |
| `AGRAPH_SUPER_USER` / `AGRAPH_SUPER_PASSWORD` | Local database initial administrator and strong password; password required. |
| `AGRAPH_HOST` / `AGRAPH_PORT` | `allegrograph` / `10035` within Docker. |
| `COMPOSE_PROFILES` | `full` for the complete stack. |
| `FLASK_ENV` / `FLASK_DEBUG` | `production` / `false`. |
| `THINX_DOMAIN` / `THINX_TLS` / `THINX_BIND` | `localhost` / `internal` / `127.0.0.1` for local HTTPS. |
| `VITE_API_URL` / `CORS_ORIGINS` | Leave API URL empty for same-origin requests; `https://localhost` for CORS. |
| `OLLAMA_HOST` | `http://ollama:11434` for the bundled AI service. Explicitly replace the bare hostname in `.env.example` with this full URL for value review. |
| `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` | Optional first account bootstrap on an empty user store; otherwise register the first account in the UI. |
| `ALLOW_REGISTRATION` | `true` for initial registration if needed; set `false` afterwards if accounts should be created by an administrator. |
| `DT2_MANDATORY_MODE` | `strict` (default) or `marked`. |
| `DT2_REQUIRE_INTERVIEWEE` | `0` (warning, default) or `1` (mandatory). |
| `THINX_INGESTION_MANIFEST` | Trusted manifest path inside the backend container; add this setting for the synthetic ingestion workflow below. Leave unset until configured. |

Never commit `.env`, keys, passwords or private datasets. Preserve existing deployment keys and data volumes during updates. For security details, see [Security](#security).

### 4. Start THINX

From the repository root:

```sh
docker compose --profile full up -d --build
docker compose ps
```

Once images are built, normal startup is:

```sh
docker compose --profile full up -d
```

The full profile starts Caddy, the Vue frontend, Flask backend, AllegroGraph and Ollama. The `no-ai` profile excludes Ollama; select it instead of `full` in `COMPOSE_PROFILES` as well. If AI is unavailable, the current suggestion API cannot supply mappings for remaining columns; the four explicitly selected concepts still form the core mapping contract.

Open **https://localhost**. Caddy is the HTTPS entry point and forwards `/api/*` to Flask. The current Compose configuration does not publish ports 5000, 8080, 10035 or 11434 directly. Older documentation describing HTTP access on those ports predates this configuration.

Caddy uses its own local certificate authority by default. Follow [docs/SECURITY_TLS.md](docs/SECURITY_TLS.md) to trust the CA from your own local deployment. The certificate can be copied with:

```sh
docker compose --profile full cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
```

Use your OS trust-store procedure for this verified local CA; do not disable certificate verification. Check `https://localhost/api/health` and the service statuses. On Linux, the repository also provides `scripts/check_tls.sh`. These checks were exercised in the isolated Windows Compose deployment on 7 December 2026; repeat them on each new deployment. Public TLS and production deployment are not verified.

For a managed server with a real DNS name, the administrator configures `THINX_DOMAIN`, `THINX_TLS`, `THINX_BIND` and the matching `CORS_ORIGINS` according to the TLS guide. Do not expose a development installation to external users before the deployment and access checks are completed.

### 5. Set up the first administrator and AI model

On a fresh user store, register an account through the application; the first account is the administrator. The default minimum password length is 12 characters. If initial administrator settings were supplied, use that account instead. There is no shared default THINX login. Application credentials are distinct from AllegroGraph credentials.

For local AI suggestions, install an Ollama model and select it in the mapping interface:

```sh
docker compose --profile full exec ollama ollama pull llama3.2:3b
docker compose --profile full exec ollama ollama list
```

### 6. Connect to AllegroGraph

Use the connection manager to add an AllegroGraph connection, test it, save it and select it. For the local stack:

| Field | Example |
| --- | --- |
| Connection name | Synthetic THINX test |
| Host | `allegrograph` |
| Port | `10035` |
| Repository | `thinx_team_demo` (dedicated synthetic repository) |
| Username/password | Credentials supplied by the administrator |

The administrator should provision or verify the repository and its permissions before ingestion. The current semantic ingestion transport does not create repositories. Do not manually load the legacy `hds_cdm.ttl` or use the retired direct uploader. The verified ingestion pipeline loads the pinned ontology itself.

### 7. Configure a synthetic ingestion dataset (administrator only)

By default the semantic API permits only synthetic local ingestion; real data needs the extra settings at the end of this step. The administrator must create a trusted manifest for the selected connection and original workbook. Use a private local folder available inside the backend container, for example an untracked folder under the repository mounted as `/workspace`. Never add the manifest or private metadata to Git. Unless the allowlist in `.env` says otherwise, the connection must refer to a local AllegroGraph host and a repository whose name starts with `thinx_team_`.

A minimal **synthetic-only** manifest (`manifest.json`) looks like this (replace the two placeholders with the actual connection ID and original workbook SHA-256):

```json
{
  "synthetic_only": true,
  "value_review_required": true,
  "source_sha256": "REPLACE_WITH_ORIGINAL_WORKBOOK_SHA256",
  "connection_id": "REPLACE_WITH_CONFIGURED_CONNECTION_ID",
  "dataset_scope": "synthetic-demo-001",
  "base_uri": "https://example.test/resource/",
  "version_uri": "https://example.test/dataset/demo/version/1"
}
```

Compute the hash before applying any mapping, using `sha256sum` on Linux or `Get-FileHash -Algorithm SHA256` on PowerShell (lowercase hexadecimal). The source file must match this fingerprint. Store `metadata.ttl` beside the manifest, for example:

```turtle
@prefix thinx: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#> .
@prefix dcat: <http://www.w3.org/ns/dcat#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix dpv: <https://w3id.org/dpv#> .

<https://example.test/dataset/demo/version/1>
    a dcat:Dataset, thinx:DatasetVersion ;
    thinx:dataOwner <https://example.test/owner/demo> ;
    thinx:underConsent <https://example.test/consent/demo> ;
    dpv:hasPurpose <https://example.test/purpose/demo> .
<https://example.test/owner/demo> a prov:Agent .
<https://example.test/consent/demo>
    a dpv:Consent ;
    thinx:dataOwner <https://example.test/owner/demo> .
<https://example.test/purpose/demo> a dpv:Purpose .
```

These are fictional test metadata, not evidence of real consent. `thinx:` here is an alias for the HDS-aligned namespace; the dataset version and ownership terms are local THINX extensions. Use a configured synthetic resource base (the reserved `example.test` examples are valid); never interpret the vocabulary namespace as a production resource allocation. Set `THINX_INGESTION_MANIFEST` to the actual in-container manifest path, e.g. `/workspace/.thinx-local/manifest.json`, and apply environment changes using `docker compose --profile full up -d backend`. The manifest must match the connection, source and dataset version. Use a distinct version URI for new versions. Do not change the original source fingerprint to bypass approval checks. Missing consent or owner and missing, multiple or inconsistent consent-owner references block upload; missing purpose is a warning under the local profile. See [docs/SEMANTIC_INGESTION_API.md](docs/SEMANTIC_INGESTION_API.md).

<!-- Ali begin: Manifest per connection and real data: the app writes the files, what real data needs -->
**Normal way: the web interface.** No file needs to be written by hand. The app keeps `manifest.json` and `metadata.ttl` for every AllegroGraph connection in `connections/<connection ID>/` beside the default manifest (in the backend data volume when `THINX_INGESTION_MANIFEST` is not set):

| Event | What the app does |
| --- | --- |
| Connection created | Writes a draft, which blocks uploads |
| Dataset details confirmed at Step 5 | Fills in the fingerprint of the approved dataset, the addresses and the version number |
| Server, port, repository or details changed | Turns the manifest back into a draft; it must be confirmed again |
| Connection renamed or password changed | Nothing |
| Connection deleted | Moves the files to `connections/_archive/` |

An administrator enters the dataset name, the kind of data, the data owner and, if there are any, the consent reference and the purpose in the connection form or at Step 5. These texts are stored unencrypted, so they must not contain names or numbers of interviewees. The generated addresses start with the address of the target repository. The hand-written default manifest above is still used for a connection that has no manifest of its own.

**Target repository.** Local `thinx_team_` repositories are allowed by default. For any other server or repository, an administrator ticks the approval at Step 5 once. It is stored with the administrator's ID and the time, and ends when the connection points elsewhere. `INGESTION_ALLOWED_HOSTS` and `INGESTION_ALLOWED_REPOSITORIES` in `.env` can still approve targets for the whole server.

**Real data.** The server must allow it once, with `ALLOW_REAL_DATA_INGESTION=true` in `.env`; recreate the backend afterwards. An approval at Step 5 does not replace this switch. The dataset name and the data owner are then required; the consent reference and the purpose are optional, and a missing one shows as a warning in the validation report. Reserved demo addresses such as `example.test` are refused. Follow [docs/SECURITY_REAL_DATA.md](docs/SECURITY_REAL_DATA.md) and confirm that the target repository is approved for the data first.
<!-- Ali end: Manifest per connection and real data -->

## Researcher workflow

The following describes the tested synthetic browser workflow and backend contract. On this integration branch, shared-workspace upload, mapping and ingestion operations require an administrator; the researcher supplies the mapping decisions with appropriate administrator support. Full browser ingestion was verified with four fixed decisions, and separately with an additional real AI-assisted `Ransom.amount` mapping. Incident characteristics and per-cell value review have also been verified in a separate synthetic test.

### 1. Prepare and upload a spreadsheet

Use a synthetic `.xlsx` file for testing. The semantic adapter reads the first worksheet and expects unique, nonempty column headers. Keep an independent original copy because the mapping stage renames the working copy's headers. For a minimal example:

| date | place | alias | participant | amount |
| --- | --- | --- | --- | ---: |
| 2024 | MockTown | MockAlias | P001 | 500 |
| 2024-03 | MockTown | MockAlias | P002 | 700 |

Preserve the source precision (e.g. format a year-month as text in Excel). Use one uploaded dataset at a time. JSON arrays with consistent keys are also accepted by the mapping adapter; the legacy upload UI offers additional formats that are not verified for this new ingestion path.

### 2. Confirm the three core semantic concepts and interviewee number

The researcher, not the AI, decides which source columns represent these concepts:

| Researcher decision | Mapping target | RDF representation |
| --- | --- | --- |
| Incident date | `TraffickingEvent.date` | `schema:startDate` for an event date; `thinx:interviewDate` for an approved interview stand-in |
| Incident location | `Location.name` | Shared place and `hds:LocationAssertion` with `hds:incidentLocation` |
| Trafficker identity | One of `Agent.name`, `Agent.alias`, `Agent.id` | `hds:Actor` with encrypted `foaf:name`, `hds:alias` or `thinx:traffickerRaw` |
| Interviewee number | `Interviewee.id` | Neutral, dataset-scoped `thinx:Interviewee` identifier |

All four decisions must be explicitly present. Select **Not available in dataset** for an unavailable concept rather than guessing. In strict mode the three core concepts must have values; marked mode records explicit missing concepts. The default interviewee policy warns when the number is absent; the administrator may configure it as mandatory. An interviewee number alone does not establish that the person is a victim, witness or reporter.

Select whether the mapped date describes an event or an interview. An interview date can be an explicitly approved stand-in but is not stored as the actual incident date. The pipeline preserves year (`xsd:gYear`), year-month (`xsd:gYearMonth`), date (`xsd:date`) and date-time (`xsd:dateTime`) per value; it does not invent a missing month or day. Unparsed dates require review.

### 3. Request AI suggestions and approve the mapping

The AI mapper may suggest mappings only for remaining columns and non-reserved targets. Inspect each suggestion, correct incorrect assignments and leave irrelevant or unsupported fields unmapped. Confirm the complete mapping explicitly before applying it. AI suggestions are not evidence of semantic correctness.

The generator accepts 33 mapping targets across the 39-field draft schema. PR #10 adds 15 targets: ten coercion flag fields and five further CDM-aligned fields. See the [ontology inventory](docs/ONTOLOGY_INVENTORY.md) for the complete target list. The optional `Ransom.amount` and review-enabled `Attribute.type` fields are supported. Four draft ID fields are not source mappings (IRIs are generated); `Location.role` is replaced by role-specific fields. Non-empty unsupported approved fields are rejected. `date_kind` is mapping control metadata, not a regular source field. Individual AI-assisted value review remains limited to `TraffickingEvent.date` and `Attribute.type`.

The new mapping targets support individual yes/no coercion columns, reported dates, interview mode, interviewee type, victim age and trafficker nationality. The existing interview-place target additionally generates a CDM information-obtained location assertion.

Affirmative coercion flags generate incident characteristic links. Negative or unknown flags do not produce positive assertions; unsupported values are omitted with a warning. Starvation and forced labour currently both produce the broader Abuse characteristic.

Reported dates require full dates. Victim age ranges are generated only for participant or victim interviewees, subject to the source dataset's role definitions. New fields undergo ETL checks and semantic validation, but they are not yet covered by individual AI-assisted value review.

<!-- Ali begin: Extra columns: unmapped columns are kept, encrypted, outside the structure -->
Unmapped columns are not lost. Each filled cell is stored as an encrypted extra field (**thinx:ExtraField**) on its incident, in the restricted graph; only the column heading stays readable. The processing report lists the kept columns, and **sparql queries/demo_extra_columns.rq** counts them per dataset version.
<!-- Ali end: Extra columns -->

The backend binds the approval to the researcher and source fingerprint and returns a decision record ID after applying the mapping. A changed dataset or changed mandatory plan requires a new approval. The approval token expires after 30 minutes.

### 4. Review flagged source values

After applying the approved column mapping, continue to Step 5
and select the configured connection.

For review-enabled manifests:

1. Click **Review flagged values**.
2. Inspect each flagged date or incident characteristic and its local AI suggestion.
3. Approve a supported suggestion, edit it using an allowed alternative, or reject it.
4. Click **Save individual decisions** before publication.

<!-- Ali begin: Review model: the bundled Ollama by default, another address only by explicit setting -->
The suggestions come from the bundled Ollama container. A deployment
that runs Ollama elsewhere names that one host in
`VALUE_REVIEW_OLLAMA_HOST` and the model in `VALUE_REVIEW_MODEL`
(default `llama3.2:3b`), for example in a local
`docker-compose.override.yml`. Flagged values then travel to that host
over plain HTTP, so use it on a private network only. Cloud models are
refused. The first 20 issues get a suggestion.
<!-- Ali end: Review model -->

Missing information cannot be inferred. Dates cannot be assigned
unsupported precision. Original source cells remain unchanged.
The researcher makes the final decision; an AI suggestion alone
does not authorise a correction.

See [Individual researcher value review](#d-t2-individual-researcher-value-review-8-december-2026)
for supported fields and verification evidence.

### 5. Validate and ingest

In the browser, confirm the mapping, select **Apply Mapping to File**, then **Continue to Processing**, **Continue to Export**, and select the target connection. Check the dataset details and click **Confirm dataset details**. Complete the required value review before clicking **Push to AllegroGraph**. The frontend submits the approved mapping record and selected connection to the semantic ingestion API. The backend checks trusted metadata, verifies the pinned ontology, generates RDF, applies the combined SHACL profile and uploads the validated named-graph snapshot. A blocking violation prevents upload; warnings require review. The browser reports validation status and verified upload status separately; successful validation alone is not a database upload.

| API step | Endpoint |
| --- | --- |
| Upload workbook | `POST /api/upload` |
| Retrieve columns and schema | `GET /api/file-columns`, `GET /api/schema` |
| Request suggestions | `POST /api/suggest-mapping` |
| Apply reviewed mapping | `POST /api/apply-mapping` |
| Review flagged values | `POST /api/value-review/suggest` |
| Save individual decisions | `POST /api/value-review/approve` |
| Ingest | `POST /api/push-to-allegrograph` |
| Query | `POST /api/query` |

Use the authenticated API client and the payloads in [docs/SEMANTIC_INGESTION_API.md](docs/SEMANTIC_INGESTION_API.md). Ingestion takes `connection_id`, `decision_record_id` and, for review-enabled manifests, `value_decision_record_id`; consent, namespace and version metadata come from the trusted server-side manifest. A duplicate version is rejected with HTTP 409. Do not delete or overwrite an existing version as a retry strategy.

## Querying data

After a verified upload, select the appropriate connection and use the SPARQL query interface where available, or the authenticated `POST /api/query` endpoint with the query string and explicit `connection_id`. Earlier synthetic browser tests verified incident-oriented Data Viewer rendering (eight incidents, eight interviewees and four locations) after the combined team integration on 8 December. A fresh full-browser E2E run at `29f5a3e` has not been performed.

### Example 1: Incidents, dates and places

The example assumes the synthetic manifest above. Substitute only version graph IRIs to which the user has authorised access.

```sparql
PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>
PREFIX schema: <http://schema.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?incident ?date ?place ?placeId
WHERE {
  GRAPH <https://example.test/dataset/demo/version/1> {
    ?incident a hds:Incident ;
              hds:hasLocation ?assertion .
    ?assertion hds:locationType hds:incidentLocation ;
               hds:standardisedLocation ?placeId ;
               rdfs:label ?place .
    OPTIONAL { ?incident schema:startDate ?date . }
  }
}
```

### Example 2: Shared actor and place identifiers across two versions

The version IRIs below are from the verified synthetic live test. Both versions must be present in the same repository and authorised for the current user. This query compares stable identifiers, not plaintext actor names.

```sparql
PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>

SELECT ?actor ?placeId (COUNT(DISTINCT ?version) AS ?versions)
WHERE {
  VALUES ?version {
    <https://example.test/value-review-A/version/2>
    <https://example.test/value-review-B/version/1>
  }
  GRAPH ?version {
    ?incident a hds:Incident ;
              hds:involves ?actor ;
              hds:hasLocation ?assertion .
    ?assertion hds:locationType hds:incidentLocation ;
               hds:standardisedLocation ?placeId .
  }
}
GROUP BY ?actor ?placeId
HAVING (COUNT(DISTINCT ?version) > 1)
```

Exact-match HMAC lookup across two synthetic versions was verified through a server-side test, without passing a plaintext alias to SPARQL. A production actor-search endpoint is not yet available. Matching identifiers are not proof that two real-world people or places are identical. Both README SPARQL query patterns were independently executed successfully against the synthetic AllegroGraph repository on 8 December 2026, substituting only the relevant version graph IRIs. This does not establish production query authorisation. Cross-repository federation is separate from the verified same-repository, multi-version query.

## Semantic architecture

```mermaid
flowchart TD
  A[Researcher-coded Excel or JSON] --> B[Four explicit mapping decisions]
  B --> C[AI suggestions for remaining columns]
  C --> D[Researcher column mapping approval]
  D --> E[Dataset-bound mapping record]
  E --> V{Value review required?}
  V -->|Yes| R[Detect flagged source values]
  R --> S[Local AI date and vocabulary suggestions]
  S --> T[Researcher approve, edit or reject]
  T --> U[Encrypted version-bound decision record]
  U --> F[RDF generation using accepted values]
  V -->|No| F
  G[Pinned HDS CDM and trusted metadata] --> F
  F --> H[Named graph preparation and SHACL gate]
  H -->|Blocking violation| I[Review feedback; no upload]
  H -->|Validated snapshot| J[AllegroGraph]
  J --> K[Queries against stored RDF]
```

| Component | Role |
| --- | --- |
| Caddy | HTTPS entry point and routing |
| Vue.js / Vite | Researcher interface |
| Flask | Authentication, mapping, ingestion and query APIs |
| Ollama | Optional local AI mapping suggestions |
| RDFLib / pySHACL | Ontology loading, RDF generation and validation |
| AllegroGraph | RDF named graphs and SPARQL |
| FAIR Data Point (FDP) | Dataset metadata discovery; see [FDP guide](docs/FAIR_DATA_POINT.md) |

The active ingestion implementation is `backend/thinx_ingestion_service.py` with the approved mapping adapter, RDF generator, combined validation profile, named-graph pipeline and transport. The previous `processing.ipynb`, `json_creator.ipynb`, `hds_cdm.ttl` and `push_to_allegrograph.py` workflow is not the active semantic ingestion path. Do not use a second direct upload route to bypass approval or validation.

## Ontology inventory

The complete term-by-term inventory, including all HDS declarations and scheme members, THINX-specific terms, external vocabularies, SHACL shapes, sensitivity vocabulary and legacy terms, is in **[docs/ONTOLOGY_INVENTORY.md](docs/ONTOLOGY_INVENTORY.md)**. The inventory distinguishes generated data, declared terms, validation-only terms and proposed or unsupported mappings.

| Component | Count |
| --- | ---: |
| HDS ontology triples | 529 |
| HDS OWL classes | 15 |
| HDS object / datatype / annotation properties | 18 / 29 / 1 |
| HDS SKOS schemes / concepts | 3 / 46 |
| HDS incident characteristic instances | 7 |
| Upstream SHACL node shapes | 34 |
| Combined SHACL triples / node shapes | 1,067 / 56 |
| Mapping schema fields | 39 (33 supported, 1 control, 4 pending ID fields, 1 replaced) |
| Sensitivity ontology triples | 147 |
| Effective runtime sensitivity triples | 160 |
| Effective classification entries | 37 |

The pinned files and their SHA-256 hashes are in [`ontology/hds/manifest.json`](ontology/hds/manifest.json). Both `hds:` and `thinx:` refer to `https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#` in the tested implementation. In this documentation `thinx:` distinguishes local application terms from upstream declarations; it is not a distinct namespace. The namespace alignment is a local design choice pending production governance. Synthetic resource bases are separately configured; the test base `https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/resource/` does not imply published resources or approved identifier ownership.

### Main terms used by the current generator

| Semantic element | Terms |
| --- | --- |
| Incident | `hds:Incident`, `hds:incidentDomain`, `hds:humanTrafficking`, `dcterms:isPartOf` |
| Date | `schema:startDate`, `thinx:dateKind`, `thinx:datePrecision`, `thinx:interviewDate`, `thinx:rawDate` |
| Actor | `hds:Actor`, `hds:Person`, `hds:involves`, `hds:actorType`, `hds:alias`, `foaf:name`, `prov:Agent`, `thinx:Trafficker`, `thinx:traffickerRaw` |
| Actor marking | `hds:sensitivity`, `hds:SensitiveDataInstance` |
| Place | `dcterms:Location`, `schema:location`, `rdfs:label` |
| Location assertion | `hds:LocationAssertion`, `hds:hasLocation`, `hds:locationType`, `hds:incidentLocation`, `hds:standardisedLocation`, `hds:associatedEventOrStage` |
| Interviewee | `thinx:Interviewee`, `thinx:interviewee`, `prov:Agent` |
| Ransom | `thinx:Ransom`, `thinx:ransom`, `thinx:amount`, `thinx:currency`, `thinx:paymentMethod` |
| Optional location categories | `hds:transitLocation`, `hds:birthPlace`, `hds:nationalityCountry`, `hds:associatedWith`, `hds:locationPrecision`, `thinx:interviewPlace`, `thinx:interviewLocation` |
| Optional actor and case fields | `hds:actorType`, `thinx:caseNumber`, `thinx:communicationTool`; protected raw values where required |
| Incident characteristics | `hds:incidentCharacteristic`, `hds:IncidentCharacteristic`, `hds:characteristic`, `thinx:rawIncidentCharacteristic` |
| Reported date | `hds:reportedAt` |
| Interview source | `hds:InformationSource`, `hds:informationSource`, `hds:sourceType`, `hds:hasInformationSource`, `hds:basisOfKnowledge` |
| Victim age range | `hds:VictimGroup`, `hds:ageRange` |
| Information-obtained location | `hds:informationObtainedLocation` |
| Missing information | `thinx:missingConcept` |
| Version / metadata | `dcat:Dataset`, `thinx:DatasetVersion`, `thinx:dataOwner`, `thinx:underConsent`, `dpv:Consent`, `dpv:hasPurpose`, `dpv:Purpose` |
| Restricted graph metadata | `thinx:RestrictedGraph`, `thinx:sensitivityLevel`, `thinx:HighlySensitive`, `dpv:hasPersonalData`, `dpv:hasTechnicalMeasure`, `dpv:hasDataSubject`, `dpv:VulnerableDataSubject` |

`schema:endDate` is part of the validation profile but not yet produced by source date-range transformation. The current generator uses canonical `hds:alias`; the previous provisional alias IRI `https://thinx.example/ns#alias` no longer has a separate classification rule. Legacy event-date properties are not emitted. Previously persisted provisional-namespace graphs require explicit compatibility and protection review before reuse; no migration is claimed.

## Security

THINX handles interview data about human trafficking, so every request to the backend API needs a signed, time-limited Bearer token; only a few endpoints such as login are public. Administrator functions such as user management and debug queries are admin-only. Non-admin users can query and read statistics only through their own authorised AllegroGraph connections. Encrypted values are read only with the data key the user types in, administrators included; the key of a connection is shown once, to its owner. Semantic ingestion requires an administrator, or a repository administrator for their own connections (set under **Users and roles**), and confirmed dataset details. All traffic goes through Caddy over HTTPS, and with `FLASK_ENV=production` the Flask debugger is never exposed.

Sensitive data is protected at three levels. AllegroGraph connection passwords are stored encrypted with `CONNECTION_ENCRYPTION_KEY`. During semantic ingestion, sensitive literal values are encrypted (`enc:v1`, Fernet) with the data key of the connection, and persons, actors and locations receive stable identifiers derived with HMAC from the same key (`DATA_ENCRYPTION_KEY` and `ID_HMAC_KEY` serve connections without a data key), so the same entity gets the same identifier across uploads without the identifier revealing the name. Each field is classified with DPV personal data categories, and sensitive and special-category values are written to a separate restricted named graph per dataset version. Legacy intermediate-file cleanup is implemented, but automatic cleanup of all plaintext working files in the current semantic ingestion workflow has not yet been verified.

The final category-based policy places birth-place and nationality assertions and exclusively sensitive place nodes in the restricted graph without requiring encryption of those location labels. Shared incident/transit place nodes remain queryable; the sensitive association stays restricted. Optional case codes and unmatched raw values are encrypted. This is graph placement, not proof of database access enforcement. See [Data sensitivity](docs/DATA_SENSITIVITY.md).

### Key management

The four secrets in `.env` (`SECRET_KEY`, `CONNECTION_ENCRYPTION_KEY`, `DATA_ENCRYPTION_KEY`, `ID_HMAC_KEY`) are generated once per deployment and are never committed. Whoever runs the deployment is responsible for storing them and keeping an offline backup. If `DATA_ENCRYPTION_KEY` is lost, the encrypted values in the graph can no longer be read. If the data key of a connection changes (or `ID_HMAC_KEY`, for a connection without one), the stable identifiers change and new uploads can no longer be linked to earlier ones. Changing `SECRET_KEY` only logs all users out. Do not share administrator or database passwords in chat; rotate a password if it has been exposed.

### Not yet implemented

Graph-level authorisation inside AllegroGraph (a role that cannot read the restricted graphs) and the final key custody on the EEPA deployment still have to be set up. See [Known limitations](#known-limitations).

### Further reading

- [Data protection](docs/DATA_PROTECTION.md)
- [Data sensitivity and DPV classification](docs/DATA_SENSITIVITY.md)
- [Encryption at rest](docs/SECURITY_ENCRYPTION_AT_REST.md)
- [TLS](docs/SECURITY_TLS.md)
- [Working with real data](docs/SECURITY_REAL_DATA.md)

## Verification

### Independent PR #10 regression verification (12 December 2026)

Tested implementation: `36bc74e`.

| Check | Result |
| --- | --- |
| Backend regression | 316 passed, 1 skipped |
| Subtests | 6 passed |
| Warnings | 153 |
| Backend test duration | 109.48 seconds |
| Ontology loader | 11 passed |
| Ontology loader duration | 4.59 seconds |
| Supported mapping targets | 33 |
| Combined SHACL triples | 1078 |

The skipped test is the opt-in live AllegroGraph test.
These results do not establish live ingestion or full browser
acceptance at `36bc74e`.

### Final PR #10 integration verification (12 December 2026)

Final tested code candidate: `0ee2a70`.

| Check | Result |
| --- | --- |
| Backend regression | 320 passed, 1 skipped |
| Subtests | 6 passed |
| Python dependency warnings | 157 |
| Backend duration | 119.65 seconds |
| Ontology loader | 11 passed |
| Loader duration | 4.01 seconds |
| CDM field tests | 12 passed |
| Separate live AllegroGraph test | 1 passed |
| Live duration | 13.60 seconds |
| Cross-dataset RDF quads | 1164 |
| Browser RDF quads | 657 |
| Browser main / restricted quads | 620 / 37 |
| Combined SHACL triples | 1067 |
| Combined node shapes | 56 |
| Supported mapping targets | 33 |
| Missing-source retry | HTTP 400 |
| Duplicate version | HTTP 409 |

Final live repository: `thinx_team_e2e_deaec911f7ec`.

Browser repository: `thinx_team_browser_6677a9dd5ee7`.

The browser test used local Ollama llama3.2:3b with
15 synthetic source columns and two rows. Four mandatory
column mappings were researcher-controlled and all 11
optional mapping suggestions matched the intended targets.

Individual value review recorded two approvals, one edit
and one rejection. An incorrect Detention suggestion was
corrected to Beating using the synthetic source context.

Read-only revalidation of the same stored browser RDF
confirmed that the actor vocabulary correction removed
one unnecessary warning while retaining the date warning.
The pinned upstream ontology and shapes remained
semantically identical. The repository size remained 657.

The local actor vocabulary permits the victim value for
an explicitly typed VictimGroup, excluding Trafficker
nodes. Existing allowed actor values and warning severity
remain unchanged.

These results concern synthetic data, not production
EEPA ingestion or database-enforced graph permissions.

### PR #10 cleanup regression correction (12 December 2026)

The initial live test at `36bc74e` exposed an HTTP 500 response
when retrying ingestion after successful workspace cleanup.
The missing-source condition now returns HTTP 400 without
reaching the upload transport. A valid duplicate-version
request remains blocked with HTTP 409.

The uploaded workspace spreadsheet is still removed after
verified ingestion. Failed uploads retain the source for retry.

| Check | Result |
| --- | --- |
| Final backend regression | 317 passed, 1 skipped |
| Subtests | 6 passed |
| Warnings | 157 |
| Backend duration | 110.29 seconds |
| Ontology loader | 11 passed |
| Loader duration | 3.96 seconds |
| Separate live AllegroGraph test | 1 passed |
| Live test duration | 12.43 seconds |
| Missing-source retry | HTTP 400 |
| Duplicate version | HTTP 409 |
| Synthetic dataset versions | 2 |
| Stored RDF quads | 1164 |
| Shared actor / location identifiers | 1 / 1 |
| Distinct interviewee identifiers | 2 |
| HMAC actor search results | 2 / 2 / 0 |

Repository: `thinx_team_e2e_ba935144d676`.

The live test used synthetic data and mocked AI column
suggestions. It verified actual AllegroGraph transport,
cross-dataset queries, stable identifiers and restricted alias
placement, not real AI inference or production readiness.

### Final regression and live verification (9 December 2026)

Tested committed snapshot: `29f5a3e`. See [E2E verification](docs/E2E_VERIFICATION.md) for the full evidence and exact scope.

| Check | Result |
| --- | --- |
| Backend regression | 298 passed, 1 opt-in live test skipped, 145 warnings, 6 subtests passed |
| Ontology loader (separate run) | 11 passed |
| Live ingestion pytest (separate opt-in run) | 1 passed |
| Cross-dataset ingestion | 2 versions, 2 incidents, 1 shared actor, 1 shared place, 2 interviewees, 1,164 quads |
| HMAC exact / normalised / nonmatch search | 2 / 2 / 0 matches; no plaintext in SPARQL |
| Duplicate version upload | HTTP 409 |
| Separate optional-field privacy repository | 669 quads (633 main / 36 restricted); 4 sensitive location assertions restricted, 0 in main |
| Shared location identifier and corrected cross-graph ASK | PASS; 669 quads unchanged |

The supplemental privacy checks used temporary local test scripts; they are not an additional committed pytest pass. All final live checks used a local test administrator and synthetic data. A subsequent browser acceptance test on snapshot `b74d085` (same tested implementation) verified semantic ingestion, 666 stored quads, optional ETL fields, restricted graph placement, SPARQL joins and Data Viewer statistics. Frontend navigation/session observations remain open; see E2E verification.

### Earlier regression and live verification (8 December 2026)

| Check | Result |
| --- | --- |
| Backend regression | 280 passed, 1 intentionally skipped, 121 warnings, 6 subtests passed |
| Ontology loader | 11 passed |
| FDP regression subset | 7 passed (included in backend total) |
| Value review datasets / versions | 2 / 3 |
| Individual researcher decisions | 18 (5 approve, 1 edit, 12 reject) |
| Value review RDF quads | 1,919 (1,889 normal / 30 restricted) |
| Live FDP catalogs / THINX datasets / distributions | 4 / 2 / 2 |
| FDP TLS verification | Enabled and verified |
| README SPARQL examples | Both passed with synthetic graph URIs |
| Frontend build and browser FDP discovery | Passed |

The skipped test requires explicit opt-in for live AllegroGraph
ingestion. Independent live ingestion tests were performed
separately. Remaining warnings concern dependency deprecations
and namespace inspection.

### Earlier isolated browser/API verification (7 December 2026)

| Check | Result |
| --- | --- |
| Backend regression after connection ownership fix | 265 passed, 1 skipped, 111 warnings; 6 subtests passed |
| Earlier ontology loader suite (separate run) | 11 passed |
| Dataset versions / distinct incidents | 3 / 8 |
| Distinct actor / location / interviewee identifiers | 4 / 4 / 8 |
| Stored RDF statements (version / restricted graphs) | 1,848 (1,840 / 8) |
| Real local AI mapping | `llama3.2:3b`, HTTP 200; `ransom_amount` → `Ransom.amount` |
| Semantic validation on successful uploads | 0 violations, 0 warnings, 0 info |
| Sequential duplicate / invalid mapping protection | HTTP 409; six invalid requests rejected |
| Connection ownership | Four endpoints corrected; non-admin rejection and admin access verified |

See [E2E verification and handover](docs/E2E_VERIFICATION.md) for detailed evidence, test scope and limitations. The three-dataset test used an isolated synthetic repository; the actor and location matches do not establish real-world entity identity.

### Earlier candidate regression and live ingestion evidence

Evidence from the earlier local regression environment on 7 December 2026:

| Check | Result |
| --- | --- |
| Pinned ontology loader | 11 passed |
| Backend regression | 259 passed, 1 opt-in live test skipped by default; 6 subtests passed |
| Semantic profile subset (included in the backend total) | 35 passed |
| Mixed-date Excel acceptance (included in the backend total) | 5 rows, 4 RDF datatypes; mocked final transport |
| Live local AllegroGraph acceptance | 1 passed separately |
| Dataset versions / distinct incidents | 2 / 2 |
| Shared actor / place IDs | 1 / 1 |
| Distinct interviewee IDs / location assertions | 2 / 2 |
| Total uploaded quads | 1,158 (579 per version, including 1 restricted quad per version) |
| HMAC exact / normalised / nonmatch search | 2 / 2 / 0 matches |
| Duplicate version upload | HTTP 409 |

Live repository: `thinx_doruk_e2e_61cd83f66207`. First upload payload SHA-256: `f38728ec465ac35dc972fe20c015547164371966b9da89fdd1d4b528ca0c15e9`. The tests verified source mapping approval, the shared actor model, year dates, encrypted alias placement and stable identifier matching. The mixed-date test separately checked all four datatypes through the Excel-to-validation path. Mocked AI tests verify the mapper's restricted input contract, not model accuracy.

For a local development environment with the backend requirements, pytest and root-level ontology bundle available on the Python path:

```sh
# From repository root (Linux/macOS)
export PYTHONPATH="$PWD:$PWD/backend"
python -m pytest -q tests/test_hds_cdm_loader.py
(cd backend && python -m pytest -q)
```

For Windows PowerShell set `$env:PYTHONPATH = "$($PWD.Path);$($PWD.Path)\backend"` and run the same pytest commands from the respective directories. These are source-level test instructions; the recorded results were obtained in the team's isolated Docker regression environment. The opt-in live test requires explicit local test credentials, a fresh dedicated synthetic repository and a test flag; do not run it against a real dataset. See `backend/tests/test_thinx_ingestion_api.py` for its safety checks.

The earlier FDP boolean-return test was replaced by seven assertion-based regression tests. Live EEPA FDP metadata retrieval was independently verified with TLS verification enabled. RDFLib deprecation warnings also remain.

## Known limitations

- The official merged CDM is pinned and tested. Local extension terms and production resource URI ownership require governance review; legacy provisional-namespace graphs have not been migrated or verified.
- The current ingestion manifest blocks real EEPA ingestion. The final deployment, trusted metadata and production namespace must be agreed and verified by the team.
- Earlier synthetic browser workflows, including incident detail rendering, were verified; a fresh final-commit browser run remains outstanding. The generator supports 33 targets; four draft ID fields remain unsupported as source mappings, one role field was replaced, and date-range transformation is not implemented.
- Individual value review covers `TraffickingEvent.date` and `Attribute.type` only. Extending it to the newly supported CDM fields and coercion flag columns remains future work.
- Starvation and forced labour currently share the Abuse RDF characteristic. Preserving their distinct meanings remains future work.
- Shared workspace isolation, actual graph-level authorisation and production actor-search integration are pending; the live tests use synthetic data and a local test administrator.
- A mapping updates the workspace file in place. A separate immutable raw-data archive and atomic concurrent version protection have not been implemented. Upload verification checks graph counts, not full remote content equality.
- Stable IDs depend on a consistent resource base, key and scope; source-local actor IDs and interviewee numbers are dataset-scoped. Normalised names/aliases and location names are not reliable real-world entity resolution. Row-index incident identifiers are stable only with the same version and row ordering.
- Live EEPA FDP catalog, dataset and distribution metadata discovery has been verified with TLS enabled. Final metadata publication, distribution contact points and access to restricted research datasets remain outstanding. No general FAIR-OLR compliance certification is claimed.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `.env` validation error | Set required variables from the template; do not use placeholder keys. |
| HTTPS unavailable | Check `docker compose ps`, Caddy logs and port availability; follow the TLS guide for local CA trust. |
| Database connection refused | Check AllegroGraph logs, internal host `allegrograph`, port and credentials. |
| Repository creation HTTP 500 | Inspect AllegroGraph logs and `docker compose exec allegrograph df -h /dev/shm`. On 9 December the older 1 GiB local container had 181 MiB available but needed about 294 MiB for another repository. The tracked Compose file sets `shm_size: 8gb`; verify actual container settings and available resources before planned recreation. Avoid deleting repositories or volumes. |
| AI model unavailable | Check full profile, `OLLAMA_HOST` and installed model list. |
| Mapping rejected | Recheck mandatory decisions, supported targets, source fingerprint and approval expiry. |
| HTTP 422 | Review the validation report and resolve blocking issues. |
| HTTP 409 | The version already exists; inspect it before creating a new version. |
| HTTP 503 | The trusted ingestion manifest is not configured. |
| HTTP 502 | Inspect repository state before retrying; transport failure can occur after writing. |

For routine operations:

```sh
docker compose ps
docker compose logs --tail=100 backend
docker compose --profile full stop
docker compose --profile full up -d
```

Do not use `docker compose down -v` to troubleshoot: it deletes volumes. For backups and administration see the administrator guide and current team deployment procedures; verify the actual storage mounts before changing or recreating a database container.

## Further documentation

- [Ontology inventory](docs/ONTOLOGY_INVENTORY.md) — complete version-specific reference.
- [Semantic ingestion API](docs/SEMANTIC_INGESTION_API.md) — developer payload and validation contract.
- [Deployment notes](thinx_deployment.md) and [Administrator guide](ADMIN_GUIDE.md) — operational background; older HTTP access and setup commands are superseded by the Caddy configuration above.
- [User guide](USER_GUIDE.md) and [Quick start](QUICK_START.md) — interface background; some instructions predate the tested semantic workflow. Use this README for the current synthetic ingestion flow.
- [E2E verification and handover](docs/E2E_VERIFICATION.md) — observed regression, browser, SPARQL and AI test evidence.
- [AI Smart Mapper](docs/AI_MAPPER.md), [FAIR Data Point](docs/FAIR_DATA_POINT.md) and [Architecture](docs/ARCHITECTURE.md) — component documentation.
- [Documentation index](docs/README.md).

## Project background and license

THINX is a research prototype developed in the Data Science in Practice course at Leiden University, focusing on human trafficking and migration research. We acknowledge the FieldLab team, research partners and the HDS CDM maintainers. See [LICENSE](LICENSE) for the application license and [the vendored HDS license](ontology/hds/LICENSE) for the ontology bundle.

## Researcher review and dataset revision verification

The ingestion workflow displays source processing warnings alongside
SHACL validation feedback. Researchers can identify flagged source
rows without automatic correction of source values.

Live synthetic browser tests verified that blocking violations
prevent publication, non-blocking warnings allow validated ingestion,
and researcher-corrected datasets can be published as separate
versions while preserving earlier version statement counts and
stable shared identifiers.

See [E2E verification evidence](docs/E2E_VERIFICATION.md) for the
test results and remaining scope limitations.

## D-T2: Individual researcher value review (8 December 2026)

The limited value-level review workflow supports incident dates and
seven pinned HDS incident characteristic concepts.

For synthetic testing:

1. Set `value_review_required: true` in the trusted ingestion
   manifest.
2. Ensure the local Ollama model `llama3.2:3b` is available.
3. Upload the original spreadsheet and approve the column mappings.
4. Map an applicable incident characteristic column to `Attribute.type`.
5. In Step 5, select the configured connection and click
   **Review flagged values**.
6. Inspect each original value and AI suggestion.
7. Approve, edit or reject each flagged value individually.
8. Click **Save individual decisions**, then publish the validated RDF.

For a revision, the administrator configures a distinct version URI
and corresponding metadata. Review and approval are bound to that
version and source snapshot.

Only accepted corrections and semantic links are applied to flagged
values. Already recognised vocabulary values remain valid.
Missing information is not inferred. Original source cells remain
unchanged.

Decision records contain the researcher identity, timestamp, source
and mapped fingerprints, dataset/version binding, original value,
AI suggestion and final decision. Records are encrypted at rest
using the existing application encryption mechanism.

Incident characteristic links are stored in the restricted graph.
Original characteristic values are encrypted.

### Value review verification

| Check | Result |
| --- | --- |
| Synthetic datasets | 2 |
| Published dataset versions | 3 |
| Individual decisions | 18 |
| Approve / edit / reject | 5 / 1 / 12 |
| Normal / restricted RDF quads | 1889 / 30 |
| Total RDF quads | 1919 |
| Backend regression | 274 passed, 1 skipped |
| Ontology loader | 11 passed |
| Frontend build | Passed |

The earlier dataset version's graph counts and sorted SPARQL
result fingerprints remained unchanged after revision.

This is a limited, synthetic, administrator-only implementation.
Individual AI-assisted review of the additional PR #10 fields and
yes/no coercion flags remains future work.
Comprehensive vocabulary harmonisation, arbitrary date correction,
automatic version provisioning, production access controls and
real-data ingestion remain outside the verified scope.

See [E2E verification](docs/E2E_VERIFICATION.md) for detailed evidence.
