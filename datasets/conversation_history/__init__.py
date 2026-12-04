"""Read saved conversations and optional context for offline memory preparation."""

from cs769.runtime.files import read


def load_history(path):
    """Load a saved JSON conversation or return no input for an omitted option."""
    return read(path) if path is not None else None
