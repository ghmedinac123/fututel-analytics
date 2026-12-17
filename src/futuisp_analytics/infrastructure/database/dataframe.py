"""Conversión única de resultados SQL a DataFrame de Polars."""
import polars as pl


def resultado_a_dataframe(result) -> pl.DataFrame:
    """Convierte un CursorResult en DataFrame; Decimal pasa a Float64."""
    columnas = list(result.keys())
    filas = result.fetchall()
    if not filas:
        return pl.DataFrame({col: [] for col in columnas})
    df = pl.DataFrame(
        {col: [fila[i] for fila in filas] for i, col in enumerate(columnas)},
        infer_schema_length=None,
    )
    decimales = [c for c, t in df.schema.items() if isinstance(t, pl.Decimal)]
    if decimales:
        df = df.with_columns(pl.col(decimales).cast(pl.Float64))
    return df
