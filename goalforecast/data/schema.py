"""A small, dependency-free DataFrame schema validator.

Upstream CSVs change columns between seasons (football-data.co.uk added and
dropped bookmakers several times), so every loader normalises to a canonical
table and then validates it here. Failing loudly at load time is much cheaper
than training on a silently shifted column.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


class SchemaError(ValueError):
    pass


@dataclass(frozen=True)
class Column:
    name: str
    kind: str  # "int", "float", "str", "datetime", "bool"
    nullable: bool = False
    min: float | None = None
    max: float | None = None
    allowed: tuple | None = None


@dataclass(frozen=True)
class TableSchema:
    name: str
    columns: tuple[Column, ...]
    unique: tuple[str, ...] = field(default_factory=tuple)

    def validate(self, df: pd.DataFrame) -> pd.DataFrame:
        errors: list[str] = []
        missing = [c.name for c in self.columns if c.name not in df.columns]
        if missing:
            raise SchemaError(f"{self.name}: missing columns {missing}")
        for col in self.columns:
            s = df[col.name]
            if not col.nullable and s.isna().any():
                errors.append(f"{col.name}: {int(s.isna().sum())} nulls")
            values = s.dropna()
            if col.kind in ("int", "float") and not pd.api.types.is_numeric_dtype(s):
                errors.append(f"{col.name}: expected numeric, got {s.dtype}")
                continue
            if col.kind == "int" and len(values) and not np.all(np.equal(np.mod(values, 1), 0)):
                errors.append(f"{col.name}: expected whole numbers")
            if col.kind == "datetime" and not pd.api.types.is_datetime64_any_dtype(s):
                errors.append(f"{col.name}: expected datetime, got {s.dtype}")
            if col.min is not None and len(values) and values.min() < col.min:
                errors.append(f"{col.name}: min {values.min()} < {col.min}")
            if col.max is not None and len(values) and values.max() > col.max:
                errors.append(f"{col.name}: max {values.max()} > {col.max}")
            if col.allowed is not None:
                bad = set(values.unique()) - set(col.allowed)
                if bad:
                    errors.append(f"{col.name}: unexpected values {sorted(map(str, bad))[:5]}")
        if self.unique and df.duplicated(list(self.unique)).any():
            errors.append(f"duplicate rows on {list(self.unique)}: {int(df.duplicated(list(self.unique)).sum())}")
        if errors:
            raise SchemaError(f"{self.name}: " + "; ".join(errors))
        return df
