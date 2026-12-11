# Fonts shipped with ANVAYA

All fonts are served from this folder (Streamlit static serving), so the app
needs no internet connection to display text correctly. Each file is a subset
(Bengali or Latin) in WOFF2 format, taken unchanged from the Fontsource
packages on npm.

| Family | Use | Files | Copyright |
| --- | --- | --- | --- |
| Tiro Bangla | Bengali headings and brand | tiro-bangla-bengali-400, tiro-bangla-latin-400 | The Indigo Project Authors (Tiro Typeworks) |
| Noto Serif Bengali | Bengali reading text | noto-serif-bengali-bengali-400, -600 | The Noto Project Authors |
| Source Serif 4 | English headings | source-serif-4-latin-400, -600 | Adobe |
| Inter | Interface | inter-latin-400, -500, -600 | The Inter Project Authors |
| IBM Plex Mono | Identifiers, code | ibm-plex-mono-latin-400 | IBM Corp. |

| ANVAYA Chart | Text in chart, map and network images (PNG/JPEG) | anvaya-chart-400.ttf, anvaya-chart-600.ttf | Merged from Inter (Latin) and Noto Serif Bengali (Bengali) |

All are licensed under the SIL Open Font License 1.1 (OFL.txt). The interface
fonts are not modified. ANVAYA Chart is a merge of two of them into one file per
weight, because the image renderer uses one font per run of text; it is renamed
as the licence requires, keeps the same licence, and is rebuilt with
`python tools/make_chart_font.py`.
