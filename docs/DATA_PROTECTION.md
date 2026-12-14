# Sensitive data in the graph (D-S9)

`backend/data_protection.py` gives the ETL and the backend three tools for rule R12 of the
on-top mapping (sensitive classes) and for stable identifiers (Doruk's Q8).

## For the ETL (transform/load)

```python
from data_protection import encrypt_value, stable_id

actor_iri = BASE + 'actor/' + stable_id('actor', alias_or_id)        # not :actor/{alias}
place_iri = BASE + 'place/' + stable_id('place', interview_place)    # only for the interview location
g.add((actor, FOAF.name,   Literal(encrypt_value(name))))
g.add((actor, THINX.alias, Literal(encrypt_value(alias))))
g.add((actor, THINX.traffickerRaw, Literal(encrypt_value(raw_cell))))  # raw twins too
```

* Encrypt **after** the datatype check (R12) and before the RDF is written or uploaded.
* Encrypted: trafficker name / alias / ID text, location of the interview, and their raw twins.
* `stable_id` normalises case, accents and spacing, so the same alias in one dataset version
  gives one actor node (R5). Without `ID_HMAC_KEY` nobody can recompute or guess the ID.
* Places of events and countries stay readable (`:place/kassala`); only the interview location
  can point to a person.

## For SHACL (D-T3)

```turtle
sh:property [ sh:path foaf:name ;   sh:pattern "^enc:v1:gAAAA" ] ;
sh:property [ sh:path thinx:alias ; sh:pattern "^enc:v1:gAAAA" ] ;
```

A plain-text name then fails validation before the upload.

## In the backend

`/api/query`, `/api/data` and `/api/encrypted-values` pass results through
`protect_results(results, user, keys)`, where `keys` are only the data keys the user typed in
(field **Data key** under **Encrypted values** in the Data Viewer). The keys stored on the server
encrypt new uploads but never decrypt for anyone:

| User | Encrypted values, with the right key entered | without it | Coercion types (special category) |
|---|---|---|---|
| admin, repository admin (own connections only), or `can_view_sensitive: true` | decrypted | `<encrypted>` | shown |
| everyone else | `<restricted>` | `<restricted>` | `<restricted>` |

A wrong key gives `<unreadable>`.

An admin sets `can_view_sensitive` with `PUT /api/admin/users/<id>`.

**Limitation.** `/api/query` accepts free SPARQL, so filtering the results is a safeguard, not
full access control: a user could still test for a restricted concept inside a `FILTER`. Full
separation needs a separate AllegroGraph repository or account for the restricted data.
Encrypted values stay safe in any case, because the key never leaves the backend.

## Keys (.env)

| Variable | What | If lost |
|---|---|---|
| `DATA_ENCRYPTION_KEY` | Fernet key for sensitive literals; not the connection key | encrypted values cannot be read |
| `ID_HMAC_KEY` | ≥ 32 characters, for `stable_id` on connections without a data key | IRIs change on the next upload |

Both belong in `.env` only, never in git, and are shared only with the people who run the
deployment.

<!-- Ali begin: Another deployment: what a second THINX installation needs to read the same repository -->
## Reading a repository from another deployment

Only the values listed above are encrypted inside AllegroGraph. Event places, nationalities, birth
places, dates, age ranges, coercion characteristics and ransom amounts that are a single number are
stored as readable text. The restricted named graph separates part of them, but anyone with an
AllegroGraph account that can read the repository can read both graphs.

Every connection has its own data key, made when the connection is created or, for older
connections, at the first confirmation of the dataset details. It is stored encrypted with
`CONNECTION_ENCRYPTION_KEY`, like the passwords. `DATA_ENCRYPTION_KEY` in `.env` stays in use for
connections without a key and for reading older uploads.

The key is shown one time, to the owner of the connection: **Edit**, **Show data key once**. Save
it then; it is not shown again, and other administrators can neither see nor replace it. A key
that was pasted in is never shown. To hand a repository over, the owner sends the key over another
channel than the AllegroGraph password. The receiver pastes it
in the **Data key** field of the same connection in the other installation, and types it in the
Data Viewer to read. Older uploads that were encrypted with `DATA_ENCRYPTION_KEY` are read by
typing that key.

Whoever runs the server can still recover the stored keys from `CONNECTION_ENCRYPTION_KEY` and the
connection store, because uploads need them; the rule above binds the app, not the server operator. Earlier keys of a connection are kept for reading, and deleting a
connection moves its keys, still encrypted, to the archive next to its manifest.

The data key also makes the identifiers of actors and places. Two installations with the same data
key therefore give the same actor the same identifier, whatever their `ID_HMAC_KEY` is. After a
change of the data key, new uploads get other identifiers than the earlier ones, so paste a received
key before the first upload.

### Two ways to work together

| | Each person has an own installation | Everybody uses one installation |
|---|---|---|
| Account | The first account registered there is its administrator | Each person registers; an administrator opens **Users and roles** below the connections and sets **Repository administrator** |
| Connection | Each person adds the connection with the AllegroGraph credentials and pastes the data key | The same |
| What the person sees | Everything in that installation | Own connections only; administrators of the installation see all connections |
| Uploaded files | In that installation | In a folder per repository administrator; administrators share one folder |
| Settings | `ALLOW_REAL_DATA_INGESTION=true` in the `.env` of each installation that uploads real data | Once |

Each installation numbers the dataset versions itself. If a version is already in the repository,
the upload is refused with "Dataset version already exists" and nothing is overwritten; confirming
the details once more at Step 5 gives the next number.

THINX reads the repository and adds new dataset versions. It does not change or delete stored
statements; that is done in AllegroGraph itself, with an account that has write permission.
<!-- Ali end: Another deployment -->
