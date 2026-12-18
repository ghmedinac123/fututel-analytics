from futuisp_analytics.domain.value_objects.poblacion import Poblacion as Pb


def test_resolver():
    assert Pb.resolver(None, None) is Pb.CON_GRACIA
    assert Pb.resolver(None, True) is Pb.ESTANDAR
    assert Pb.resolver(None, False) is Pb.TODOS
    assert Pb.resolver(Pb.TODOS, True) is Pb.TODOS


def test_propiedades():
    assert Pb.ESTANDAR.exige_plantilla_estandar and not Pb.CON_GRACIA.exige_plantilla_estandar
    assert Pb.ESTANDAR.excluye_promesas and Pb.CON_GRACIA.excluye_promesas
    assert not Pb.TODOS.excluye_promesas
