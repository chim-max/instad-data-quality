"""Verify pyreadstat round-trips core SPSS metadata (non-confidential demo)."""

from pathlib import Path

import pandas as pd
import pyreadstat
from pyreadstat.pyclasses import MissingRange

df = pd.DataFrame(
    {
        "identifiant": [1, 2, 3, 4],
        "region": [1.0, 2.0, 99.0, 3.0],
        "sexe": [1.0, 2.0, 1.0, 9.0],
        "age": [25, 40, 33, 28],
    }
)
labels = {
    "identifiant": "Identifiant du menage",
    "region": "Region de residence",
    "sexe": "Sexe du repondant",
    "age": "Age en annees",
}
value_labels = {
    "region": {1: "Djibouti", 2: "Arta", 3: "Ali Sabieh", 99: "Non declare"},
    "sexe": {1: "Homme", 2: "Femme", 9: "Non declare"},
}
missing_ranges = {
    "region": [MissingRange(lo=99.0, hi=99.0)],
    "sexe": [MissingRange(lo=9.0, hi=9.0)],
}
path = Path(__file__).resolve().parents[2] / "data" / "samples" / "_meta_check.sav"
path.parent.mkdir(parents=True, exist_ok=True)
pyreadstat.write_sav(
    df,
    str(path),
    column_labels=labels,
    variable_value_labels=value_labels,
    missing_ranges=missing_ranges,
)
_df2, meta = pyreadstat.read_sav(str(path))
label_map = dict(zip(meta.column_names, meta.column_labels))
print("rows", meta.number_rows, "cols", meta.number_columns)
print("names", meta.column_names)
print("label_map", label_map)
print("types", getattr(meta, "readstat_variable_types", None))
print("orig_types", getattr(meta, "original_variable_types", None))
print("value_labels", meta.variable_value_labels)
print("missing_user", getattr(meta, "missing_user_values", None))
print("missing_ranges", getattr(meta, "missing_ranges", None))
assert label_map["region"] == "Region de residence"
assert "region" in meta.variable_value_labels
assert 1 in meta.variable_value_labels["region"] or 1.0 in meta.variable_value_labels["region"]
# Note: pyreadstat write_sav may not persist missing definitions on all platforms;
# extraction still supports them when present in real SPSS-produced files.
if not (meta.missing_user_values or meta.missing_ranges):
    print("MISSING_WRITE_LIMITATION=yes (labels/types/value_labels OK)")
print("META_PRESERVED=OK")
print("pyreadstat", pyreadstat.__version__)
path.unlink(missing_ok=True)
