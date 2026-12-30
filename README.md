# Geodiversity Tools for ArcGIS Pro

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25789734.svg)](https://doi.org/10.5281/zenodo.25789734)

**Author:** Tomasz Bartuś  
**Version:** 1.1.0  
**ArcGIS Pro:** 3.x

## Overview

This repository contains a set of geoprocessing tools designed to calculate partial criteria used in the assessment of landscape geodiversity.  
The tools are implemented as:

- a custom ArcGIS Pro Toolbox (`.atbx`)
- a collection of Python scripts (`.py`)
- documentation for installation and usage

The workflows support analyses such as:

- **Vector-based (A, L, P) landscape metrics:**
  - diversity of polygonal (A) features based on the number of elements (`A_Ne`) and number of categories (`A_Nc`)
  - diversity of polygonal (A) features based on Shannon-Weaver diversity index (`A_SHDI`)
  - diversity of linear (L) features based on the total length of features (`L_Tl`)
  - diversity of point (P) features based on the number of elements (`P_Ne`), number of categories (`P_Nc`), and unit entropy (`P_Hu`)
- **Raster-based (R) landscape metrics:**
  - diversity of continuous regionalized variables based on: standard deviation (`R_SD`), modified standard deviation (`R_SDm`), circular standard deviation (`R_SDc`), modified circular standard deviation (`R_SDcm`), and Steinhaus vertical relief index (`R_M`)
- **Grid generation tool:**
  - artificial analytical grid generator (`AG`) producing regular grids of squares, brick-pattern squares, regular hexagons or equilateral triangles with a defined cell area, origin and boundary mode
- **Aggregation tool:**
  - partial criteria aggregation tool (`AR`) supporting custom weighting of partial assessments

These tools are intended for landscape analysis, geodiversity assessment, environmental planning, and scientific research.

---

## Repository Structure

```text
GeodiversityTools/
│
├── Docs/
│   ├── GeodiversityTools.pdf
│   ├── installation.md
│   ├── license.md
│   └── ...
│
├── Symbology/
│   ├── Colors.md
│   └── GeodiversityTools.stylex
│
├── TestData/
│   ├── TestData.md
│   └── TestData.ppkx
│
├── Toolbox/
│   ├── Images/
│   │   ├── A_Nc.png
│   │   ├── A_Ne.png
│   │   ├── A_SHDI.png
│   │   └── ...
│   │
│   ├── Scripts/
│   │   ├── AG.py
│   │   ├── AR.py
│   │   ├── A_Nc.py
│   │   ├── A_Ne.py
│   │   ├── A_SHDI.py
│   │   ├── ...
│   │   ├── geodiversity_core.py
│   │   └── grid_core.py
│   └── GeodiversityTools.atbx
│
├── CHANGELOG.md
└── README.md

```

## Features

- Easy-to-use ArcGIS Pro interface (GUI)
- Script tools fully compatible with ModelBuilder
- Clean Python implementation using `arcpy` and Spatial Analyst
- Support for analyses of regionalized discrete and continuous variables
- Support for grid-based analysis and raster–polygon overlays
- Support for generating artificial analytical grids (`AG`) with regular cells: squares, brick-pattern squares, regular hexagons or equilateral triangles
- Support for assessments aggregation
- Support for file geodatabase (`.gdb`) feature classes; shapefiles (`.shp`) are not supported.
- Integrated output standardization of geodiversity metrics, ensuring their comparability for cross-grid and cross-region analyses
- Designed for reproducible scientific workflows

---

## Requirements

- **ArcGIS Pro 3.x**
- **Python 3.x (ArcGIS Pro environment)**

---

## Installation

👉 See **[Docs/installation.md](Docs/installation.md)** for full installation instructions.

---

## Manual

👉 See **[Docs/GeodiversityTools.pdf](Docs/GeodiversityTools.pdf)** for method and indexes documentation.

---

## Naming convention

Tool identifiers follow `<Geometry>_<Metric>` (e.g., `P_Ne`, `A_Nc`, `L_Tl`, `R_SD`, `R_SDc`, `R_SDm`, `R_SDcm`, `R_M`).

Partial criteria use a diversity-domain prefix: `D` (generic diversity), `GEO` (geological diversity), `MOR` (morphological diversity), `PED` (pedological diversity), `HYD` (hydrological diversity), `TOP` (topoclimatic diversity). `GD` denotes geodiversity as a whole (the aggregated model).

Default output names are generated from the selected domain, the input feature layer name, and the tool ID:

- output feature class: `<Domain>_<Feature>_<ToolID>` (e.g., `GEO_Lito_A_SHDI`),
- raw criterion field: `<Feature>_<ToolID>` (e.g., `Lito_A_SHDI`),
- standardized criterion field: `STD_<Feature>_<ToolID>` (e.g., `STD_Lito_A_SHDI`).

The `diversity_domain` parameter is used for naming only and does not affect calculations. The default value is `D`.

The analytical grid generator is identified as `AG` (Artificial Grids). Its default output name is `<Feature>_AG` derived from the extent source or mask layer name (e.g., `Lito_AG`), or `AG_Grid` when no source layer is specified. The `GRID_ID` field of the generated grid can be used as `grid_id_field` in the partial-criterion and aggregation tools.

---

## Test Data

Test data have been prepared for testing diversity indices. For more information, see:

👉 **[TestData/TestData.md](TestData/TestData.md)**

---

## Citation

If you use these tools in research, please cite:

**All versions (concept DOI, always resolves to the latest release):**

Bartuś, T. (2026). Geodiversity Tools for ArcGIS Pro [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25789734

**Specific version:** use the version DOI from the table below, for example for v1.0.0:

Bartuś, T. (2026). Geodiversity Tools for ArcGIS Pro (v1.0.0) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25789797

### Version DOIs

| Version | Zenodo DOI |
|---|---|
| v0.1.0 | [10.5281/zenodo.25789735](https://doi.org/10.5281/zenodo.25789735) |
| v0.2.0 | [10.5281/zenodo.25789770](https://doi.org/10.5281/zenodo.25789770) |
| v1.0.0 | [10.5281/zenodo.25789797](https://doi.org/10.5281/zenodo.25789797) |

---

## Bibliography

The following bibliographic items describe the scientific foundations of geodiversity assessment and apply the indicators discussed:

- Bartuś, T., 2020. Struktura i różnorodność abiotycznych komponentów krajobrazu w ocenie i delimitacji obszarów chronionych na przykładzie rejonu Ojcowskiego Parku Narodowego i jego otoczenia. Wydawnictwa AGH. Kraków, 398pp. https://open.icm.edu.pl/bitstreams/0207012c-2c1f-410b-aa9f-b75bde9eaade/download
- Bartuś, T., & Mastej, W. (2023). Morphodiversity as a Tool in Geoconservation: A Case Study in a Mountain Area (Pieniny Mts, Poland). Sustainability, 15(14), 11357. https://doi.org/10.3390/SU151411357
- Mastej, W., & Bartuś, T. (2024). Supervised classification of morphodiversity using artificial neural networks on the example of the Pieniny Mts (Poland). CATENA, 242, 108086. https://doi.org/10.1016/j.catena.2024.108086
- Bartuś, T., & Mastej, W. (2025). HOW to use continuous variables in geodiversity assessments – RASTER Continuous Morphodiversity Model. Environmental Modelling and Software, 193, 106597. https://doi.org/10.1016/j.envsoft.2025.106597.
- Bartuś, T. (2026). Development and optimization of a morphodiversity model for mountainous areas using supervised classification and artificial neural networks. Scientific Reports 16, 6009. https://doi.org/10.1038/s41598-026-36326-3

---

## License

This project is distributed under the MIT License.  
See **[Docs/licence.md](Docs/licence.md)** for details.

---

## Contact

For questions or collaboration, please contact:

**Tomasz Bartuś**  
bartus[at]agh.edu.pl
