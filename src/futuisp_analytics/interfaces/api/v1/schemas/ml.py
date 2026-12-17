"""Schemas Pydantic para endpoints de Machine Learning."""
from typing import List, Optional
from pydantic import BaseModel, Field


class MetricasModelo(BaseModel):
    """Métricas de evaluación del modelo ML."""
    test_accuracy: float = Field(..., description="Precisión en test set (0-1)", examples=[0.9817])
    test_precision: float = Field(..., description="Precisión de clase positiva", examples=[0.9292])
    test_recall: float = Field(..., description="Recall de clase positiva", examples=[0.9654])
    test_f1: float = Field(..., description="F1-Score", examples=[0.9469])
    test_roc_auc: float | None = Field(..., description="Área bajo curva ROC (None si no está definida)", examples=[0.9971])
    cv_roc_auc: float | None = Field(..., description="ROC-AUC medio por foto (None si no está definido)", examples=[0.9961])
    pr_auc: float | None = Field(None, description="Área bajo la curva precisión-recall")
    precision_at_k: dict[str, float] | None = Field(None, description="Precisión en el top-k de la cartera")
    lift_decil: float | None = Field(None, description="Lift del decil superior")
    brier: float | None = Field(None, description="Brier score de las probabilidades")
    baseline: dict | None = Field(None, description="Métricas de ranking del baseline")
    regla_vieja: dict | None = Field(None, description="Métricas de ranking de la regla heredada")
    promovido: bool | None = Field(None, description="Si el modelo fue promovido a vigente")
    umbrales_nivel: dict[str, float] | None = Field(None, description="Probabilidad mínima (0-1) de cada nivel")
    calidad: dict | None = Field(None, description="Validación del dataset de entrenamiento")


class DatasetInfo(BaseModel):
    """Información del dataset de entrenamiento."""
    samples_train: int | None = Field(None, description="Filas de entrenamiento (no se conserva con el modelo temporal)", examples=[5452])
    samples_test: int | None = Field(None, description="Filas de prueba (no se conserva con el modelo temporal)", examples=[1363])
    churn_rate: float = Field(..., description="Tasa de churn (%)", examples=[16.96])
    filas: int | None = Field(None, description="Filas totales del dataset")
    fotos: int | None = Field(None, description="Fotos (cortes mensuales) del dataset")
    solo_estandar: bool | None = Field(None, description="Entrenado solo con clientes estándar")


class TopFeature(BaseModel):
    """Feature importante del modelo."""
    feature: str = Field(..., description="Nombre de la feature", examples=["dias_pago_ultimos_3m"])
    importance: float = Field(..., description="Importancia relativa (0-1)", examples=[0.3581])


class ResultadoEntrenamiento(BaseModel):
    """Resultado del entrenamiento del modelo."""
    success: bool = Field(..., description="Indica si el entrenamiento fue exitoso", examples=[True])
    model_path: str = Field(..., description="Ruta donde se guardó el modelo")
    metrics: MetricasModelo = Field(..., description="Métricas de evaluación")
    dataset: DatasetInfo = Field(..., description="Información del dataset")
    top_features: List[TopFeature] = Field(..., description="Top 5 features más importantes")


# ✅ ACTUALIZADO: Agregado total_facturas
class MetricasUsuario(BaseModel):
    """Métricas específicas de un usuario."""
    facturas_pendientes: int = Field(..., description="Cantidad de facturas sin pagar", examples=[4])
    deuda_total: float = Field(..., description="Deuda acumulada total", examples=[180000.0])
    promedio_dias_pago: float = Field(..., description="Promedio de días para pagar", examples=[25.3])
    pagos_puntuales: float = Field(..., description="% de pagos puntuales (<10 días)", examples=[15.0])
    total_facturas: int = Field(..., description="Total de facturas históricas", examples=[24])  # ✅ NUEVO


# ✅ NUEVO: Schema para explicación SHAP
class ExplicacionSHAP(BaseModel):
    """Explicación individual de un factor de riesgo usando SHAP."""
    feature: str = Field(..., description="Nombre técnico de la feature", examples=["facturas_pagadas_ultimos_3m"])
    valor: float = Field(..., description="Valor actual de la feature", examples=[0.0])
    impacto_shap: float = Field(..., description="Impacto SHAP (contribución al riesgo)", examples=[0.8342])
    direccion: str = Field(..., description="Dirección del impacto", examples=["aumenta_riesgo"])
    explicacion: str = Field(..., description="Explicación en lenguaje natural", examples=["No pagó ninguna factura últimos 3 meses, aumenta el riesgo"])
    magnitud: float = Field(..., description="Magnitud absoluta del impacto", examples=[0.8342])


# ✅ ACTUALIZADO: Agregado explicacion_shap
class PrediccionUsuario(BaseModel):
    """Predicción de churn para un usuario específico."""
    usuario_id: int = Field(..., description="ID del usuario", examples=[7790])
    nombre_completo: str = Field(..., description="Nombre completo", examples=["María López"])
    telefono: str = Field(..., description="Teléfono", examples=["3109876543"])
    email: str = Field(..., description="Email", examples=["maria@example.com"])
    direccion: str = Field(..., description="Dirección", examples=["Avenida 45 #12-34"])
    probabilidad_retiro: float = Field(..., description="Probabilidad de retiro (0-100%)", examples=[78.5])
    nivel_riesgo: str = Field(..., description="Nivel de riesgo", examples=["ALTO"])
    factores_principales: List[str] = Field(..., description="Factores que contribuyen al riesgo")
    explicacion_shap: List[ExplicacionSHAP] = Field(..., description="Explicación detallada con SHAP values")  # ✅ NUEVO
    recomendacion: str = Field(..., description="Acción recomendada")
    metricas_usuario: MetricasUsuario = Field(..., description="Métricas del usuario")


class UsuarioEnRiesgo(BaseModel):
    """Usuario en riesgo de churn (versión resumida para batch)."""
    usuario_id: int = Field(..., description="ID del usuario", examples=[1234])
    nombre_completo: str = Field(..., description="Nombre completo del usuario", examples=["Juan Pérez"])
    telefono: str = Field(..., description="Teléfono de contacto", examples=["3001234567"])
    email: str = Field(..., description="Email del usuario", examples=["juan@example.com"])
    direccion: str = Field(..., description="Dirección del usuario", examples=["Calle 123 #45-67"])
    probabilidad_retiro: float = Field(..., description="Probabilidad de retiro (%)", examples=[92.3])
    nivel_riesgo: str = Field(..., description="Nivel de riesgo", examples=["CRÍTICO"])
    facturas_pendientes: int = Field(..., description="Facturas sin pagar", examples=[5])
    deuda_total: float = Field(..., description="Deuda total", examples=[250000.0])
    promedio_dias_pago: float = Field(..., description="Días promedio de pago", examples=[45.2])
    total_facturas: int = Field(..., description="Total de facturas históricas", examples=[48])  # ✅ NUEVO


class ResultadoBatch(BaseModel):
    """Resultado de predicción masiva."""
    total_en_riesgo: int = Field(..., description="Total de usuarios en riesgo encontrados", examples=[145])
    riesgo_minimo: float = Field(..., description="Umbral de riesgo aplicado (%)", examples=[70.0])
    usuarios: List[UsuarioEnRiesgo] = Field(..., description="Lista de usuarios en riesgo")


class ModeloActual(BaseModel):
    """Información del modelo actual en producción."""
    fecha_entrenamiento: str = Field(..., description="Fecha de entrenamiento")
    metricas: MetricasModelo = Field(..., description="Métricas del modelo")
    dataset: DatasetInfo = Field(..., description="Dataset usado")
    features_count: int = Field(..., description="Cantidad de features", examples=[34])


class ModeloDisponible(BaseModel):
    """Modelo disponible en el sistema."""
    model_name: str = Field(..., description="Nombre del modelo")
    saved_at: str = Field(..., description="Fecha de guardado")
    test_accuracy: float = Field(..., description="Precisión en test", examples=[0.9817])
    test_roc_auc: float | None = Field(..., description="ROC-AUC", examples=[0.9971])


class InfoModelo(BaseModel):
    """Información completa del modelo."""
    modelo_actual: ModeloActual = Field(..., description="Modelo en uso")
    modelos_disponibles: List[ModeloDisponible] = Field(..., description="Modelos guardados")
    features: List[str] = Field(..., description="Lista de features usadas")


class ListaModelos(BaseModel):
    """Lista de todos los modelos."""
    total_modelos: int = Field(..., description="Total de modelos guardados", examples=[3])
    modelos: List[ModeloDisponible] = Field(..., description="Lista de modelos")