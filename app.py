#!/usr/bin/env python3
import streamlit as st

from src.ui.esquema_views import render_medico_view, render_paciente_view
from src.ui.theme import (
    inject_hallmark_theme,
    render_app_header,
    render_sidebar_brand,
    render_sidebar_legend,
    render_sidebar_stats,
)
from src.ui.views import (
    load_all_entities,
    render_combination_view,
    render_entity_explorer_view,
    render_interaction_map_view,
)

# Page configuration
st.set_page_config(
    page_title="MedicamentIA — Vademécum y seguimiento clínico",
    page_icon=":material/medication:",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_hallmark_theme()


def main():
    with st.sidebar:
        render_sidebar_brand()

        mode = st.radio(
            "Vista",
            options=[
                "Médico: esquema del paciente",
                "Paciente: mi tratamiento",
                "Evaluador de combinaciones",
                "Explorador de entidades",
                "Red global de interacciones",
            ],
            index=0,
        )

        st.markdown("---")

        try:
            _, _, _, stats = load_all_entities()
            render_sidebar_stats(stats)
        except Exception:
            st.caption("No se pudieron cargar las estadísticas del grafo.")

        st.markdown("---")
        render_sidebar_legend()

    render_app_header(
        "MedicamentIA",
        "Grafo farmacológico determinístico, seguimiento clínico y asistente verificado sobre el vademécum argentino.",
    )

    if mode == "Médico: esquema del paciente":
        render_medico_view()
    elif mode == "Paciente: mi tratamiento":
        render_paciente_view()
    elif mode == "Evaluador de combinaciones":
        render_combination_view()
    elif mode == "Explorador de entidades":
        render_entity_explorer_view()
    elif mode == "Red global de interacciones":
        render_interaction_map_view()


if __name__ == "__main__":
    main()
