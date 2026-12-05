# Sensitivity marking with DPV

In DSIP lecture 14 (3 Dec 2026) we were asked to mark the data that is highly sensitive, using the
Data Privacy Vocabulary (DPV 2.3, <https://w3id.org/dpv>) as proposed by Rens, and to describe
security levels with quads: a triple plus a set of triples that describe it. Thinx does this at two
levels.

## 1. Schema level: `ontology/thinx-sensitivity.ttl`

Every Thinx property that carries personal data has:

* `thinx:personalDataCategory`: a DPV personal-data category (`pd:Name`, `pd:Location`, …);
* `thinx:sensitivityLevel`: one of three levels;
* `thinx:protection`: the DPV technical measure Thinx applies.

| Level | Meaning | Close DPV term | Who sees the values |
|---|---|---|---|
| `thinx:NotPersonal` (0) | Cannot point to a person on its own | – | every signed-in user |
| `thinx:Personal` (1) | Personal data or a quasi-identifier | `dpv:PersonalData` | every signed-in user of the dataset |
| `thinx:HighlySensitive` (2) | Identifies a person, or special-category data about victims | `dpv:SensitivePersonalData`, `dpv:SpecialCategoryPersonalData` | admins and users with `can_view_sensitive` |

| Field | Property | DPV category | Level | Protection |
|---|---|---|---|---|
| Trafficker name / ID | `foaf:name` | `pd:Name`, `pd:Identifying` | highly sensitive | `dpv:Encryption` (enc:v1) |
| Trafficker alias | `thinx:alias` | `pd:Name`, `pd:Identifying` | highly sensitive | `dpv:Encryption` |
| Location of the interview | `thinx:interviewLocation` | `pd:Location` | highly sensitive | `dpv:Encryption` |
| Coercion and exploitation | `thinx:coercion` | `pd:Sexual`, `pd:Criminal`, `pd:Vulnerability` | highly sensitive | `dpv:AccessControlMethod` (`<restricted>`) |
| Interviewee number | `thinx:interviewee` | `pd:Identifying` | personal | `dpv:Pseudonymisation` |
| Gender, age, nationality, birth place, interview date | `schema:gender`, `thinx:age`, … | `pd:Gender`, `pd:Age`, … | personal | – |
| Event date and location, country, ransom | `schema:startDate`, `schema:location`, … | – | not personal | – |

Raw twins (`…Raw`) always have the level of their class; a test checks this.

The file also describes the processing as a whole (`thinx:interviewData a dpv:Process`): the data
subjects are `dpv:VulnerableDataSubject` and `dpv:Child`, with the personal-data categories and the
technical measures (encryption at rest and in transfer, field encryption, pseudonymisation, access
control).

The property names follow our ETL design. When the final mapping to the HDS CDM is fixed, only the
subjects in this file need to change.

## 2. Instance level (quads): `backend/sensitivity.py`

Each dataset version is loaded into its own named graph. The ETL splits it in two:

* `<…/batch-03/v1/>`: the readable triples;
* `<…/batch-03/v1/restricted>`: the triples of highly sensitive properties.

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

The CDM has `hds:confidentiality` (a string on an incident) and the consent record (CDM v3). The DPV
terms used here are standard, so they can go into the CDM when Rens's proposal for sensitivity and
consent terms is ready; the `thinx:` levels would then be replaced by the CDM's own terms.
