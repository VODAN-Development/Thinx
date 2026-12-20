# Sensitivity marking with DPV

In DSIP lecture 14 (3 Dec 2026) we were asked to mark the data that is highly sensitive, using the
Data Privacy Vocabulary (DPV 2.3, <https://w3id.org/dpv>) as proposed by Rens, and to describe
security levels with quads: a triple plus a set of triples that describe it. Thinx does this at two
levels.

## 1. Schema level: `ontology/thinx-sensitivity.ttl`

The local classification assigns properties and selected location categories the following annotations:

* `thinx:personalDataCategory`: a DPV personal-data category (`pd:Name`, `pd:Location`, …);
* `thinx:sensitivityLevel`: one of three levels;
* `thinx:protection`: the DPV technical measure Thinx applies.

| Level | Meaning | Close DPV term | Intended access policy (not database enforcement) |
|---|---|---|---|
| `thinx:NotPersonal` (0) | Cannot point to a person on its own | – | every signed-in user |
| `thinx:Personal` (1) | Personal data or a quasi-identifier | `dpv:PersonalData` | every signed-in user of the dataset |
| `thinx:HighlySensitive` (2) | Identifies a person, or special-category data about victims | `dpv:SensitivePersonalData`, `dpv:SpecialCategoryPersonalData` | admins, repository admins and users with `can_view_sensitive` |

| Field | Property | DPV category | Level | Protection |
|---|---|---|---|---|
| Trafficker name / ID | `foaf:name` | `pd:Name`, `pd:Identifying` | highly sensitive | `dpv:Encryption` (enc:v1) |
| Trafficker alias | `hds:alias` | `pd:Name`, `pd:Identifying` | highly sensitive | `dpv:Encryption` |
| Location of the interview | `thinx:interviewLocation` | `pd:Location` | highly sensitive | `dpv:Encryption` |
| Coercion and exploitation | `thinx:coercion` | `pd:Sexual`, `pd:Criminal`, `pd:Vulnerability` | highly sensitive | `dpv:AccessControlMethod` (`<restricted>`) |
| Interviewee number | `thinx:interviewee` | `pd:Identifying` | personal | `dpv:Pseudonymisation` |
| Gender, age, interview date | `schema:gender`, `thinx:age`, `thinx:interviewDate` | `pd:Gender`, `pd:Age`, `pd:Identifying` | personal | — |
| Birth-place assertion | `hds:locationType` = `hds:birthPlace` | `pd:BirthPlace` | highly sensitive | restricted graph; label encryption not required |
| Nationality assertion | `hds:locationType` = `hds:nationalityCountry` | `pd:Nationality` | highly sensitive | restricted graph; label encryption not required |
| Source case code | `thinx:caseNumber` | `pd:Identifying` | highly sensitive | `dpv:Encryption` |
| Unmatched optional values | `thinx:actorRoleRaw`, `thinx:communicationToolRaw`, `thinx:amountRaw`, `thinx:currencyRaw`, `thinx:paymentMethodRaw` | `pd:Identifying` | highly sensitive | `dpv:Encryption` |
| Event date and location, country, ransom | `schema:startDate`, `schema:location`, … | – | not personal | – |

Raw twins explicitly marked by the local classification are tested. Unmatched optional-field raw values are classified as highly sensitive even when their recognised codes are not personal. See the effective classification table in [ontology inventory](ONTOLOGY_INVENTORY.md).

<!-- Ali begin: Extra field sensitivity: unmapped source columns -->
Source columns outside the structure are kept as **thinx:ExtraField** nodes. The cell value (**thinx:rawValue**, **pd:Identifying**) is highly sensitive and encrypted (**dpv:Encryption**) in the restricted graph, because an unmapped column can hold names or other identifying text. The heading (**thinx:sourceColumn**) and the link from the incident (**thinx:extraField**) are not personal and stay in the version graph.
<!-- Ali end: Extra field sensitivity -->

The file also describes the processing as a whole (`thinx:interviewData a dpv:Process`): the data
subjects are `dpv:VulnerableDataSubject` and `dpv:Child`, with the personal-data categories and the
technical measures (encryption at rest and in transfer, field encryption, pseudonymisation, access
control).

The local vocabulary now uses the HDS-aligned namespace `https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#`. Both `thinx:` and `hds:` in this guide refer to that namespace; local terms are not thereby official upstream declarations. Production namespace governance remains open. The old provisional alias IRI has no separate active rule; do not assume old graphs are protected by the new rules.

## 2. Instance level (quads): `backend/sensitivity.py`

Each dataset version is loaded into its own named graph. The ETL splits it in two:

* `<…/batch-03/v1/>`: the readable triples;
* `<…/batch-03/v1/restricted>`: highly sensitive properties and all triples of sensitive location assertion subjects and exclusively sensitive place nodes.

A shared place used as an incident/transit location and as a birth place or nationality keeps its place identifier and label visible to authorised main-graph readers in the main graph; the sensitive person association stays restricted. This does not imply unrestricted public access. The local synthetic live test verified four such sensitive assertions, zero in the main graph and 669 quads (633 main, 36 restricted). See [E2E verification](E2E_VERIFICATION.md).

The version graph also holds a DPV description of the restricted graph: its level, the
personal-data categories in it, the data subjects and the technical measures. Because the marking is
per graph, access can later be refused per graph as well. AllegroGraph can filter by named graph,
which would also close the free-SPARQL limitation described in `DATA_PROTECTION.md`. This is not
built yet; today the backend filters the query results.

```python
from sensitivity import Classification

rules = Classification.load()
if rules.check_protection(graph):          # a plain-text value of an encrypted field
    raise ValueError('stop the load')      # the message names the property, never the value
quads = rules.split(graph, version_graph) + rules.describe_restricted(version_graph)
```

## 3. Check before the upload

`ontology/thinx-sensitivity-shapes.ttl` contains SHACL shapes for the D-T3 validator. A trafficker
name, alias or interview location without the `enc:v1:` prefix fails as a Violation, and every
restricted graph must say what it holds and how it is protected.

Tests: `cd backend && python -m pytest tests/test_sensitivity.py -v`

## Relation to the HDS CDM

The upstream HDS CDM is now pinned to the merged main commit. The local DPV classifications and sensitivity levels remain application policy, distinct from upstream declarations. Consent-owner consistency is a local validation rule. See [ontology inventory](ONTOLOGY_INVENTORY.md) for the pinned model and effective classification.
