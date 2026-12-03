"""Helpers de diseño Hallmark (tema Dose) para la interfaz Streamlit de MedicamentIA."""
from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

_STYLES_PATH = Path(__file__).with_name("styles.css")


def inject_hallmark_theme() -> None:
    """Inyecta la hoja de estilos Hallmark Dose una única vez por ejecución."""
    css = _STYLES_PATH.read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def render_app_header(title: str, subtitle: str) -> None:
    """Renderiza el encabezado principal del shell con tipografía Dose."""
    t = html.escape(title)
    s = html.escape(subtitle)
    st.markdown(
        f"""
        <header class="dose-header">
            <h1 class="dose-header__title">{t}</h1>
            <p class="dose-header__sub">{s}</p>
        </header>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_brand() -> None:
    """Renderiza el bloque de marca con emblema geométrico en el panel lateral."""
    st.markdown(
        """
        <div class="dose-brand">
            <div class="dose-brand__top">
                <span class="dose-brand__mark" aria-hidden="true">
                    <svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <rect x="1.5" y="1.5" width="25" height="25" rx="7" fill="var(--color-accent-soft)" stroke="var(--color-accent)" stroke-width="1.5"/>
                        <path d="M14 8V20M8 14H20" stroke="var(--color-accent-deep)" stroke-width="2.4" stroke-linecap="round"/>
                    </svg>
                </span>
                <span class="dose-brand__name">MedicamentIA</span>
            </div>
            <p class="dose-brand__desc">
                Seguimiento farmacológico médico-paciente sobre el vademécum argentino y grafo de interacciones.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_stats(stats: dict[str, int]) -> None:
    """Renderiza las métricas compactas del grafo en tipografía tabular."""
    items = [
        ("Medicamentos", stats.get("n_prod", 0)),
        ("Sustancias", stats.get("n_sust", 0)),
        ("Laboratorios", stats.get("n_lab", 0)),
        ("Interacciones", stats.get("n_inter", 0)),
    ]
    cards = "".join(
        f"""
        <div class="dose-stat">
            <div class="dose-stat__value">{int(val):,}</div>
            <div class="dose-stat__label">{html.escape(label)}</div>
        </div>
        """
        for label, val in items
    )
    st.markdown(
        f"""
        <p class="dose-sidebar-title">Métricas del grafo</p>
        <div class="dose-stat-grid">{cards}</div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_legend() -> None:
    """Renderiza la leyenda del grafo con formas y tokens armonizados."""
    entries = [
        ("dose-swatch--box", "Medicamento comercial"),
        ("dose-swatch--diamond", "Laboratorio fabricante"),
        ("dose-swatch--dot", "Principio activo / Sustancia"),
        ("dose-swatch--star", "Principio activo duplicado"),
        ("dose-swatch--ellipse", "Patología / Indicación"),
        ("dose-swatch--line", "Interacción fármaco-fármaco"),
    ]
    rows = "".join(
        f'<li class="dose-legend__item"><span class="dose-swatch {cls}" aria-hidden="true"></span><span>{html.escape(text)}</span></li>'
        for cls, text in entries
    )
    st.markdown(
        f"""
        <p class="dose-sidebar-title">Leyenda del grafo</p>
        <ul class="dose-legend">{rows}</ul>
        """,
        unsafe_allow_html=True,
    )


def render_section_header(title: str, subtitle: str | None = None) -> None:
    """Renderiza un encabezado de sección limpio en Schibsted Grotesk."""
    t = html.escape(title)
    sub_html = f'<p class="dose-section-head__sub">{html.escape(subtitle)}</p>' if subtitle else ""
    st.markdown(
        f"""
        <div class="dose-section-head">
            <h2 class="dose-section-head__title">{t}</h2>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def status_pill_html(label: str, variant: str = "neutral") -> str:
    """Devuelve un badge HTML semántico (ok | warn | danger | info | neutral)."""
    allowed = {"ok", "warn", "danger", "info", "neutral"}
    v = variant if variant in allowed else "neutral"
    return f'<span class="dose-pill dose-pill--{v}">{html.escape(label)}</span>'


def render_kv_list(items: dict[str, str | None]) -> None:
    """Renderiza una ficha técnica como lista de definición semántica `<dl>`."""
    rows = []
    for key, val in items.items():
        if not val:
            continue
        rows.append(
            f"""
            <div class="dose-dl__row">
                <dt class="dose-dl__dt">{html.escape(str(key))}</dt>
                <dd class="dose-dl__dd">{html.escape(str(val))}</dd>
            </div>
            """
        )
    if rows:
        st.markdown(f'<dl class="dose-dl">{"".join(rows)}</dl>', unsafe_allow_html=True)
