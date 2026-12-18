"""Tests del CLI de churn sin BD real."""
from contextlib import asynccontextmanager

import pytest

from futuisp_analytics.application.churn import jobs
from futuisp_analytics.application.churn.calidad import DatasetInvalido
from futuisp_analytics.cli import churn as cli
from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.database.connection import db_manager

HILOS = ("OMP_NUM_THREADS", "POLARS_MAX_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


@pytest.fixture(autouse=True)
def _entorno_restaurado(monkeypatch):
    """Registra las variables de hilos para que pytest las restaure tras cada test."""
    for nombre in HILOS:
        monkeypatch.setenv(nombre, "x")
        monkeypatch.delenv(nombre)


def test_limitar_hilos(monkeypatch):
    monkeypatch.setenv("OMP_NUM_THREADS", "8")
    cli._limitar_hilos()
    import os

    assert os.environ["OMP_NUM_THREADS"] == "8"
    assert all(os.environ[n] == "2" for n in HILOS[1:])


@pytest.fixture
def sin_bd(monkeypatch):
    @asynccontextmanager
    async def sesion():
        yield object()

    async def cerrar():
        return None

    monkeypatch.setattr(db_manager, "initialize", lambda: None)
    monkeypatch.setattr(db_manager, "get_session", sesion)
    monkeypatch.setattr(db_manager, "close", cerrar)


@pytest.mark.parametrize(
    ("error", "codigo"), [(DatasetInvalido("x"), 2), (RuntimeError("x"), 1)]
)
def test_main_codigos_de_error(sin_bd, monkeypatch, tmp_path, error, codigo):
    async def falla(*args, **kwargs):
        raise error

    monkeypatch.setattr(jobs, "entrenar", falla)
    assert cli.main(["entrenar", "--models-dir", str(tmp_path)]) == codigo


def test_main_ok_imprime_resumen(sin_bd, monkeypatch, tmp_path, capsys):
    async def ok(*args, **kwargs):
        return {"version": "v1"}

    monkeypatch.setattr(jobs, "puntuar", ok)
    assert cli.main(["puntuar", "--models-dir", str(tmp_path)]) == 0
    assert '"version": "v1"' in capsys.readouterr().out


@pytest.mark.parametrize(
    ("accion", "flags", "esperada"),
    [
        ("entrenar", [], Poblacion.CON_GRACIA),
        ("puntuar", [], None),
    ],
)
def test_poblacion_sin_flags(sin_bd, monkeypatch, tmp_path, accion, flags, esperada):
    recibidas = []

    async def captura(fuente, almacen, hoy, poblacion, **kwargs):
        recibidas.append(poblacion)
        return {}

    monkeypatch.setattr(jobs, accion, captura)
    assert cli.main([accion, "--models-dir", str(tmp_path), *flags]) == 0
    assert recibidas == [esperada]


@pytest.mark.parametrize(
    ("flags", "esperada"),
    [
        (["--todos"], Poblacion.TODOS),
        (["--poblacion", "estandar"], Poblacion.ESTANDAR),
        (["--todos", "--poblacion", "estandar"], Poblacion.ESTANDAR),
    ],
)
@pytest.mark.parametrize("accion", ["entrenar", "puntuar"])
def test_poblacion_pasada_a_jobs(sin_bd, monkeypatch, tmp_path, accion, flags, esperada):
    recibidas = []

    async def captura(fuente, almacen, hoy, poblacion, **kwargs):
        recibidas.append(poblacion)
        return {}

    monkeypatch.setattr(jobs, accion, captura)
    assert cli.main([accion, "--models-dir", str(tmp_path), *flags]) == 0
    assert recibidas == [esperada]
