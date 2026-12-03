import logging

from clif_etl.config import PipelineConfig
from clif_etl.mapping import load_mapping
from clif_etl.summary import generate_summary
from clif_etl.transformers.adt import AdtTransformer
from clif_etl.transformers.code_status import CodeStatusTransformer
from clif_etl.transformers.crrt_therapy import CrrtTherapyTransformer
from clif_etl.transformers.ecmo_mcs import EcmoMcsTransformer
from clif_etl.transformers.hospital_diagnosis import HospitalDiagnosisTransformer
from clif_etl.transformers.hospitalization import HospitalizationTransformer
from clif_etl.transformers.labs import LabsTransformer
from clif_etl.transformers.medication_admin_continuous import (
    MedicationAdminContinuousTransformer,
)
from clif_etl.transformers.medication_admin_intermittent import (
    MedicationAdminIntermittentTransformer,
)
from clif_etl.transformers.output import OutputTransformer
from clif_etl.transformers.patient import PatientTransformer
from clif_etl.transformers.patient_assessments import PatientAssessmentsTransformer
from clif_etl.transformers.patient_procedures import PatientProceduresTransformer
from clif_etl.transformers.position import PositionTransformer
from clif_etl.transformers.respiratory_support import RespiratorySupportTransformer
from clif_etl.transformers.vitals import VitalsTransformer

logger = logging.getLogger(__name__)

TRANSFORMER_REGISTRY = {
    "patient": PatientTransformer,
    "hospitalization": HospitalizationTransformer,
    "adt": AdtTransformer,
    "vitals": VitalsTransformer,
    "labs": LabsTransformer,
    "hospital_diagnosis": HospitalDiagnosisTransformer,
    "patient_procedures": PatientProceduresTransformer,
    "respiratory_support": RespiratorySupportTransformer,
    "patient_assessments": PatientAssessmentsTransformer,
    "medication_admin_continuous": MedicationAdminContinuousTransformer,
    "medication_admin_intermittent": MedicationAdminIntermittentTransformer,
    "ecmo_mcs": EcmoMcsTransformer,
    "code_status": CodeStatusTransformer,
    "crrt_therapy": CrrtTherapyTransformer,
    "position": PositionTransformer,
    "output": OutputTransformer,
}


def run_pipeline(config: PipelineConfig, dry_run: bool = False) -> None:
    enabled = [t for t, on in config.clif_tables.items() if on]
    logger.info("Enabled CLIF tables: %s", enabled)

    for table_name in enabled:
        if table_name not in TRANSFORMER_REGISTRY:
            logger.warning("No transformer for '%s', skipping.", table_name)
            continue

        logger.info("--- Processing: %s ---", table_name)

        mapping_path = config.mappings_path / f"{table_name}.yaml"
        if not mapping_path.exists():
            logger.error("Mapping file not found: %s", mapping_path)
            continue

        mapping = load_mapping(mapping_path)

        if dry_run:
            logger.info("[DRY RUN] Mapping validated for %s", table_name)
            continue

        transformer = TRANSFORMER_REGISTRY[table_name](config, mapping)
        lf = transformer.transform()
        df = lf.collect(streaming=True)

        logger.info("  Rows: %d, Columns: %d", df.height, df.width)
        transformer.write_output(df, table_name)
        logger.info("  Written: %s", config.output_path / f"clif_{table_name}.parquet")

        summary = generate_summary(df)
        summary_path = config.output_path / f"clif_{table_name}_summary.csv"
        summary.write_csv(summary_path)
        logger.info("  Summary: %s (%d rows)", summary_path, summary.height)

    logger.info("Pipeline complete.")
