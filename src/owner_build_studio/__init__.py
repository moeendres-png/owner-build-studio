"""Owner Build Studio: local store (collection, deck revisions, source observations), its
importers and the BUILD pages.

It contains no Magic rules: deck checks here are data checks; the Rules Core of
``commander-playtest-lab`` stays the only authority on legality in a game.
"""

from .backup import backup_before_migration
from .decks import DeckIssue, RevisionCard, create_revision, lab_snapshot, validate_revision
from .store import DataClass, StudioStore, register_migration_backup, studio_data_dir

# The store cannot import ``backup`` (it imports the store); the package wires them (#1703).
register_migration_backup(backup_before_migration)

__all__ = [
    "DataClass",
    "DeckIssue",
    "RevisionCard",
    "StudioStore",
    "create_revision",
    "lab_snapshot",
    "studio_data_dir",
    "validate_revision",
]
