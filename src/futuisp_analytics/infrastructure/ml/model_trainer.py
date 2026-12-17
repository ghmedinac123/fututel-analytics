"""
Model Trainer para predicción de churn usando XGBoost.
Entrena, valida y evalúa modelos de Machine Learning.
✅ VERSIÓN MEJORADA: Con logs detallados de Optuna
"""
from typing import Dict, Tuple, Optional
from datetime import datetime
import polars as pl
import xgboost as xgb
from sklearn.model_selection import train_test_split, cross_val_score
from sklearn.metrics import (
    accuracy_score, 
    precision_score, 
    recall_score, 
    f1_score,
    roc_auc_score,
    classification_report,
    confusion_matrix
)
import numpy as np
import optuna
from optuna.samplers import TPESampler

from futuisp_analytics.infrastructure.config.logging import logger


class ChurnModelTrainer:
    """Entrena y evalúa modelos de predicción de churn."""
    
    def __init__(self):
        self.model: Optional[xgb.XGBClassifier] = None
        self.feature_names: Optional[list[str]] = None
        self.training_date: Optional[datetime] = None
        self.metrics: Optional[Dict] = None
        self.best_params: Optional[Dict] = None
    
    def train(
        self, 
        df: pl.DataFrame,
        feature_names: list[str],
        test_size: float = 0.2,
        random_state: int = 42,
        use_optuna: bool = False,
        n_trials: int = 50
    ) -> Dict:
        """Entrena modelo XGBoost con validación."""
        logger.info("=" * 80)
        logger.info("INICIANDO ENTRENAMIENTO DE MODELO DE CHURN")
        if use_optuna:
            logger.info(f"✅ Optimización con Optuna activada ({n_trials} trials)")
        logger.info("=" * 80)
        
        self.feature_names = feature_names
        self.training_date = datetime.now()
        
        # Preparar datos
        logger.info("Preparando dataset...")
        X, y = self._prepare_data(df, feature_names)
        
        # Información del dataset
        total_samples = len(y)
        churn_count = int(y.sum())
        active_count = total_samples - churn_count
        churn_rate = (churn_count / total_samples) * 100
        
        logger.info(f"Dataset preparado:")
        logger.info(f"  - Total usuarios: {total_samples}")
        logger.info(f"  - RIESGO (1): {churn_count} ({churn_rate:.2f}%)")
        logger.info(f"  - ESTABLE (0): {active_count} ({100-churn_rate:.2f}%)")
        logger.info(f"  - Features: {len(feature_names)}")
        
        # Split train/test
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, 
            test_size=test_size, 
            random_state=random_state,
            stratify=y
        )
        
        logger.info(f"Split: {len(X_train)} train, {len(X_test)} test")
        
        # Entrenar modelo
        logger.info("Entrenando XGBoost...")
        self.model = self._train_xgboost(
            X_train, y_train,
            use_optuna=use_optuna,
            n_trials=n_trials
        )
        
        # Evaluar modelo
        logger.info("Evaluando modelo...")
        self.metrics = self._evaluate_model(
            X_train, X_test, 
            y_train, y_test
        )
        
        if self.best_params:
            self.metrics["best_params"] = self.best_params
        
        # Feature importance
        self._log_feature_importance()
        
        logger.info("=" * 80)
        logger.info("ENTRENAMIENTO COMPLETADO")
        logger.info("=" * 80)
        
        return self.metrics
    
    def predict_proba(self, df: pl.DataFrame) -> np.ndarray:
        """Predice probabilidad de churn para usuarios."""
        if self.model is None:
            raise ValueError("Modelo no entrenado. Ejecuta train() primero.")
        
        X = self._prepare_features(df, self.feature_names)
        probas = self.model.predict_proba(X)
        
        return probas
    
    def predict(self, df: pl.DataFrame) -> np.ndarray:
        """Predice clase (0=ESTABLE, 1=RIESGO)."""
        if self.model is None:
            raise ValueError("Modelo no entrenado. Ejecuta train() primero.")
        
        X = self._prepare_features(df, self.feature_names)
        
        return self.model.predict(X)
    
    def _prepare_data(
        self, 
        df: pl.DataFrame, 
        feature_names: list[str]
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Prepara X (features) e y (target) desde DataFrame."""
        y = df.select("target_churn").to_numpy().flatten()
        X = self._prepare_features(df, feature_names)
        return X, y
    
    def _prepare_features(
        self, 
        df: pl.DataFrame, 
        feature_names: list[str]
    ) -> np.ndarray:
        """Extrae solo las features necesarias en el orden correcto."""
        X = df.select(feature_names).to_numpy()
        X = np.nan_to_num(X, nan=0.0, posinf=999999, neginf=-999999)
        return X
    
    def _optimize_hyperparameters(
        self,
        X_train: np.ndarray,
        y_train: np.ndarray,
        X_val: np.ndarray,
        y_val: np.ndarray,
        n_trials: int = 50
    ) -> Dict:
        """
        ✅ MEJORADO: Optimiza hiperparámetros con logs detallados.
        """
        logger.info(f"🔍 Optimizando hiperparámetros con Optuna ({n_trials} trials)...")
        logger.info("⏱️  Esto puede tomar 15-20 minutos...")
        logger.info("📊 Verás el progreso de cada trial en tiempo real")
        logger.info("")
        
        # Calcular scale_pos_weight
        n_negative = (y_train == 0).sum()
        n_positive = (y_train == 1).sum()
        base_scale_pos_weight = n_negative / n_positive if n_positive > 0 else 1
        
        # ✅ Variables para tracking
        self.trial_count = 0
        self.best_score_so_far = 0.0
        
        def objective(trial):
            """Función objetivo con logs detallados."""
            self.trial_count += 1
            
            params = {
                "n_estimators": trial.suggest_int("n_estimators", 100, 500),
                "max_depth": trial.suggest_int("max_depth", 3, 10),
                "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.3, log=True),
                "subsample": trial.suggest_float("subsample", 0.6, 1.0),
                "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
                "gamma": trial.suggest_float("gamma", 0, 5),
                "reg_alpha": trial.suggest_float("reg_alpha", 0, 10),
                "reg_lambda": trial.suggest_float("reg_lambda", 0, 10),
                "min_child_weight": trial.suggest_int("min_child_weight", 1, 10),
                "scale_pos_weight": trial.suggest_float(
                    "scale_pos_weight",
                    base_scale_pos_weight * 0.7,
                    base_scale_pos_weight * 1.3
                ),
                "objective": "binary:logistic",
                "eval_metric": "logloss",
                "n_jobs": -1,
                "random_state": 42,
                "verbosity": 0,
            }
            
            # ✅ LOG: Inicio del trial
            logger.info(f"🔄 Trial {self.trial_count}/{n_trials}")
            logger.info(f"   Parámetros: n_estimators={params['n_estimators']}, "
                       f"max_depth={params['max_depth']}, "
                       f"lr={params['learning_rate']:.4f}")
            
            # Entrenar modelo
            model = xgb.XGBClassifier(**params)
            model.fit(X_train, y_train, verbose=False)
            
            # Evaluar
            preds = model.predict_proba(X_val)[:, 1]
            score = roc_auc_score(y_val, preds)
            
            # ✅ LOG: Resultado del trial
            if score > self.best_score_so_far:
                self.best_score_so_far = score
                logger.info(f"   ✅ ROC-AUC: {score:.4f} (🎯 NUEVO MEJOR!)")
            else:
                logger.info(f"   📊 ROC-AUC: {score:.4f} (mejor: {self.best_score_so_far:.4f})")
            
            # ✅ LOG: Resumen cada 5 trials
            if self.trial_count % 5 == 0:
                logger.info("")
                logger.info(f"📈 PROGRESO: {self.trial_count}/{n_trials} trials completados")
                logger.info(f"🏆 Mejor ROC-AUC hasta ahora: {self.best_score_so_far:.4f}")
                logger.info("")
            
            return score
        
        # ✅ Activar logs de Optuna (nivel INFO)
        optuna.logging.set_verbosity(optuna.logging.INFO)
        
        # Crear estudio
        study = optuna.create_study(
            direction="maximize",
            sampler=TPESampler(seed=42),
            study_name="churn_xgboost_optimization"
        )
        
        # ✅ Ejecutar optimización SIN progress bar (usamos logs custom)
        logger.info("=" * 80)
        logger.info("🚀 INICIANDO BÚSQUEDA DE HIPERPARÁMETROS")
        logger.info("=" * 80)
        logger.info("")
        
        study.optimize(
            objective, 
            n_trials=n_trials,
            show_progress_bar=False,  # ✅ Desactivado para usar logs custom
            n_jobs=1
        )
        
        # Resultados finales
        best_params = study.best_params
        best_score = study.best_value
        
        logger.info("")
        logger.info("=" * 80)
        logger.info("✅ OPTIMIZACIÓN COMPLETADA")
        logger.info("=" * 80)
        logger.info(f"🏆 Mejor ROC-AUC: {best_score:.4f}")
        logger.info("")
        logger.info("📋 Mejores hiperparámetros encontrados:")
        for key, value in best_params.items():
            if isinstance(value, float):
                logger.info(f"   {key:25s} : {value:.4f}")
            else:
                logger.info(f"   {key:25s} : {value}")
        logger.info("=" * 80)
        logger.info("")
        
        # Agregar parámetros fijos
        best_params.update({
            "objective": "binary:logistic",
            "eval_metric": "logloss",
            "n_jobs": -1,
            "random_state": 42,
            "verbosity": 0,
        })
        
        return best_params
    
    def _train_xgboost(
        self, 
        X_train: np.ndarray, 
        y_train: np.ndarray,
        use_optuna: bool = False,
        n_trials: int = 50
    ) -> xgb.XGBClassifier:
        """Entrena modelo XGBoost."""
        
        if use_optuna:
            # Split adicional para validación
            X_t, X_val, y_t, y_val = train_test_split(
                X_train, y_train, 
                test_size=0.2, 
                random_state=42, 
                stratify=y_train
            )
            
            # Optimizar
            best_params = self._optimize_hyperparameters(
                X_t, y_t, X_val, y_val, n_trials
            )
            
            self.best_params = best_params
            
            # Entrenar modelo final
            logger.info("🎯 Entrenando modelo final con mejores parámetros...")
            model = xgb.XGBClassifier(**best_params)
            
        else:
            # Parámetros hardcoded
            n_negative = (y_train == 0).sum()
            n_positive = (y_train == 1).sum()
            scale_pos_weight = n_negative / n_positive if n_positive > 0 else 1
            
            logger.info(f"Scale pos weight: {scale_pos_weight:.2f}")
            
            model = xgb.XGBClassifier(
                n_estimators=200,
                max_depth=6,
                learning_rate=0.1,
                subsample=0.8,
                colsample_bytree=0.8,
                scale_pos_weight=scale_pos_weight,
                gamma=0.1,
                reg_alpha=0.1,
                reg_lambda=1.0,
                n_jobs=-1,
                random_state=42,
                objective='binary:logistic',
                eval_metric='logloss',
                verbosity=0
            )
        
        # Entrenar
        start_time = datetime.now()
        model.fit(X_train, y_train)
        training_time = (datetime.now() - start_time).total_seconds()
        
        logger.info(f"✅ Entrenamiento completado en {training_time:.2f} segundos")
        
        return model
    
    def _evaluate_model(
        self,
        X_train: np.ndarray,
        X_test: np.ndarray,
        y_train: np.ndarray,
        y_test: np.ndarray
    ) -> Dict:
        """Evalúa modelo con múltiples métricas."""
        
        y_train_pred = self.model.predict(X_train)
        y_test_pred = self.model.predict(X_test)
        y_test_proba = self.model.predict_proba(X_test)[:, 1]
        
        metrics = {
            "training_date": self.training_date.isoformat(),
            "samples_total": len(y_train) + len(y_test),
            "samples_train": len(y_train),
            "samples_test": len(y_test),
            "churn_rate": float((y_train.sum() + y_test.sum()) / (len(y_train) + len(y_test)) * 100),
            "train_accuracy": float(accuracy_score(y_train, y_train_pred)),
            "train_precision": float(precision_score(y_train, y_train_pred, zero_division=0)),
            "train_recall": float(recall_score(y_train, y_train_pred, zero_division=0)),
            "train_f1": float(f1_score(y_train, y_train_pred, zero_division=0)),
            "test_accuracy": float(accuracy_score(y_test, y_test_pred)),
            "test_precision": float(precision_score(y_test, y_test_pred, zero_division=0)),
            "test_recall": float(recall_score(y_test, y_test_pred, zero_division=0)),
            "test_f1": float(f1_score(y_test, y_test_pred, zero_division=0)),
            "test_roc_auc": float(roc_auc_score(y_test, y_test_proba)),
            "confusion_matrix": confusion_matrix(y_test, y_test_pred).tolist(),
        }
        
        # Cross-validation
        logger.info("Ejecutando validación cruzada...")
        cv_scores = cross_val_score(
            self.model, 
            X_train, 
            y_train, 
            cv=5, 
            scoring='roc_auc',
            n_jobs=-1
        )
        
        metrics["cv_roc_auc_mean"] = float(cv_scores.mean())
        metrics["cv_roc_auc_std"] = float(cv_scores.std())
        
        # Log resultados
        logger.info("\n" + "=" * 80)
        logger.info("MÉTRICAS DEL MODELO")
        logger.info("=" * 80)
        logger.info(f"Dataset: {metrics['samples_train']} train / {metrics['samples_test']} test")
        logger.info(f"Tasa de Churn: {metrics['churn_rate']:.2f}%")
        logger.info("")
        logger.info("TRAIN SET:")
        logger.info(f"  Accuracy:  {metrics['train_accuracy']:.4f}")
        logger.info(f"  Precision: {metrics['train_precision']:.4f}")
        logger.info(f"  Recall:    {metrics['train_recall']:.4f}")
        logger.info(f"  F1-Score:  {metrics['train_f1']:.4f}")
        logger.info("")
        logger.info("TEST SET:")
        logger.info(f"  Accuracy:  {metrics['test_accuracy']:.4f}")
        logger.info(f"  Precision: {metrics['test_precision']:.4f}")
        logger.info(f"  Recall:    {metrics['test_recall']:.4f}")
        logger.info(f"  F1-Score:  {metrics['test_f1']:.4f}")
        logger.info(f"  ROC-AUC:   {metrics['test_roc_auc']:.4f}")
        logger.info("")
        logger.info("CROSS-VALIDATION (5-fold):")
        logger.info(f"  ROC-AUC: {metrics['cv_roc_auc_mean']:.4f} (±{metrics['cv_roc_auc_std']:.4f})")
        logger.info("")
        
        cm = metrics["confusion_matrix"]
        logger.info("MATRIZ DE CONFUSIÓN:")
        logger.info(f"  TN: {cm[0][0]:4d}  |  FP: {cm[0][1]:4d}")
        logger.info(f"  FN: {cm[1][0]:4d}  |  TP: {cm[1][1]:4d}")
        logger.info("=" * 80 + "\n")
        
        logger.info("REPORTE DE CLASIFICACIÓN:")
        logger.info("\n" + classification_report(
            y_test, 
            y_test_pred,
            target_names=['ESTABLE', 'RIESGO'],
            digits=4
        ))
        
        return metrics
    
    def _log_feature_importance(self):
        """Log de las features más importantes."""
        importance = self.model.feature_importances_
        df_importance = pl.DataFrame({
            "feature": self.feature_names,
            "importance": importance
        }).sort("importance", descending=True)
        
        logger.info("\n" + "=" * 80)
        logger.info("TOP 10 FEATURES MÁS IMPORTANTES")
        logger.info("=" * 80)
        
        for row in df_importance.head(10).iter_rows(named=True):
            logger.info(f"  {row['feature']:35s} {row['importance']:.4f}")
        
        logger.info("=" * 80 + "\n")
    
    def get_feature_importance(self) -> pl.DataFrame:
        """Retorna DataFrame con feature importance."""
        if self.model is None:
            raise ValueError("Modelo no entrenado")
        
        return pl.DataFrame({
            "feature": self.feature_names,
            "importance": self.model.feature_importances_
        }).sort("importance", descending=True)