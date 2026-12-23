"""Third-party Shuttles: the community registry index, and which ones may run.

Built-in Shuttles (the packages Nightloom ships) always run. Any other
installed Shuttle stays off until an admin approves it, for the package
version that is installed: an upgrade turns it off again until it is
approved anew. The index (``registry/index.json`` in the Nightloom
repository, added to by pull request) only helps admins find Shuttles and
install them; listing is not approval.
"""
