"""Extract files -> raw Delta table, as a plain Spark batch job.

The raw layer keeps every extracted line VERBATIM as a string, plus two
lineage columns (which file it came from, when it was loaded). No parsing
happens here — so a change in the source's schema can never break this
load. Parsing, typing and de-duplication belong to the integrated layer.

MVP simplification (ADR 0002): each run rebuilds the table from all extract
files (mode=overwrite). At this data volume (~1.5M rows/year) that costs
seconds, is fully idempotent, and needs no state. Incremental/streaming
loads are a later phase.

Runs under WSL2 — Windows-native Spark needs winutils shims (see README):

    python -m raw.load_raw --dataset transactions
"""
from __future__ import annotations

import argparse

import yaml
from pyspark.sql import SparkSession
from pyspark.sql import functions as F


def build_spark(app: str) -> SparkSession:
    return (
        SparkSession.builder.appName(app)
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog",
            "org.apache.spark.sql.delta.catalog.DeltaCatalog",
        )
        .getOrCreate()
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset", required=True, choices=["transactions", "rents"])
    ap.add_argument("--config", default="config/raw.yaml")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    extracts = f"{cfg['paths']['extracts_dir']}/{args.dataset}"
    target = f"{cfg['paths']['raw_dir']}/{args.dataset}"

    spark = build_spark(f"raw_{args.dataset}")
    df = (
        spark.read.option("recursiveFileLookup", "true")
        .option("pathGlobFilter", "*.jsonl.gz")  # ignores in-flight .tmp files
        .text(extracts)
        .select(
            F.col("value").alias("raw_line"),
            F.input_file_name().alias("source_file"),
            F.current_timestamp().alias("loaded_at"),
        )
    )
    df.write.format("delta").mode("overwrite").save(target)

    count = spark.read.format("delta").load(target).count()
    print(f"raw/{args.dataset}: {count} lines loaded to {target}")


if __name__ == "__main__":
    main()
