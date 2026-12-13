# THINX — Synthetic E2E verification and integration handover

**Latest final verification:** [9 December 2026](#final-official-cdm-and-live-semantic-verification-9-december-2026), tested commit `29f5a3e`. Earlier sections retain historical candidate, browser and FDP evidence; pending items are relative to their original dates.

**Date:** 7 December 2026  
**Branch:** `Doruk-DT-integration`  
**Tested integration baseline:** `845099ad4d8683f1e391b4509c87355bf1758a4d` (the isolated runtime was assembled from the tested frontend and backend files, not a fresh checkout of this final commit).  
**Scope:** local, synthetic data only. This record summarises observed test outputs, not a production-readiness certification.

## Implementation traceability

| Change | Commit |
| --- | --- |
| HDS candidate alignment and semantic ingestion | `32be446edd348b21f9898712f6d68aca6764dd19` |
| README and ontology inventory | `ff66e20` |
| CDM-aware Data Viewer statistics | `335832f` |
| Tested frontend integration | `a53a51d` (frontend snapshot `d6a9d3c`, trailing whitespace cleaned) |
| Connection ownership enforcement and regression tests | `845099a` |

The bundled HDS ontology and SHACL shapes are pinned to `a43b22cb8adb5b7d7dd87fa93d6d86fa91df8a7a` (Thinx extension candidate). The pin is not yet an approved upstream release. See `ONTOLOGY_INVENTORY.md` for the model and supported-field inventory.

## 1. Fresh isolated deployment

An isolated Windows Docker Compose deployment was built from the integration branch, with separate container names, volumes and network. Caddy, Flask, Vue, AllegroGraph 8.0.1 and Ollama 0.12.3 started successfully. Existing development containers and volumes were preserved. HTTP redirected to HTTPS (308); the HTTPS frontend returned 200 and `/api/health` reported healthy. The deployment's local Caddy CA was trusted in the Windows current-user store. Windows curl initially failed because Schannel could not determine certificate revocation status; the local test used `--ssl-revoke-best-effort` with the exported CA, not `-k`. This is not a public TLS or production deployment verification.

The browser frontend built successfully, and the synthetic administrator account and dedicated repository `thinx_doruk_browser_e2e` were created. No production credentials, real records or production repositories were used.

## 2. Researcher-approved mapping and ingestion

Three synthetic workbooks were used, with distinct source headers and dataset scopes. All four semantic decisions were explicit: incident date, incident location, trafficker identity and neutral interviewee number. The same canonical mapping targets were used for the different headers. Each dataset had a distinct version IRI, an original-source SHA-256 fingerprint and fictional consent/owner/purpose metadata in a trusted local manifest.

| Dataset | Rows | Source headers | Mapping route | Version graph | Restricted graph | Total statements |
| --- | ---: | --- | --- | ---: | ---: | ---: |
| A | 4 | incident_date, incident_location, trafficker_alias, interviewee_number | Browser upload; authenticated API mapping and ingestion | 634 | 4 | 638 |
| B | 2 | event_year, event_place, suspect_alias, participant_id | Full browser workflow; no AI needed | 600 | 2 | 602 |
| C | 2 | incident_year, event_location, actor_alias, participant_number, ransom_amount | Full browser workflow; real local AI for remaining column | 606 | 2 | 608 |
| **Total** | **8** | | | **1,840** | **8** | **1,848** |

Counts are stored statements/quads across named graphs, including repeated ontology and metadata statements, not counts of unique facts in the union graph. The three version IRIs are `https://example.test/browser-dataset/version/1`, `https://example.test/browser-dataset-b/version/1`, and `https://example.test/browser-dataset-c/version/1`.

Dataset A's source SHA-256: `d04174ffac72a589503c4e60c68904f4b1c900c42e224fe3750359a3501933d2`. Dataset C's source SHA-256: `5198427f7885256f0f97fde02fc284edb608736b5bf3ae54710225bd92acb34f`. Dataset B's mapped workbook SHA-256: `22e3a445f23857db875eff42c984f77f298e1495eb244b2fca3a6a7c0cb41bc1`.

All three successful ingestion results reported zero SHACL violations, warnings and informational issues. Dataset A's and C's workbook values were independently compared before and after mapping; no value changes were found. Dataset B's mapped workbook was archived before Dataset C replaced the active workspace. This manual backup is not an implemented immutable archive feature.

## 3. Real local AI test

Ollama model: `llama3.2:3b`, digest `a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72`, approximately 2 GB. The browser displayed the four fixed mappings and a reviewable suggestion for `ransom_amount` → `Ransom.amount`. The researcher approved the mapping before ingestion. The Ollama log recorded `POST /api/generate`, HTTP 200, 16.909449884 s, at 19:12:11 (container log time). Live SPARQL independently verified two ransom values (750 and 1250), both `xsd:decimal`, associated with two incidents in Dataset C. Original row values were unchanged. No currency was inferred. This is one successful real model case, not a general model-accuracy benchmark.

## 4. Interoperability and stable identifiers

An independent named-graph SPARQL query on A+B found 2 versions, 6 incidents, 3 distinct actors, 3 canonical locations and 6 interviewees. Exactly one actor identifier and one location identifier were shared across the two versions; no interviewee identifier was shared. The fixture intentionally used `MockAlias` and ` mockalias `, a shared `MockTown`, and repeated source-local participant numbers. The final A+B+C query independently found 3 versions, 8 incidents, 4 distinct actor identifiers, 4 canonical location identifiers and 8 distinct interviewee identifiers.

The browser Data Viewer showed 4 → 6 → 8 incidents, 2 → 3 → 4 locations and 638 → 1,240 → 1,848 stored statements. Victims remained zero, consistent with neutral interviewee classification. The old victim-oriented detail table still reports “No data found”; the summary counts work, but incident detail rendering remains pending.

The identifier matches demonstrate consistent synthetic normalisation and scoping, not real-world identity resolution. The test is same-repository, multi-version interoperability, not cross-repository federation.

## 5. Rejection and integrity tests

All tests below used the isolated synthetic environment. No existing dataset version was deleted.

| Test | Observed result |
| --- | --- |
| Sequential duplicate Dataset B ingestion | HTTP 409, dataset version already exists |
| Missing researcher approval | HTTP 403 |
| Missing incident date (strict mode) | HTTP 400 |
| Changed fixed mapping | HTTP 400 |
| Invalid approval token | HTTP 400 |
| Missing decision record | HTTP 400 |
| Stale Dataset A approval with Dataset B active | HTTP 400 |

After these negative tests, the mapped Excel SHA-256, decision record count (2), and repository statement counts were unchanged (1,240 total; Dataset B 600 version + 2 restricted). Count equality does not prove complete remote graph equality, and concurrent duplicate protection was not tested.

## 6. Connection ownership and regression evidence

A non-admin test account without connections was denied access to admin user listing, workspace columns and preview, mapping application and ingestion (HTTP 403). Explicit access to another user's statistics/data connection returned 404. Before the fix, omission of a connection ID let the non-admin requests to statistics, data and query return HTTP 200 via the global active connection. The active-connection endpoint also required correction. The fix reused the existing ownership-aware `chosen_connection()` helper in all four endpoints.

After the fix, live tests returned 400 for statistics, data and query without an owned connection, and 404 for the active-connection endpoint. Admin browser summary access still worked. Three new regression tests cover implicit access, explicit foreign connections, and continued admin access. Commit `845099a` contains this fix and tests. The change addresses connection ownership, not graph-level authorisation or inference protection.

| Test run | Recorded result |
| --- | --- |
| Backend suite after ownership fix (7 Dec) | 265 passed, 1 skipped, 111 warnings, 6 subtests passed; 53.22 s |
| Ontology loader suite (earlier candidate run) | 11 passed |
| Earlier separate live ingestion test | 1 passed; two synthetic versions, 1,158 quads |
| Fresh browser/API integration | Three successful uploads; independently verified 1,848 quads |

The 265 backend and 11 ontology loader passes are from separate runs, not a single 276-test execution. The FDP test returned a boolean instead of asserting success; its apparent pass is not evidence that an FDP is functioning. RDFLib deprecation warnings remain. The live test was skipped in the last backend run and was exercised separately earlier.

## 7. Remaining work and handover

- **Agata / frontend:** replace the victim-based detail table with incident-oriented rendering; agree backend response requirements if needed. The source-column reload button currently resets decisions and has little visible feedback; source columns already load on upload. Update the obsolete `hds_cdm.ttl` UI description and misleading legacy schema labels.
- **Ali / ETL:** integrate the remaining draft fields and verify supported mappings; seven target fields generated RDF in this earlier test. Date-range transformation is not implemented.
- **CDM team:** obtain review/merge of the Thinx extension and date precision changes; repin exact approved upstream bytes and rerun tests. The current candidate is usable for synthetic testing only.
- **Emre / security:** review the connection-ownership fix; verify actual graph-level access controls, restricted query access, least-privilege repository credentials, and deployment security. Shared-workspace operations remain admin-only; per-researcher workspace isolation is not implemented.
- **Team / EEPA and FDP:** verify real deployment, approved metadata, dataset/distribution discovery, permissions, production namespace and consent requirements before enabling real data. The ingestion manifest deliberately enforces synthetic-only local ingestion. No production readiness, full GDPR compliance or general FAIR compliance is claimed.
- **Final integration:** update final docs and run regressions on the agreed integrated commit after outstanding changes; coordinate the single official VODAN PR with the team.

## 8. Demo evidence to retain locally

Retain screenshots of the four fixed mapping decisions, the AI suggestion for the fifth column, successful semantic validation/upload, and final Data Viewer counts. Retain the PowerShell aggregate SPARQL output, Ollama inference log line and regression summary. Do not commit credentials, `.env`, user/connection stores, raw workbooks, local CA files, or unrestricted logs. The recorded values in this document are synthetic or aggregate only.

## Final scope alignment: researcher feedback and dataset revisions

### Researcher-facing source issue reporting

The existing ingestion API returns processing warnings identifying
source data rows, affected concepts and safe explanatory messages.
The frontend now displays these warnings in a Researcher Review
Report alongside the SHACL validation report.

No automatic source value correction is performed. Researchers
are instructed to review their original spreadsheet and submit
corrections as a new dataset version.

The frontend production build succeeded with 103 modules transformed.

### Live negative validation test

A dedicated synthetic AllegroGraph repository was used:
thinx_doruk_final_scope.

A synthetic dataset containing an unreadable incident date was
submitted with deliberately missing consent metadata.

Results:

- SHACL violations: 1.
- SHACL warnings: 1.
- Upload blocked.
- Independent repository verification: 0 statements.
- Original demonstration repository: 1,848 statements, unchanged.

The existing consent and security policies were not weakened.

### Live non-blocking warning test

After restoring valid synthetic consent metadata, the same approved
dataset was submitted again.

Results:

- SHACL violations: 0.
- SHACL warnings: 1.
- Validated upload succeeded.
- Researcher Review Report identified data row 1 and the unreadable date.
- No structured incident date was invented.
- The raw date was retained in the restricted graph with an encryption marker.

### Researcher-corrected dataset version

The synthetic source date was manually corrected from Spring 2024
to 2024-04. The corrected spreadsheet was approved and submitted
under a new dataset version URI with the same dataset scope.

Results:

| Metric | Version 1 | Version 2 |
| --- | ---: | ---: |
| Version graph statements | 573 | 575 |
| Restricted graph statements | 2 | 1 |
| Total statements | 575 | 576 |
| SHACL violations | 0 | 0 |
| SHACL warnings | 1 | 0 |

Independent SPARQL verification confirmed:

- Two separately stored dataset versions.
- Version 1 statement counts remained unchanged.
- Version 1 retained its protected raw date.
- Version 2 contained 2024-04 as xsd:gYearMonth.
- Actor, location and interviewee identifiers remained stable.
- Incident identifiers were distinct between versions.
- Combined test repository: 1,151 statements.
- Original demonstration repository: 1,848 statements.

### Final regression results

- Backend regression snapshot: 265 passed, 1 skipped.
- Ontology loader: 11 passed.
- Six backend subtests passed.
- Frontend build and browser verification passed.

The backend run reported 111 warnings, including dependency
deprecations and an existing FDP test returning a boolean instead
of asserting its result. These results do not establish live FDP
connectivity.

### Scope alignment and remaining limitations

This implementation provides researcher-controlled column mapping,
approval records, source issue reporting and versioned RDF ingestion.

At this earlier verification stage, individual AI-assisted vocabulary
value approval and application of approved vocabulary corrections
were not implemented. This limitation was subsequently addressed
for a limited set of fields in the value review implementation
documented below.

Automatic EPAS batch retrieval, broader ETL field coverage,
production consent metadata and production-level access controls
remain outstanding.

Version preservation was verified through statement counts and
selected semantic assertions, not full graph content equivalence.
The encryption marker check does not constitute a complete
cryptographic or access-control audit.

All verification used synthetic data only.

## D-T2 individual value review — final synthetic evidence

Verification completed on 8 December 2026.

Development branch: `Doruk-DT2-value-review`.
Integration baseline: `cc4418c`.
Dedicated repository: `thinx_doruk_value_review`.

### Implementation

- Detection of unreadable dates and unknown vocabulary values.
- Real local Ollama `llama3.2:3b` per-cell suggestions.
- Source-supported date normalisation with precision checks.
- Allowlisted links to seven pinned HDS incident characteristics.
- Individual researcher approve, edit and reject decisions.
- Encrypted dataset-bound review and decision records.
- Accepted values applied during validated RDF generation.
- Original spreadsheet values retained.
- Mandatory review gate for review-enabled manifests.
- Browser interface in Step 5 of the existing workflow.

### Real AI behaviour and researcher intervention

The model successfully suggested:

- 15 April 2024 -> 2024-04-15.
- May 2025 -> 2025-05.
- 20 June 2025 -> 2025-06-20.
- Mobile phone taken away -> Phone confiscation.

Incorrect suggestions were also observed, including Detention
for Physical assault and Unknown source code.

The researcher selected an alternative concept in the synthetic
edit scenario and rejected unsupported suggestions. The incorrect
Detention suggestion was excluded from Dataset A version 2.

Missing values received no AI correction. Spring 2024 was left
unmapped under the supported date-normalisation policy.

### Browser and AllegroGraph results

| Version | Normal graph | Restricted graph | Total |
| --- | ---: | ---: | ---: |
| A-v1 | 636 | 10 | 646 |
| A-v2 | 640 | 12 | 652 |
| B-v1 | 613 | 8 | 621 |
| Total | 1889 | 30 | 1919 |

| Version | Approve | Edit | Reject | SHACL violations | SHACL warnings |
| --- | ---: | ---: | ---: | ---: | ---: |
| A-v1 | 0 | 0 | 7 | 0 | 3 |
| A-v2 | 3 | 1 | 3 | 0 | 1 |
| B-v1 | 2 | 0 | 2 | 0 | 0 |

All three browser uploads reported verified RDF ingestion.

Independent SPARQL checks confirmed:

- Dataset A-v1 retained only its originally valid structured date.
- Dataset A-v2 contained 2024-04-15 (xsd:date),
  2025-03 and 2025-05 (xsd:gYearMonth).
- A-v2 contained Phone confiscation and Beating links.
- A-v1 contained no incident characteristic links.
- A-v2 characteristic links were in the restricted graph only.
- Dataset B contained the approved date and Phone confiscation.
- Dataset B retained the already valid Detention concept.
- Missing date and interviewee values were explicitly marked.
- Missing characteristic values remained unmapped.

### Version preservation and source integrity

A-v1 normal graph: 636 statements.

Sorted SPARQL result SHA-256:
5720cdf6494e0a69017e49a5799de950c8b94eccba47f22b859616e8d18f617d

A-v1 restricted graph: 10 statements.

Sorted SPARQL result SHA-256:
416879285e2ee65a34a9047ada58ecd4d9cde2f3811642d5cbd791d3b6ca0493

Both graph counts and result fingerprints remained unchanged
after the later uploads.

The original and mapped Excel data rows were compared directly.
All original values and original source SHA-256 fingerprints
remained unchanged.

### Researcher accountability

Three encrypted decision records were independently loaded
and checked for version binding, researcher identity, timestamp
and the expected decision counts.

Total: 18 decisions, including five approvals, one edit and
twelve rejections.

Standalone smoke tests also rejected incomplete decisions,
foreign researcher/version records, changed dataset fingerprints,
invented dates and invalid vocabulary concepts.

### Regression evidence

- Backend: 274 passed, 1 skipped, 122 warnings,
  6 subtests passed in 59.48 seconds.
- Ontology loader: 11 passed in 3.04 seconds.
- Semantic profile subset: 41 passed.
- New value review API subset: 3 passed.
- Frontend build: 103 modules, 2.65 seconds.
- HTTPS backend health check: passed.

The final regression snapshot was assembled from the integration
baseline and the modified backend files. Live browser verification
used the corresponding files in a separate Docker environment.

The FDP boolean-return warning remains. No live FDP deployment
claim follows from the backend regression.

### Scope and remaining limitations

This verification supports the D-T2 mechanism for incident dates
and incident characteristics, not comprehensive vocabulary
harmonisation across all CDM fields.

Date edits are restricted to supported source-derived candidates.
Additional independently verified information requires a revised
source dataset. Missing values are never inferred.

Version provisioning remains administrator-managed. Review records
are version-bound and are not automatically transferred across
arbitrary dataset revisions.

The feature is limited to synthetic, administrator-only ingestion.
Restricted graph placement and encrypted records do not establish
complete production graph authorisation, cryptographic assurance,
GDPR compliance or readiness for real EEPA data.

The pinned HDS candidate still requires final upstream alignment.

## FDP endpoint and metadata parser correction

Verification date: 8 December 2026.
Development branch: Doruk-FDP-fix.
Integration baseline: 4ef2c11.

### Identified defects

- The former FDP hostname did not match the TLS certificate.
- The certificate contained fairdp.eepa.be and fairdp.eepa.eu.
- The canonical FDP identifier was https://fairdp.eepa.be.
- The dataset parser incorrectly assumed that the first
  JSON-LD node represented the requested dataset.
- The previous pytest test returned booleans rather than
  enforcing successful outcomes through assertions.

### Implemented corrections

- Updated the default FDP endpoint to https://fairdp.eepa.be.
- Selected dataset nodes using their exact identifier and
  DCAT Dataset type, independently of JSON-LD node order.
- Replaced the misleading test with seven deterministic tests.
- Updated the frontend FDP link and FDP documentation.
- Retained TLS certificate verification.

### Live verification

Four EEPA catalogs were retrieved successfully.

The THINX catalog contained two datasets:

| Dataset | Distribution | Metadata | Access URL | Contact point |
| --- | --- | --- | --- | --- |
| Sandbox | Sandbox | PASS | Present | Absent |
| KS | KS01 | PASS | Present | Absent |

Both distribution metadata requests returned HTTP 200.
No direct download URL was present in either distribution.

Distribution-level contact information remains an item
for the metadata owner to review.

No research dataset contents were downloaded or modified.
No FDP metadata was written by these tests.

### Final regression

- Backend: 280 passed, 1 skipped, 121 warnings.
- Six subtests passed.
- Runtime: 58.50 seconds.
- FDP regression subset: 7 passed.
- Previous FDP boolean-return warning eliminated.
- Remaining warnings concern RDFLib deprecations and
  XSD namespace inspection.
- The skipped test is the explicitly opt-in live
  AllegroGraph ingestion test.

The live FDP metadata tests establish connectivity and
metadata discovery, not access to restricted research
data, metadata publication or general FAIR compliance.

## README query verification (8 December 2026)

Both SPARQL examples were extracted directly from README.md
and executed against the dedicated local synthetic repository
thinx_doruk_value_review.

Only the example version graph IRIs were substituted.

Example 1 returned four distinct incidents from Dataset A
version 2, including three structured dates and one incident
without an inferred date.

Example 2 returned one shared actor/place identifier pair
across Dataset A version 2 and Dataset B version 1.

The checks were read-only and did not modify any graph.

These results establish the correctness of the documented
query patterns for the tested synthetic datasets. They do
not establish production authorisation, real-world entity
resolution or federated cross-repository query support.

## Combined team integration verification (8 December 2026)

Implementation commit: a511a88.

Integrated contributions:
- Emre's Security README update (7a0d8de).
- Agata's incident-based Data Viewer (f47ce13).
- Statistics API compatibility corrections.
- Separate incident and interview date display.

Regression results:
- Backend: 280 passed, 1 skipped, 131 warnings.
- Six subtests passed.
- Statistics and authorisation subset: 6 passed.
- Ontology loader: 11 passed.

Live browser verification against thinx_doruk_browser_e2e:
- 8 interviewees.
- 8 trafficking events.
- 4 distinct locations.
- 1848 RDF statements.
- All eight incident rows displayed.
- Mixed date precision displayed correctly.
- Previous empty Data Viewer issue resolved.

The interview-date column was displayed, but a populated
stand-in value was not tested in this browser session.

The existing synthetic E2E environment was used.
This does not establish production deployment readiness.

Pending: final CDM repinning, namespace alignment,
consent policy confirmation and remaining ETL integration.

## Combined upstream CDM candidate verification (8 December 2026)

A local combined CDM candidate was constructed from:

- Upstream main: 137664eb5ade09ea2b5fe9c94c5b1e365cea480b
- PR #2: d6dcad20eaa1c68bc0a52c16396301c26f2538ad
- PR #3: 67fcb8c8cbbf1cfaecfbf3eae0f9e0ba53edf1e6
- Local combined commit: c1a8305a1b6d8bedb3ffdd3521bdf0b0904b83f8

Both PRs merged locally without conflicts.

Comparison with the currently pinned HDS CDM candidate:
- Ontology: 529 triples in each graph.
- SHACL shapes: 670 triples in each graph.
- Both RDF graph comparisons returned isomorphic=True.
- Normalized LICENSE text was identical.
- File hashes differed, but no RDF graph differences were found.

Combined upstream CDM regression:
- 45 tests passed.
- 172 subtests passed.
- 1 warning.
- Execution time: 28.59 seconds.

The existing pinned ontology and SHACL graphs are semantically
equivalent to this combined candidate.

No runtime ontology changes were necessary at this stage.
The local candidate does not constitute an approved upstream release.
Final repinning remains pending official upstream integration.

## Optional ETL and consent-owner integration (9 December 2026)

Implementation commits:
- Ali ETL upstream branch: a3bebbcb04e5a87d78a473ce3a47ea9f640ba8ba.
- ETL integration: 749b8ab.
- Optional mapping API verification: 2871a22.
- Consent-owner consistency: 98b5970.

The ETL generator now supports 18 mapping targets, including
10 additional optional targets.

Verification:
- Ali optional ETL tests: 9 passed.
- Optional mapping API test: 1 passed.
- All 10 new optional targets passed through the approved
  mapping API and dataset-bound ETL input.
- Consent-specific regression: 13 passed.
- Full backend regression: 295 passed, 1 skipped,
  145 warnings and 6 subtests passed.
- Full backend execution time: 96.03 seconds.
- Ontology loader: 11 passed.

Consent validation policy confirmed by Emre:
- Missing consent: Violation.
- Missing data owner: Violation.
- Missing purpose: Warning.
- ODRL implementation remains out of scope.

The local THINX metadata profile additionally requires the
consent node to reference the same owner as the dataset version,
using the existing thinx:dataOwner property.

Missing, inconsistent or multiple consent-owner references
block upload. This is a local THINX extension, not an approved
upstream CDM requirement.

Existing dataset versions were not modified.

Pending:
- Privacy review of birth place and nationality.
- Live browser and AllegroGraph verification of optional fields.
- Namespace alignment and official CDM repinning.

These tests use synthetic data and do not establish production
deployment readiness or legal validity of consent.

## Final official CDM and live semantic verification (9 December 2026)

### Tested implementation

- Branch: `Doruk-Ali-ETL-final`.
- Tested commit: `29f5a3e`.
- Privacy category integration: `25c2ee6`.
- Official CDM repinning: `c63153a`.
- Vocabulary alignment: `46a4668`.
- Synthetic resource URI verification: `29f5a3e`.

The vendored ontology, shapes and license are now pinned to the
merged upstream HDS CDM commit:

`70ec36ad9d66747aaa0edfde702813f1be4363c4`

The upstream bytes were preserved exactly. The candidate-related
pending items in earlier sections are historical and superseded
by this verification.

The semantic generator supports 18 mapping targets across the
24-field draft mapping schema. Local THINX extension terms use
the HDS-aligned namespace but are not necessarily declared or
approved upstream HDS terms.

### Final committed regression

| Test | Result |
| --- | --- |
| Backend regression | 298 passed, 1 opt-in live test skipped |
| Backend subtests | 6 passed |
| Backend warnings | 145 |
| Backend execution time | 196.19 seconds |
| Ontology loader | 11 passed |
| Ontology loader execution time | 8.42 seconds |
| Separate live ingestion pytest | 1 passed |
| Live ingestion execution time | 9.67 seconds |

The backend and ontology loader suites were executed separately
against a fresh archive of the tested commit. The live ingestion
test was subsequently enabled explicitly.

### Live ingestion and cross-dataset interoperability

Repository: `thinx_doruk_e2e_c8dd58df586a`.

| Metric | Verified result |
| --- | ---: |
| Synthetic dataset versions | 2 |
| Distinct incidents | 2 |
| Shared actor identifiers | 1 |
| Shared canonical location identifiers | 1 |
| Distinct interviewee identifiers | 2 |
| Distinct location assertions | 2 |
| Total stored quads | 1164 |
| First version graph quads | 581 |
| First restricted graph quads | 1 |
| Duplicate version upload | HTTP 409 |

The two source datasets used different column headers and
independent researcher approval records. They converged on
the same semantic mapping targets.

The shared HDS actor and date model was verified. Sensitive
aliases were encrypted and placed in the restricted graph.
Server-side HMAC exact-match, normalised-match and nonmatch
searches returned 2, 2 and 0 results respectively. Plaintext
actor search values were not included in SPARQL.

First upload payload SHA-256:

`c50ba2b1ca122a17bac850de8ff77c8acf49fcf969411d61b443b1c7758eda8f`

Synthetic resource identifiers used the configured base:

`https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/resource/`

This is a test URI configuration, not an approved production
identifier allocation or resolvability guarantee.

### Optional-field privacy verification

Separate repository: `thinx_doruk_e2e_40ca6fb61afb`.

Two synthetic rows containing optional location, actor and ransom
fields were generated and passed through the combined semantic
validation and named-graph upload pipeline.

| Metric | Verified result |
| --- | ---: |
| Main version graph quads | 633 |
| Restricted graph quads | 36 |
| Total quads | 669 |
| Birth place and nationality assertions in main graph | 0 |
| Birth place and nationality assertions in restricted graph | 4 |
| Shared location identifier comparison | PASS |
| Corrected cross-graph SPARQL ASK | True |
| Quad count before and after read-only verification | 669 / 669 |

Birth place and nationality assertions were linked to the neutral
interviewee and placed in the restricted named graph. Exclusively
sensitive location labels were absent from the main graph.
Incident and transit locations remained queryable.

A place used both as an incident location and as a nationality
retained the same canonical identifier. The sensitive nationality
association remained restricted.

The supplemental live privacy test initially passed the upload
and six privacy checks but failed its final cross-graph query.
The FILTER scope was corrected. A second test attempt failed
before upload because the local AllegroGraph container lacked
sufficient shared memory to create another repository.

The existing privacy repository was then verified using read-only
queries. Independent identifier comparisons and the corrected
cross-graph SPARQL query passed. The repository quad count
remained unchanged.

The supplemental privacy checks were run using temporary local
test scripts, not an additional committed pytest test.

### Deployment observation and remaining scope

The older local AllegroGraph container had a 1 GiB shared-memory
filesystem with approximately 181 MiB available. Creating another
repository required 307963432 bytes and returned HTTP 500.

The tracked Compose configuration specifies `shm_size: 8gb`.
This larger configuration was not applied to the older container
during the final verification. No existing repositories or
volumes were deleted.

These results establish local synthetic semantic ingestion,
validation, identifier consistency and restricted graph placement.

They do not establish:

- EEPA production deployment or real-data ingestion.
- Database-level graph authorisation for non-admin users.
- Production namespace governance or backwards compatibility
  with previously persisted provisional-namespace graphs.
- Complete real-world entity resolution.
- Atomic concurrent version protection.
- Final FDP metadata publication or restricted dataset access.
- Uninterrupted frontend navigation and session behaviour across refreshes and redeployment. See the subsequent final browser verification below.
- General GDPR or FAIR compliance.

Earlier browser, real local AI, researcher value review and
FDP metadata discovery results remain recorded in their respective
historical verification sections.

## Final browser acceptance verification (9 December 2026)

### Environment and scope

- Tested snapshot: `b74d085`.
- Previously tested implementation: `29f5a3e`.
- Local isolated Docker environment.
- Backend and frontend rebuilt from the clean final snapshot.
- Existing AllegroGraph, Ollama and Caddy services preserved.
- HTTPS frontend returned HTTP 200.
- Backend health check passed.
- Runtime ontology: 529 triples.
- Combined SHACL profile: 1078 triples.
- Dedicated synthetic repository: `thinx_doruk_browser_final_439c90b9`.
- Synthetic Excel: 2 rows and 15 source columns.
- Value-level review was disabled for this particular fixture.

Source SHA-256:

`dec657cd99788891f1cc2c2a4a57b70db444b3ce371c196bce74efb7f3785dba`

### Browser workflow

| Step | Result |
| --- | --- |
| Connection setup | PASS |
| Synthetic Excel upload | PASS |
| Schema validation | PASS |
| Researcher-approved mapping | PASS |
| Semantic validation | PASS |
| Violations / warnings / info | 0 / 0 / 0 |
| Validated RDF upload | PASS |
| Independent RDF verification | PASS |
| Data Viewer statistics | PASS |

### Independently verified RDF results

| Metric | Result |
| --- | ---: |
| Initial repository quads | 0 |
| Final repository quads | 666 |
| Main graph quads | 630 |
| Restricted graph quads | 36 |
| Incidents | 2 |
| Interviewees | 2 |
| Shared actor | 1 |
| Distinct incident locations | 2 |
| Restricted birth-place assertions | 2 |
| Restricted nationality assertions | 2 |
| Sensitive location assertions in main graph | 0 |
| Queryable transit locations | 2 |

The incident dates retained month and day precision:
2024-05 and 2025-06-15.

The dataset and consent record referenced the same data owner.
Actor aliases and case numbers were encrypted and stored in the
restricted graph. Exclusively sensitive location labels were
absent from the main graph.

The original synthetic Excel fingerprint remained unchanged.
The read-only verification did not change the repository quad count.

### Optional field coverage

Two triples were observed for each of the following properties:
locationPrecision, actorType, interviewPlace, interviewLocation,
communicationTool, amount, currency and paymentMethod.

Case number, transit point, birth place and nationality were
also independently verified.

### CDM datatype and identifier interoperability

The initial supplemental verification incorrectly expected
schema:location and hds:standardisedLocation to have the same
RDF term type.

The official pinned HDS CDM defines standardisedLocation as a
datatype property, with an xsd:string SHACL constraint.
The generator correctly follows this contract.

The shared MockTown identifier was independently verified using:

1. RDFLib URIRef conversion and identifier comparison.
2. A native SPARQL join using IRI(STR(?identifier)).
3. A direct join between incident and nationality location
   assertions using their common standardisedLocation value.

All corrected checks passed. No implementation change was needed.
The sensitive nationality association remained in the restricted graph.

### Data Viewer and outstanding frontend observations

The Data Viewer displayed:

- 2 interviewees.
- 2 trafficking events.
- 2 incident locations.
- 666 total RDF statements.
- Correct incident dates and location labels.

The initial View Data click did not open the viewer.
Logging out and back in resolved the observed problem.
Refreshing the Data Viewer page returned to the main page.

The root cause of these navigation/session behaviours has not
been established. Frontend review remains open.

The representative synthetic ingestion-to-Data-Viewer workflow
was verified, but this is not an unrestricted frontend acceptance
or production security certification.

Production namespace governance, legacy graph migration,
EEPA deployment, database-level graph authorisation and final
FDP publication remain outside this verified scope.

## Independent PR #10 regression verification (12 December 2026)

Tested VODAN team integration commit:

`36bc74e8a14f313a5634a0448d475bd196e3026e`

The commit was fetched from PR #10 into a separate Git worktree
and archived into the existing isolated Docker regression
container. The running browser demo and existing AllegroGraph
repositories were not modified.

### Regression results

| Check | Result |
| --- | --- |
| Backend pytest suite | 316 passed, 1 skipped |
| Subtests | 6 passed |
| Warnings | 153 |
| Backend duration | 109.48 seconds |
| Separate HDS ontology loader suite | 11 passed |
| Loader duration | 4.59 seconds |

The opt-in live AllegroGraph test was disabled for this run.

### Runtime semantic inventory

| Metric | Observed |
| --- | ---: |
| HDS ontology triples | 529 |
| Loaded HDS shapes triples | 672 |
| Combined SHACL triples | 1078 |
| Sensitivity ontology triples | 147 |
| Effective runtime sensitivity triples | 160 |
| Effective classification entries | 37 |
| Sensitivity shapes triples | 57 |
| Draft classes | 6 |
| Draft fields | 39 |
| Supported mapping targets | 33 |

### Scope and remaining work

The independent regression results support the existing
D-T1-D-T4 implementation and the extended CDM mappings at
this snapshot.

The pinned upstream CDM remains unchanged. New mapping
targets and runtime RDF generation are documented separately
from upstream ontology declarations.

Individual AI-assisted value review remains limited to
TraffickingEvent.date and Attribute.type. Extension to the
newly supported fields and coercion flags is future work.

The new fields retain ETL checks and semantic validation.
Starvation and forced labour currently share the broader
Abuse characteristic; their distinct RDF representation
remains future work.

The repository naming requirement is now thinx_team_.
Previously recorded thinx_doruk_ repositories are historical
test evidence and have not been renamed or deleted.

A separate live AllegroGraph ingestion and full browser
acceptance test at this commit remain outstanding.
Production EEPA ingestion and database-level graph access
enforcement are not established by this regression run.

## PR #10 cleanup regression correction and live verification

Date: 12 December 2026.

Base implementation: `36bc74e`.

### Observed regression

The first opt-in live test used the dedicated repository
`thinx_team_e2e_f9cd4d553684`.

The first upload and its SPARQL checks passed, but the
test stopped at the duplicate-version assertion because
the API returned HTTP 500 instead of HTTP 409.

Successful ingestion now removes the uploaded workspace
spreadsheet. The subsequent request encountered a missing
source before reaching the duplicate-version upload guard.

### Correction

- Convert the missing-source exception to a controlled
  client error in thinx_ingestion_service.py.
- Add an offline regression test for retry after cleanup.
- Extend the live test to verify HTTP 400 with no source.
- Restore the exact approved synthetic fixture temporarily
  to verify the existing HTTP 409 duplicate-version guard.
- Verify unchanged repository size after both rejected
  requests.

The verified-upload cleanup policy and all existing mapping,
source fingerprint and semantic validation checks remain
in place.

### Final regression

| Check | Result |
| --- | --- |
| Ingestion API subset | 17 passed, 1 skipped |
| Full backend suite | 317 passed, 1 skipped |
| Subtests | 6 passed |
| Warnings | 157 |
| Backend duration | 110.29 seconds |
| Ontology loader | 11 passed |
| Loader duration | 3.96 seconds |
| Separate live AllegroGraph test | 1 passed |
| Live duration | 12.43 seconds |
| Live test exit code | 0 |

### Live synthetic interoperability evidence

Repository: `thinx_team_e2e_ba935144d676`.

| Metric | Observed |
| --- | --- |
| First version graph quads | 581 |
| First restricted graph quads | 1 |
| First upload total | 582 |
| Total after both uploads | 1164 |
| Dataset versions | 2 |
| Incidents | 2 |
| Shared actor identifier | 1 |
| Shared canonical location identifier | 1 |
| Distinct interviewees | 2 |
| Distinct location assertions | 2 |
| Missing-source retry status | 400 |
| Duplicate-version status | 409 |
| Repository size after rejected requests | Unchanged |
| Encrypted alias restricted placement | Passed |
| HMAC exact / normalised / nonmatch search | 2 / 2 / 0 |

Independently labelled synthetic datasets were mapped to the
same semantic targets using separate researcher approval
records. The live test used mocked AI mapping suggestions.

Stable identifier matching was verified across two dataset
versions in one repository. This does not establish
cross-repository federation or real-world entity identity.

The pinned HDS ontology remains unchanged.

### Remaining limitations

Full browser acceptance and actual AI inference at this
corrected snapshot remain outstanding. Newly supported CDM
fields and coercion flag columns remain outside individual
AI-assisted value review.

Production EEPA ingestion, database-level graph access
enforcement and production namespace governance are not
established by these tests.

Both dedicated test repositories are retained as historical
verification evidence.

## Final PR #10 browser and SHACL verification

Date: 12 December 2026.

Browser implementation: `f7c9891`.
Final tested code candidate: `0ee2a70`.

### Browser ingestion with actual local AI

Repository: `thinx_team_browser_6677a9dd5ee7`.
Model: llama3.2:3b via local Ollama.
Synthetic input: 15 columns, two data rows.

| Metric | Observed |
| --- | --- |
| Mandatory researcher-confirmed mappings | 4/4 |
| Correct optional mapping suggestions | 11/11 |
| Manual column mapping corrections | 0 |
| Flagged source cells | 4 |
| Approve decisions | 2 |
| Edit decisions | 1 |
| Reject decisions | 1 |
| SHACL violations at browser upload | 0 |
| SHACL warnings at browser upload | 2 |
| Processing source issues | 2 |
| Stored RDF quads | 657 |
| Main graph quads | 620 |
| Restricted graph quads | 37 |

Value decision record:

`534d8652-368a-4f68-bde4-0611ebb094aa`

| Original source | AI suggestion | Researcher decision |
| --- | --- | --- |
| 15 April 2024 | 2024-04-15 | Approve |
| Mobile phone taken away | Phone confiscation | Approve |
| Spring 2024 | No safe suggestion | Reject |
| Physical assault | Detention | Edit to Beating |

The Beating correction was supported by an affirmative
beating flag in the same synthetic source row. The stored
Beating link therefore also has independent support from
that flag; it is not isolated evidence of the edit alone.

The original spreadsheet SHA-256 remained unchanged.
The server workspace data.xlsx copy was removed after
verified ingestion.

### Independently verified RDF output

- The accepted event date was emitted as 2024-04-15.
- Spring 2024 remained encrypted without an invented date.
- Phone confiscation and Beating links were present.
- The incorrect Detention suggestion was not emitted.
- Full reported date 2024-04-20 was emitted.
- Partial reported date 2024-06 was omitted with a warning.
- Phone conversation and WhatsApp source types were present.
- Personal experience and Direct observation were present.
- Participant age 23 generated the 18-24 victim age range.
- Witness age 42 did not generate a victim age range.
- Row 1 characteristics: Abuse, Phone confiscation.
- Row 2 characteristics: Abuse, Beating, Captivity.
- Nationality and information-obtained location assertions
  were restricted.
- Interview place names and actor alias were encrypted.
- No repository statements were added by verification.

The Data Viewer displayed two interviewees, two incidents,
two incident locations and 657 stored statements.
The rejected event date remained empty.

### Context-aware actor vocabulary correction

The browser run generated a valid victim group but exposed
a mismatch with the earlier local actor vocabulary.

The correction retains the six existing allowed actor
values and permits victim only in the explicitly typed
VictimGroup context, excluding Trafficker nodes.

Three additional regression tests were introduced and
the existing CDM integration test was strengthened to
check the absence of unnecessary warnings.

Read-only validation of the stored browser RDF produced:

| Metric | Before correction | After correction |
| --- | ---: | ---: |
| HDS ontology triples | 529 | 529 |
| Combined SHACL triples | 1078 | 1067 |
| Violations | 0 | 0 |
| Warnings | 2 | 1 |
| Actor type warnings | 1 | 0 |
| Stored RDF quads | 657 | 657 |

Pinned upstream ontology and shapes were compared using
RDF graph isomorphism. The remaining warning was preserved.
No existing repository data was changed.

### Final regression and live transport

| Check | Result |
| --- | --- |
| Full backend suite | 320 passed, 1 skipped |
| Subtests | 6 passed |
| Python dependency warnings | 157 |
| Backend duration | 119.65 seconds |
| Ontology loader | 11 passed |
| Loader duration | 4.01 seconds |
| CDM field subset | 12 passed |
| Separate live test | 1 passed |
| Live duration | 13.60 seconds |
| Live exit code | 0 |

Final live repository: `thinx_team_e2e_deaec911f7ec`.

Two synthetic dataset versions produced 1164 stored quads,
two incidents, one shared actor, one shared location,
two interviewees and two location assertions.

Missing-source retry returned HTTP 400. A valid duplicate
dataset version returned HTTP 409. HMAC search returned
2, 2 and 0 matches for the tested cases.

This live regression used mocked AI mapping suggestions;
the separate browser run exercised actual local AI.

### Scope and future work

The browser ingestion occurred before the final
actor vocabulary correction. The corrected profile was
verified against the same stored RDF without re-ingestion.

Browser refresh persistence has not yet been independently
recorded for this snapshot.

Extend individual value review to additional CDM fields,
support evidence-backed manual date correction and improve
legacy transformation provenance in future work.

The 11/11 optional mapping result is specific to this
synthetic fixture and is not a general AI accuracy claim.

Production EEPA ingestion, production namespace governance
and database-level graph access enforcement remain outside
the demonstrated evidence.
