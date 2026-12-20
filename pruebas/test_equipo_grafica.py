"""La portada comunica la oferta principal sin distraer con la gráfica de mercado."""

from __future__ import annotations

from escaner_agentico import mercado
from pruebas.test_web import buzon, cliente  # noqa: F401


def test_modelo_de_mercado_sigue_teniendo_fecha_actualizable(monkeypatch):
    from datetime import date

    assert mercado.anio_actual() == date.today().year
    for otro in (2025, 2027, 2030):
        monkeypatch.setattr(mercado, "date", type("Fecha", (), {"today": staticmethod(lambda o=otro: date(o, 12, 18))}))
        assert mercado.anio_actual() == otro


def test_landing_no_muestra_la_grafica_ni_estadisticas_de_mercado(cliente):
    html = cliente.get("/").get_data(as_text=True)
    assert 'id="importa"' not in html
    assert 'class="imp-tabla"' not in html
    assert "Lo que fue Google hace 20 años" not in html
    assert "Compras en línea en México que podrían pasar por un agente de IA" not in html
    assert "Aicien Scanner" in html and "Aicien Audit" in html and "Aicien Connect" in html


def test_llms_txt_no_compite_con_la_propuesta_con_cifras_de_mercado(cliente):
    texto = cliente.get("/llms.txt").get_data(as_text=True)
    assert "AI Commerce Enablement" in texto
    assert "Aicien Scanner" in texto and "Aicien Audit" in texto and "Aicien Connect" in texto
    assert "mil millones" not in texto
    assert "Compras en línea en México que podrían pasar por un agente de IA" not in texto
