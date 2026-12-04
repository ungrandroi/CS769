

from pathlib import Path

# Existing module imports resolve to their single implementation.
for group in ('projection', 'sharing', 'removal', 'state'):
    __path__.append(str(Path(__file__).parent / group))
