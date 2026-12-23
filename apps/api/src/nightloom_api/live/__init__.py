"""Live updates: who else is in a case, and hints that something changed.

Writers publish small hints ("the graph changed", "comments on this entity
changed") to Valkey channels; each API process keeps one subscription and
passes them to the open event streams. A hint never carries data a member
could not already read: browsers refetch through the usual, permission-checked
endpoints.
"""
