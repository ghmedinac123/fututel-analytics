"""Value Object: población de clientes sobre la que se calcula el score."""
from enum import Enum


class Poblacion(str, Enum):
    """
    Qué clientes entran en un cálculo.

    - ESTANDAR: plantilla estándar (diapago=2, corteautomatico=15), sin crédito.
    - CON_GRACIA (defecto): cualquier plantilla, sin crédito.
    - TODOS: sin filtro.
    """

    ESTANDAR = "estandar"
    CON_GRACIA = "con_gracia"
    TODOS = "todos"

    @classmethod
    def resolver(
        cls, poblacion: "Poblacion | None", solo_estandar: bool | None
    ) -> "Poblacion":
        """`poblacion` gana; si no, `solo_estandar` (true→ESTANDAR, false→TODOS); si no, CON_GRACIA."""
        if poblacion is not None:
            return poblacion
        if solo_estandar is None:
            return cls.CON_GRACIA
        return cls.ESTANDAR if solo_estandar else cls.TODOS

    @property
    def exige_plantilla_estandar(self) -> bool:
        """True si solo entran clientes con diapago=2 y corteautomatico=15."""
        return self is Poblacion.ESTANDAR

    @property
    def excluye_promesas(self) -> bool:
        """True si se excluyen clientes con fila en `credito` (promesas de pago)."""
        return self is not Poblacion.TODOS
