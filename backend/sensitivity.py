"""Sensitivity marking of the data with DPV (DSIP lecture 14: "mark the data instances as highly sensitive").

The classification of the fields lives in ontology/thinx-sensitivity.ttl (schema level). This
module applies it to the triples of one dataset version (instance level, as quads):

* triples of a highly sensitive property go into a separate named graph, <version graph>restricted,
  so access can be granted or refused per graph;
* that graph is described with DPV: sensitivity level, personal-data categories, technical measures;
* check_protection() lists highly sensitive values that should be encrypted but are not, so the
  ETL can stop before the upload (together with the SHACL check in ontology/thinx-sensitivity-shapes.ttl).

Use in the ETL, after encrypt_value() and before the upload:

    from sensitivity import Classification
    rules = Classification.load()
    problems = rules.check_protection(graph)          # stop the load if not empty
    quads = rules.split(graph, version_graph)          # (s, p, o, g) for a Dataset / AllegroGraph
    quads += rules.describe_restricted(version_graph)  # the DPV description of the restricted graph
"""
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, RDFS

THINX = Namespace('https://thinx.example/ns#')
DPV = Namespace('https://w3id.org/dpv#')
DCTERMS = Namespace('http://purl.org/dc/terms/')

CLASSIFICATION_FILE = Path(__file__).resolve().parents[1] / 'ontology' / 'thinx-sensitivity.ttl'
RESTRICTED_SUFFIX = 'restricted'
ENCRYPTED_PREFIX = 'enc:v1:'


class Classification:
    """The field classification of thinx-sensitivity.ttl, ready to apply to data."""

    def __init__(self, graph: Graph):
        self.graph = graph
        self.level = {p: lvl for p, lvl in graph.subject_objects(THINX.sensitivityLevel)}
        self.categories = {}
        for p, cat in graph.subject_objects(THINX.personalDataCategory):
            self.categories.setdefault(p, set()).add(cat)
        self.protection = {}
        for p, measure in graph.subject_objects(THINX.protection):
            self.protection.setdefault(p, set()).add(measure)

    @classmethod
    def load(cls, path=CLASSIFICATION_FILE):
        return cls(Graph().parse(path, format='turtle'))

    def is_highly_sensitive(self, predicate) -> bool:
        return self.level.get(URIRef(predicate)) == THINX.HighlySensitive

    def must_be_encrypted(self, predicate) -> bool:
        return DPV.Encryption in self.protection.get(URIRef(predicate), set())

    @staticmethod
    def restricted_graph(version_graph) -> URIRef:
        base = str(version_graph)
        return URIRef(base + ('' if base.endswith(('/', '#')) else '/') + RESTRICTED_SUFFIX)

    def split(self, triples, version_graph):
        """Return (s, p, o, g): highly sensitive triples go to the restricted graph."""
        version_graph = URIRef(version_graph)
        restricted = self.restricted_graph(version_graph)
        return [(s, p, o, restricted if self.is_highly_sensitive(p) else version_graph)
                for s, p, o in triples]

    def describe_restricted(self, version_graph):
        """DPV description of the restricted graph, stored in the version graph (the 'quad' label)."""
        version_graph = URIRef(version_graph)
        g = self.restricted_graph(version_graph)
        sensitive = [p for p, lvl in self.level.items() if lvl == THINX.HighlySensitive]
        categories = sorted({c for p in sensitive for c in self.categories.get(p, ())})
        measures = sorted({m for p in sensitive for m in self.protection.get(p, ())})
        triples = [
            (g, RDF.type, THINX.RestrictedGraph),
            (g, RDFS.label, Literal('Highly sensitive triples of this dataset version', lang='en')),
            (g, THINX.sensitivityLevel, THINX.HighlySensitive),
            (g, DCTERMS.isPartOf, version_graph),
            (g, DPV.hasDataSubject, DPV.VulnerableDataSubject),
        ]
        triples += [(g, DPV.hasPersonalData, c) for c in categories]
        triples += [(g, DPV.hasTechnicalMeasure, m) for m in measures]
        return [(s, p, o, version_graph) for s, p, o in triples]

    def check_protection(self, triples):
        """Highly sensitive values that must be encrypted but are stored as plain text."""
        problems = []
        for s, p, o in triples:
            if self.must_be_encrypted(p) and not (isinstance(o, Literal) and str(o).startswith(ENCRYPTED_PREFIX)):
                problems.append({'subject': str(s), 'property': str(p),
                                 'reason': 'highly sensitive value is not encrypted'})
        return problems
