"""Dark theme shared by the Streamlit page, Altair charts and Plotly charts."""

import altair as alt
import plotly.graph_objects as go
import plotly.io as pio

COLORS = {
    "bg": "#08090B",
    "surface": "#0F1013",
    "subtle": "#17181C",
    "border": "#1F2126",
    "grid": "#1A1C21",
    "text": "#ECEDEF",
    "muted": "#8A8F98",
    "faint": "#5C616B",
    "accent": "#3B82F6",
    "warm": "#F59E0B",
    "good": "#56D364",
    "bad": "#F47067",
}

# Sequential blue scale used for heatmaps, surfaces and color bars.
SCALE = [
    [0.0, "#0B1220"],
    [0.3, "#14305F"],
    [0.65, "#2563EB"],
    [0.85, "#60A5FA"],
    [1.0, "#DBEAFE"],
]

# Categorical colors for series (blue first, then warm, teal, violet).
SERIES = ["#3B82F6", "#F59E0B", "#14B8A6", "#A78BFA", "#F47067", "#8A8F98"]

FONT = "Inter, system-ui, -apple-system, Segoe UI, sans-serif"

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500&display=swap');
html, body, [class*="st-"], .stMarkdown, .stCaption {{
    font-family: {FONT};
    font-feature-settings: 'tnum' 1, 'cv11' 1;
}}
.block-container {{ padding-top: 2.2rem; max-width: 1360px; }}
h1, h2, h3 {{ letter-spacing: -0.02em; font-weight: 600 !important; }}
h1 {{ font-size: 1.6rem !important; }}
h2 {{ font-size: 1.15rem !important; }}
h3 {{ font-size: 1rem !important; }}
[data-testid="stMetric"] {{
    background: {COLORS["surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 10px;
    padding: 14px 16px;
}}
[data-testid="stMetricLabel"] p {{ color: {COLORS["muted"]}; font-size: 0.8rem; }}
[data-testid="stMetricValue"] {{ font-size: 1.6rem; font-weight: 600; letter-spacing: -0.02em; }}
[data-testid="stSidebar"] {{ border-right: 1px solid {COLORS["border"]}; }}
[data-testid="stExpander"] details {{ border-color: {COLORS["border"]}; border-radius: 10px; }}
code {{ font-family: 'JetBrains Mono', ui-monospace, monospace; }}
</style>
"""


def altair_theme() -> dict:
    axis = {
        "domainColor": COLORS["border"],
        "gridColor": COLORS["grid"],
        "tickColor": COLORS["border"],
        "labelColor": COLORS["muted"],
        "titleColor": COLORS["muted"],
        "labelFont": FONT,
        "titleFont": FONT,
        "titleFontWeight": 500,
    }
    return {
        "config": {
            "background": "transparent",
            "view": {"stroke": "transparent"},
            "font": FONT,
            "title": {
                "color": COLORS["text"],
                "font": FONT,
                "fontSize": 14,
                "fontWeight": 600,
                "anchor": "start",
                "offset": 12,
            },
            "axis": axis,
            "legend": {"labelColor": COLORS["muted"], "titleColor": COLORS["muted"]},
            "range": {"category": SERIES},
            "line": {"color": COLORS["accent"], "strokeWidth": 2},
            "bar": {"color": COLORS["accent"]},
            "point": {"color": COLORS["accent"]},
            "area": {"color": COLORS["accent"]},
        }
    }


def plotly_template() -> go.layout.Template:
    axis = {
        "gridcolor": COLORS["grid"],
        "zerolinecolor": COLORS["grid"],
        "linecolor": COLORS["border"],
        "tickfont": {"color": COLORS["muted"]},
    }
    return go.layout.Template(
        layout={
            "paper_bgcolor": "rgba(0,0,0,0)",
            "plot_bgcolor": "rgba(0,0,0,0)",
            "font": {"family": FONT, "size": 12, "color": COLORS["muted"]},
            "colorway": SERIES,
            "margin": {"l": 48, "r": 16, "t": 16, "b": 40},
            "hoverlabel": {
                "bgcolor": COLORS["surface"],
                "bordercolor": COLORS["border"],
                "font": {"family": FONT, "color": COLORS["text"], "size": 12},
            },
            "xaxis": axis,
            "yaxis": axis,
        }
    )


def register() -> None:
    """Make the dark theme the default for Altair and Plotly."""

    @alt.theme.register("pipeline_dark", enable=True)
    def _theme():
        return alt.theme.ThemeConfig(altair_theme())

    pio.templates["pipeline_dark"] = plotly_template()
    pio.templates.default = "pipeline_dark"
