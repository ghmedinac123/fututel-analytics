"""CLI de churn: `python -m futuisp_analytics.cli.churn {entrenar,puntuar}`."""
import argparse
import asyncio
import json
import logging
import os
import sys
from datetime import date
from pathlib import Path

from futuisp_analytics.domain.value_objects.poblacion import Poblacion

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DATASET_INVALIDO = 2

_VARIABLES_HILOS = (
    "OMP_NUM_THREADS",
    "POLARS_MAX_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="futuisp_analytics.cli.churn")
    p.add_argument("accion", choices=("entrenar", "puntuar"))
    p.add_argument(
        "--poblacion",
        choices=[v.value for v in Poblacion],
        default=None,
        help="población: estandar, con_gracia (defecto) o todos",
    )
    p.add_argument("--todos", action="store_true", help="alias de --poblacion todos")
    p.add_argument("--optuna", type=int, default=0, metavar="N", help="intentos de Optuna")
    p.add_argument("--archivar-legado", action="store_true", help="archiva modelos viejos")
    p.add_argument("--models-dir", type=Path, default=Path("models"))
    return p


def _poblacion(args: argparse.Namespace) -> Poblacion | None:
    """`--poblacion` gana sobre `--todos`; sin flags, None (entrenar usa CON_GRACIA)."""
    if args.poblacion is not None:
        return Poblacion(args.poblacion)
    return Poblacion.TODOS if args.todos else None


def _limitar_hilos() -> None:
    """Fija los hilos antes de importar polars y xgboost (que leen el entorno al cargar)."""
    for nombre in _VARIABLES_HILOS:
        os.environ.setdefault(nombre, "2")


async def _ejecutar(args: argparse.Namespace) -> dict:
    from futuisp_analytics.application.churn import jobs
    from futuisp_analytics.infrastructure.database.connection import db_manager
    from futuisp_analytics.infrastructure.ml.almacen_churn import AlmacenChurn
    from futuisp_analytics.infrastructure.ml.hechos_churn import ExtractorHechosChurn

    almacen = AlmacenChurn(args.models_dir)
    if args.archivar_legado:
        almacen.archivar_legado()
    poblacion = _poblacion(args)
    db_manager.initialize()
    try:
        async with db_manager.get_session() as session:
            fuente = ExtractorHechosChurn(session)
            if args.accion == "entrenar":
                return await jobs.entrenar(
                    fuente, almacen, date.today(), poblacion or Poblacion.CON_GRACIA,
                    optuna_trials=args.optuna
                )
            return await jobs.puntuar(fuente, almacen, date.today(), poblacion)
    finally:
        await db_manager.close()


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada; devuelve el código de salida."""
    logging.basicConfig(stream=sys.stdout, level=logging.INFO)
    args = _parser().parse_args(argv)
    _limitar_hilos()
    from futuisp_analytics.application.churn.calidad import DatasetInvalido

    try:
        resumen = asyncio.run(_ejecutar(args))
        print(json.dumps(resumen, ensure_ascii=False, allow_nan=False, indent=2, default=str))
    except DatasetInvalido as exc:
        logging.getLogger(__name__).error("Dataset inválido: %s", exc)
        return EXIT_DATASET_INVALIDO
    except Exception:
        logging.getLogger(__name__).exception("Falló la ejecución de churn")
        return EXIT_ERROR
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
