# Restore frozen Trading source records

The 84 selected trajectory JSONs are already included in Git. To reproduce the
selection from all 600 source runs, download both **2026-12-03** archives listed
in `ARTIFACTS.json` into `data/trading_corrected_v2/archives/`, verify their exact sizes and
SHA-256 values against that file, and extract both into the same
`data/trading_corrected_v2/source_records/` directory. Paths inside both archives are relative
to that directory. Use an empty destination, or check existing file hashes before
extracting; do not overwrite modified source files.

From the repository root, with the GitHub CLI installed:

```bash
gh release download jiato-trading-corrected-v2-20261203 --repo ungrandroi/CS769 --pattern 'BFCL_Trading_CorrectedV2_*.zip' --dir data/trading_corrected_v2/archives
```

Verify the downloads before extraction:

```python
from pathlib import Path
import hashlib
import json

root = Path("data/trading_corrected_v2")
for item in json.loads((root / "ARTIFACTS.json").read_text())["archives"]:
    path = root / "archives" / item["file"]
    assert path.stat().st_size == item["bytes"], path.name
    assert hashlib.file_digest(path.open("rb"), "sha256").hexdigest() == item["sha256"], path.name
```

Then extract each verified archive with `python -m zipfile -e ARCHIVE
 data/trading_corrected_v2/source_records` (on one line). Run the exporter as documented in
`README.md` with the pinned Qwen tokenizer. Downloading and extracting sources
does not execute any model calls. The older 2026-12-01 release is a different dataset and cannot reproduce this selection.
