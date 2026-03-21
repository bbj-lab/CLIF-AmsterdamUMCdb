import argparse
import logging
from pathlib import Path

from clif_etl.config import load_config
from clif_etl.pipeline import run_pipeline


def main():
    parser = argparse.ArgumentParser(
        description="AmsterdamUMCdb to CLIF v2.1 ELT Pipeline"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default="config.yaml",
        help="Path to config YAML file",
    )
    parser.add_argument(
        "--tables",
        nargs="*",
        default=None,
        help="Override: only build these tables (e.g., patient hospitalization)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate config and mappings without running transforms",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    config = load_config(args.config)

    if args.tables:
        for t in config.clif_tables:
            config.clif_tables[t] = 1 if t in args.tables else 0

    run_pipeline(config, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
