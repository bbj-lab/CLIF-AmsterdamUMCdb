"""Build the OMOP concept to procedure code crosswalk used by patient_procedures.

The AMSTEL mapping in ref/AMSTEL/data/mappings/ identifies each procedure by its
OMOP concept_id, which is not a procedure code. This script looks up every concept
the pipeline keeps from that file in the OMOP vocabulary of an OHDSI WebAPI server,
and writes each concept's code and vocabulary to the file named under
procedure_codes in mappings/patient_procedures.yaml.

It stops without writing if a concept is missing from the vocabulary, or belongs to
a vocabulary that has no entry in format_map. It also reports concepts whose name
in the vocabulary differs from the name in the AMSTEL file.

Usage, from the repository folder:
    uv run python scripts/build_procedure_codes.py
    uv run python scripts/build_procedure_codes.py --webapi https://atlas.example.org/WebAPI
"""

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import polars as pl
import yaml

REPO = Path(__file__).resolve().parent.parent
DEFAULT_WEBAPI = "https://atlas-demo.ohdsi.org/WebAPI"


def call(url: str, payload: list[int] | None = None):
    """GET url, or POST payload as JSON, and return the decoded JSON response."""
    headers = {"User-Agent": "clif-amsterdamumcdb-etl", "Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--webapi",
        default=DEFAULT_WEBAPI,
        help=f"OHDSI WebAPI base URL (default: {DEFAULT_WEBAPI})",
    )
    parser.add_argument(
        "--source-key",
        help=(
            "WebAPI source whose vocabulary to use "
            "(default: the server's priority vocabulary)"
        ),
    )
    args = parser.parse_args()

    with open(REPO / "mappings" / "patient_procedures.yaml") as f:
        raw = yaml.safe_load(f)
    amstel = raw["amstel_mapping"]
    codes = raw["procedure_codes"]
    out_path = REPO / codes["path"]

    # The same AMSTEL rows that the patient_procedures transformer keeps
    amstel_concepts = (
        pl.read_csv(REPO / amstel["path"], infer_schema_length=1000)
        .filter(
            (pl.col(amstel["concept_id_column"]) != 0)
            & (
                pl.col(amstel["domain_id_column"])
                == amstel.get("domain_filter", "Procedure")
            )
        )
        .select(
            pl.col(amstel["concept_id_column"]).cast(pl.Int64).alias("concept_id"),
            pl.col(amstel["concept_name_column"]).alias("amstel_name"),
        )
        .unique()
    )
    ids = amstel_concepts["concept_id"].unique().sort().to_list()

    base = args.webapi.rstrip("/")
    key = args.source_key or call(f"{base}/source/priorityVocabulary")["sourceKey"]
    version = call(f"{base}/vocabulary/{key}/info").get("version", "unknown")
    found = pl.DataFrame(
        call(f"{base}/vocabulary/{key}/lookup/identifiers", ids),
        infer_schema_length=None,
    ).select(
        pl.col("CONCEPT_ID").cast(pl.Int64).alias(codes["concept_id_column"]),
        pl.col("CONCEPT_CODE").cast(pl.Utf8).alias(codes["code_column"]),
        pl.col("CONCEPT_NAME").alias("concept_name"),
        pl.col("VOCABULARY_ID").alias(codes["vocabulary_column"]),
        pl.col("STANDARD_CONCEPT").alias("standard_concept"),
        pl.col("INVALID_REASON").alias("invalid_reason"),
        pl.lit(version).alias("vocabulary_version"),
    )

    missing = sorted(set(ids) - set(found[codes["concept_id_column"]].to_list()))
    if missing:
        sys.exit(
            f"Not found in vocabulary {key} ({version}): {missing}. Nothing written."
        )
    unmapped = found.filter(
        ~pl.col(codes["vocabulary_column"]).is_in(list(codes["format_map"]))
    )
    if unmapped.height:
        sys.exit(
            "Vocabularies missing from format_map in patient_procedures.yaml:\n"
            f"{unmapped}\nNothing written."
        )

    renamed = amstel_concepts.join(
        found, left_on="concept_id", right_on=codes["concept_id_column"]
    ).filter(pl.col("amstel_name") != pl.col("concept_name"))
    for row in renamed.iter_rows(named=True):
        print(
            f"Name differs for {row['concept_id']}: AMSTEL '{row['amstel_name']}', "
            f"vocabulary '{row['concept_name']}'"
        )

    found = found.sort(codes["concept_id_column"])
    found.write_csv(out_path)
    counts = ", ".join(
        f"{v} {n}"
        for v, n in found[codes["vocabulary_column"]]
        .value_counts(sort=True)
        .iter_rows()
    )
    print(
        f"Wrote {found.height} concepts ({counts}) from {base}, source {key}, "
        f"vocabulary {version}, to {codes['path']}"
    )


if __name__ == "__main__":
    main()
