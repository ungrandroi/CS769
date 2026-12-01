# Full-data availability

The complete vehicle dataset is now published at [main/data/vehicle](https://github.com/ungrandroi/CS769/tree/main/data/vehicle). It follows the travel selected-trajectory format and includes 102 representatives, all 600 candidates and historical source archives.

The exact raw archive inventoried by this report is at [source_records/raw_export](https://github.com/ungrandroi/CS769/tree/main/data/vehicle/source_records/raw_export). Use that directory as --data-root when running this report publication verifier. This report branch retains figures, tables, frozen source and hashes.

All original and corrected trajectories and API logs remain preserved locally.
[data_manifest.json](data_manifest.json) inventories the prepared data files
with SHA-256 hashes and original-source hashes. The archived layout, relative to source_records/raw_export, is:

```text
models/<alias>/identity/<entry_id>/rep_{0,1,2}.json.gz
models/<alias>/steps_1_3/<entry_id>/...
identity_outputs/<alias>.jsonl.gz
requests/<alias>.jsonl.gz
requests_delta/<alias>.jsonl.gz
original_run/models/<alias>/identity/<entry_id>/rep_{0,1,2}.json.gz
original_run/requests/<alias>.jsonl.gz
original_run/recoveries/...
original_run/pilot/...
smoke/...
```

There are 480 corrected and 480 original Identity trajectories. All 480 new
graphs, 160 boundaries and rendered requests are retained. The combined
`requests/` logs include original and corrective API attempts; `requests_delta/`
is a subset and must not be added again when computing expense.

Existing `.json.gz` evidence is copied byte for byte. Plain JSONL is compressed
losslessly; manifest source hashes refer to its decompressed bytes. The data location is linked above. Private API keys,
environments, caches and account-limit receipts are not part of this dataset.

The November 30 history-token figure bundle is included in this Git publication:
it contains derived measurements and charts, without full prompts or responses.
