"""
AllegroGraph Client for SPARQL queries and RDF operations
"""

from franz.openrdf.connect import ag_connect
from franz.openrdf.sail.allegrographserver import AllegroGraphServer
from franz.openrdf.query.query import QueryLanguage
import traceback
import os
# Ali begin: Webview path import: regular expressions for the host clean-up
import re
# Ali end: Webview path import


class AllegroGraphClient:
    """Client for connecting to and querying AllegroGraph"""
    
    _repository_checked = {}  # Class variable to track which repos have been verified
    
    def __init__(self, host: str, port: int, repository: str,
                 username: str, password: str):
        # Ali begin: Host trailing slash: a copied address such as https://host/ would give //repositories
        host = host.strip().rstrip('/')
        # Ali end: Host trailing slash
        # Ali begin: Webview path: a host copied from the browser as https://host/webview is cut back to the server root
        host = re.sub(r'(?<!/)/webview(?:[/?#].*)?$', '', host, flags=re.IGNORECASE).rstrip('/')
        # Ali end: Webview path
        # Ali begin: HTTPS on port 443: a host without a scheme on port 443 is reached over https
        if '://' not in host and str(port).strip() == '443':
            host = 'https://' + host
        # Ali end: HTTPS on port 443
        # If user enters 'localhost', convert to 'allegrograph' for Docker networking
        # The backend is inside Docker and needs to use container names
        if host == 'localhost' or host == '127.0.0.1':
            self.host = os.getenv('AGRAPH_HOST', 'allegrograph')
            print(f"[AllegroGraph] Converting localhost to '{self.host}' for Docker networking")
        else:
            self.host = host
        self.port = port
        self.repository = repository
        self.username = username
        self.password = password
        self.connection = None
        self._repo_key = f"{self.host}:{self.port}/{self.repository}"
    
    def connect(self):
        """Establish connection to AllegroGraph, creating repository if needed"""
        try:
            print(f"[AllegroGraph] Connecting to host='{self.host}', port={self.port}, repo='{self.repository}'")
            print(f"[AllegroGraph] Username: '{self.username}'")
            
            # First, ensure the repository exists (create if not) - only check once per repo
            if self._repo_key not in AllegroGraphClient._repository_checked:
                try:
                    server = AllegroGraphServer(
                        host=self.host,
                        port=self.port,
                        user=self.username,
                        password=self.password
                    )
                    
                    catalog = server.openCatalog()
                    
                    # Try to list repositories to check if ours exists
                    try:
                        repos = catalog.listRepositories()
                        repo_names = [r.getName() for r in repos]
                        
                        if self.repository not in repo_names:
                            print(f"[AllegroGraph] Repository '{self.repository}' does not exist. Creating...")
                            # Create repository without clearing existing data
                            catalog.createRepository(self.repository)
                            print(f"[AllegroGraph] Repository '{self.repository}' created successfully")
                        else:
                            print(f"[AllegroGraph] Repository '{self.repository}' already exists (preserving existing data)")
                    except AttributeError:
                        # Older API version - skip creation to avoid clearing data
                        print(f"[AllegroGraph] Cannot verify repository existence, assuming it exists (preserving data)")
                    
                    # Mark this repository as checked
                    AllegroGraphClient._repository_checked[self._repo_key] = True
                except Exception as repo_error:
                    print(f"[AllegroGraph] Warning during repository check/creation: {repo_error}")
                    # Continue anyway - repository might exist
            else:
                print(f"[AllegroGraph] Repository '{self.repository}' already verified, skipping check")
            
            # Now connect to the repository
            self.connection = ag_connect(
                self.repository,
                host=self.host,
                port=self.port,
                user=self.username,
                password=self.password
            )
            print(f"[AllegroGraph] Successfully connected to '{self.repository}'")
            return True
        except Exception as e:
            print(f"Failed to connect to AllegroGraph: {e}")
            traceback.print_exc()
            return False
    
    def test_connection(self) -> bool:
        """Test if connection is valid"""
        try:
            if self.connect():
                # Try a simple query
                result = self.connection.size()
                self.close()
                return True
            return False
        except Exception as e:
            print(f"Connection test failed: {e}")
            return False
    
    def execute_query(self, query: str, close_after: bool = True) -> list:
        """Execute SPARQL query and return results
        
        Args:
            query: SPARQL query string
            close_after: Whether to close connection after query (default True)
        """
        results = []
        
        try:
            if not self.connection:
                if not self.connect():
                    raise Exception("Failed to connect to AllegroGraph")
            
            # Execute query
            tuple_query = self.connection.prepareTupleQuery(QueryLanguage.SPARQL, query)
            result = tuple_query.evaluate()
            
            # Process results
            binding_names = result.getBindingNames()
            
            for binding_set in result:
                row = {}
                for name in binding_names:
                    value = binding_set.getValue(name)
                    if value:
                        row[name] = str(value)
                    else:
                        row[name] = None
                results.append(row)
            
            result.close()
            
        except Exception as e:
            print(f"Query execution failed: {e}")
            traceback.print_exc()
            raise
        finally:
            if close_after and self.connection:
                self.close()
        
        return results
    
    def get_statistics(self) -> dict:
        """Count entities using the current THINX semantic model."""

        prefixes = """
        PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>
        PREFIX schema: <http://schema.org/>
        PREFIX dcterms: <http://purl.org/dc/terms/>
        """

        def count(variable, pattern):
            query = prefixes + (
                "SELECT (COUNT(DISTINCT ?" + variable + ") AS ?count) "
                "WHERE { GRAPH ?version { "
                "?version a hds:DatasetVersion . "
                "?incident a hds:Incident ; "
                "dcterms:isPartOf ?version . "
                + pattern +
                " } }"
            )

            result = self.execute_query(query, close_after=False)

            if len(result) != 1 or result[0].get("count") is None:
                raise RuntimeError("Invalid statistics query result.")

            value = str(result[0]["count"])
            return int(value.split("^^")[0].strip('"'))

        try:
            if not self.connection and not self.connect():
                raise RuntimeError("AllegroGraph connection failed.")

            return {
                "total_triples": self.connection.size(),

                "total_incidents": count(
                    "incident", ""
                ),

                "total_locations": count(
                    "place",
                    """
                    ?incident schema:location ?place ;
                        hds:hasLocation ?assertion .
                    ?place a dcterms:Location .
                    ?assertion a hds:LocationAssertion ;
                        hds:locationType hds:incidentLocation ;
                        hds:standardisedLocation ?standardised .
                    FILTER (STR(?place) = STR(?standardised))
                    """
                ),

                "total_victims": count(
                    "victim",
                    """
                    ?incident hds:involves ?victim .
                    ?victim a hds:Person ;
                        hds:actorType "victim" .
                    """
                ),

                "total_interviewees": count(
                    "interviewee",
                    """
                    ?incident hds:interviewee ?interviewee .
                    ?interviewee a hds:Interviewee .
                    """
                ),
            }

        finally:
            self.close()

    def close(self):
        """Close connection"""
        if self.connection:
            self.connection.close()
            self.connection = None
