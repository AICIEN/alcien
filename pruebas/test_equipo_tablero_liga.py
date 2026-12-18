"""La liga de un correo puede traer la tienda ya escrita: /?tienda=mitienda.com.mx (y /ig igual)."""
import pytest

from pruebas.test_web import buzon, cliente  # noqa: F401  (fixtures)


@pytest.mark.parametrize("ruta", ["/", "/ig"])
@pytest.mark.parametrize("tienda", ["mitienda.com.mx", "https://www.mi-tienda.mx/tienda", "tienda.mx/productos/"])
def test_tienda_valida_queda_escrita(cliente, ruta, tienda):
    r = cliente.get(ruta, query_string={"tienda": tienda, "utm_source": "correo"})
    assert r.status_code == 200
    assert f'value="{tienda}"' in r.get_data(as_text=True)


@pytest.mark.parametrize("ruta", ["/", "/ig"])
@pytest.mark.parametrize("tienda", ['"><script>alert(1)</script>.mx', "javascript:alert(1)", "no es tienda",
                                    "localhost", "a" * 195 + ".com.mx", "mitienda.com.mx?x=1", ""])
def test_tienda_invalida_se_ignora(cliente, ruta, tienda):
    r = cliente.get(ruta, query_string={"tienda": tienda})
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'id="url" name="url"' in html
    assert "<script>alert" not in html and "javascript:alert" not in html
    if tienda:
        assert f'value="{tienda}"' not in html
