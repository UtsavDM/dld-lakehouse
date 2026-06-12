"""integrated layer — planned, phase 2. (Medallion equivalent: "silver".)

Will parse raw lines with explicit schemas, detect schema drift, de-duplicate
re-downloaded days via MERGE on the natural key (TRANSACTION_NUMBER /
contract id — latest fetch_ts wins), and conform dimensions (area, property
type, usage, transaction group). See config/integrated.yaml.
"""
