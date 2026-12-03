from pyvis.network import Network

# Node Styling Colors & Palettes (Hallmark Dose — light warm paper)
COLOR_PRODUCT = "#C8E8D8"      # Soft pharmacy mint (dark label inside box)
COLOR_LAB = "#2D6A8E"          # Slate-teal diamond
COLOR_SUSTANCIA = "#147A58"    # Pharmacy green dot
COLOR_DUPLICATE = "#B93829"    # Deep crimson star (danger)
COLOR_PATOLOGIA = "#E2D9F3"    # Soft lavender ellipse (dark label inside)
COLOR_BACKGROUND = "#FCFBF7"   # Warm white paper surface
COLOR_TEXT = "#172621"         # Green-black ink

# Edge Styling
COLOR_EDGE_CONTAINS = "#8FA096"
COLOR_EDGE_MANUFACTURED = "#2D6A8E"
COLOR_EDGE_INDICATED = "#7B61B8"
COLOR_EDGE_INTERACTION = "#C47A18"  # Warm amber warning
COLOR_EDGE_DANGER = "#B93829"


def create_base_network(height="650px", width="100%"):
    net = Network(height=height, width=width, bgcolor=COLOR_BACKGROUND, font_color=COLOR_TEXT, directed=True)
    net.set_options("""
    {
      "nodes": {
        "font": {
          "size": 14,
          "face": "Instrument Sans, ui-sans-serif, sans-serif",
          "color": "#172621"
        },
        "borderWidth": 1.5,
        "shadow": {
          "enabled": true,
          "color": "rgba(23, 38, 33, 0.12)",
          "size": 8,
          "x": 2,
          "y": 3
        }
      },
      "edges": {
        "color": {
          "inherit": false
        },
        "smooth": {
          "type": "continuous",
          "roundness": 0.3
        },
        "arrows": {
          "to": {
            "enabled": true,
            "scaleFactor": 0.7
          }
        },
        "font": {
          "size": 11,
          "face": "Instrument Sans, ui-sans-serif, sans-serif",
          "color": "#43564E",
          "strokeWidth": 3,
          "strokeColor": "#FCFBF7"
        }
      },
      "physics": {
        "forceAtlas2Based": {
          "gravitationalConstant": -60,
          "centralGravity": 0.01,
          "springLength": 110,
          "springConstant": 0.08,
          "damping": 0.85
        },
        "solver": "forceAtlas2Based",
        "stabilization": {
          "iterations": 150
        }
      },
      "interaction": {
        "hover": true,
        "navigationButtons": true,
        "zoomView": true,
        "multiselect": true
      }
    }
    """)
    return net


def generate_network_html(net):
    html = net.generate_html()
    custom_style = """
    <style>
      body {
        margin: 0;
        padding: 0;
        background-color: #FCFBF7;
        font-family: "Instrument Sans", ui-sans-serif, sans-serif;
        color: #172621;
        overflow: hidden;
      }
      #mynetwork {
        background-color: #FCFBF7;
        border: 1px solid #CFD9CE;
        border-radius: 14px;
        box-shadow: 0 1px 2px rgba(23, 38, 33, 0.06), 0 18px 36px -22px rgba(20, 122, 88, 0.22);
      }
      div.vis-tooltip {
        background-color: #FCFBF7 !important;
        color: #172621 !important;
        border: 1px solid #CFD9CE !important;
        border-radius: 10px !important;
        padding: 10px 14px !important;
        font-family: "Instrument Sans", ui-sans-serif, sans-serif !important;
        font-size: 13px !important;
        line-height: 1.45 !important;
        max-width: 320px !important;
        box-shadow: 0 8px 24px -8px rgba(23, 38, 33, 0.18) !important;
      }
    </style>
    """
    return html.replace("</head>", f"{custom_style}</head>")
