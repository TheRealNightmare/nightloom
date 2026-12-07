"""Built-in Shuttles: Certificate Transparency through crt.sh.

``crtsh`` finds a domain's subdomains and certificates; ``crtsh-keyword``
finds lookalike names in recent certificates (see
:mod:`nightloom_shuttle_crtsh.keyword`). See
:mod:`nightloom_shuttle_crtsh.shuttle` for what ``crtsh`` finds,
:mod:`nightloom_shuttle_crtsh.client` for how it talks to crt.sh,
:mod:`nightloom_shuttle_crtsh.names` for which names it keeps and
:mod:`nightloom_shuttle_crtsh.certificates` for the certificates it reads.
"""

from nightloom_shuttle_crtsh.keyword import CrtShKeywordShuttle
from nightloom_shuttle_crtsh.shuttle import CrtShShuttle

__all__ = ["CrtShKeywordShuttle", "CrtShShuttle"]
