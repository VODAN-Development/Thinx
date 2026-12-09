"""Build one D-T3 SHACL profile from all current modules.

Combines:
- Existing tested vocabulary rules
- Actor security
- Interview-place security
- Dataset-version consent
- Flexible dates
- Date range ordering
- Date precision warnings

All data and ontology mappings are supplied by the caller.
No RDF upload, network access, or database changes.
"""

from pathlib import Path
from tempfile import TemporaryDirectory

from rdflib import Graph
from rdflib.namespace import RDF, SH

from dt3_vocabulary_baseline import build_vocabulary_baseline
from dt3_combined_shapes import build_combined_shapes


def build_full_dt3_profile(
    config,
    vocabulary_file,
    *,
    thinx_namespace,
    coercion_concept_namespace,
    hds_namespace,
    hdsdom_namespace,
):
    """Return a combined SHACL graph."""

    baseline = build_vocabulary_baseline(
        vocabulary_file,
        thinx_namespace=thinx_namespace,
        coercion_concept_namespace=coercion_concept_namespace,
        hds_namespace=hds_namespace,
        hdsdom_namespace=hdsdom_namespace,
    )

    with TemporaryDirectory(
        prefix="dt3_profile_"
    ) as folder:
        baseline_file = Path(folder) / "baseline.ttl"

        baseline.serialize(
            destination=str(baseline_file),
            format="turtle",
        )

        combined = build_combined_shapes(
            config,
            str(baseline_file),
        )

    if not isinstance(combined, Graph):
        raise TypeError(
            "Combined profile must return an RDF graph."
        )

    node_shapes = set(
        combined.subjects(RDF.type, SH.NodeShape)
    )

    if len(node_shapes) <= 6:
        raise ValueError(
            "Combined profile is missing required "
            "SHACL additions."
        )

    return combined
