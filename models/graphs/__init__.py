

from pathlib import Path

# Existing module imports resolve to their single implementation.
for group in ('history', 'mixed_domains', 'evidence', 'delivery', 'serialization'):
    __path__.append(str(Path(__file__).parent / group))
