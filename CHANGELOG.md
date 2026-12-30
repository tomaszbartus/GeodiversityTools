# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),  
and this project adheres to [Semantic Versioning](https://semver.org/).

---

## [Unreleased]
- **Support for natural analytical grids and automatic area normalization:** The current version of Geodiversity Tools is designed for artificial regular grids (e.g., square or hexagonal). This choice ensures comparability of indicators within units of constant area, allowing direct standardization of results without additional area weights. However, when natural grids are used (e.g., catchments, physical-geographical units), indicator values require prior normalization (division by the area of the unit) before Min–Max standardization. In the current toolbox architecture this process is left to the user; future versions will include a native option to define the grid type (natural vs. artificial) and an automatic normalization procedure to minimize the risk of interpretation errors.
- **Point-based grid output (centroids):** Add an option to output a regular point grid (centroids) instead of the polygon analytical grid, to enable interpolation of geodiversity as a continuous variable.
- **Optimal basic field size tool (Eiden et al., 2000):** Develop a tool to help calculate the optimal basic field size. The output could be a table with calculated indicators: minimum, maximum and mean number of categories in a basic field, skewness and kurtosis (Eiden, Kayadjanian & Vidalm Claude, 2000, *From land cover to landscape diversity in the European Union*).
- Planned new metrics and diversity indices
- Further improvements to vector and raster processing workflows
- Updates to documentation and user guides
- Align `P_Nc` with custom grid identifiers (currently `NEAR_FID` is mapped directly to `StatZoneID`, which assumes `OBJECTID` as the grid key)

---

## [1.1.0] - 2026-12-29
### Added
- **Artificial Grids tool (`AG`):** Added Artificial Grids (AG) in the new Grid Tools toolset. The tool generates regular artificial analytical grids with cells in the shape of squares (`SQUARE`), brick-pattern squares (`BRICK`), regular hexagons (`HEXAGON`) or equilateral triangles (`TRIANGLE`). The grid is defined in a projected coordinate system by cell area (`field_area_m2`), grid origin mode (`EXTENT` or `CRS`) and offsets (`offset_x`, `offset_y`). The working area is determined from an extent and an optional polygon mask, and the boundary mode (`CONTAINED` by default, `CLIP`, `FULL`, `CENTROID`) controls which cells are written. The output polygon feature class contains `GRID_ID`, `ROW_I`, `COL_I`, `TRI_DIR`, `AREA_M2` and `FULL_AREA`; a control report (pitch/remainder ratios, full cells and fragments, area share) is written to the geoprocessing messages. `GRID_ID` can be used as `grid_id_field` in the partial-criterion tools.

---

## [1.0.0] - 2026-12-12
### Added
- **New Raster Metrics (`R_SDm`, `R_SDcm`):** Introduced Modified Standard Deviation (`R_SDm`) and Modified Circular Standard Deviation (`R_SDcm`) for continuous and circular raster features. Both incorporate user-defined slope-based filtering (`slope <= threshold`) to eliminate high-variability artifacts in flat topography (e.g., aspect noise on flat terrain).
- **Aggregation Tool (`AR`):** Added Aggregating Ratings (AR) for combining standardized partial criteria with optional weights and Min–Max standardization. Criteria must be full copies of the same analytical grid; the first criterion is the spatial template, and the output inherits its geometry and `OBJECTID`. The output keeps the inherited `OBJECTID` and the `R_AR` and `SR_AR` fields; criterion-specific attributes are removed. The tool validates coordinate system, extent, feature count, `OBJECTID` set and geometry, and prevents the output path from overwriting a criterion.
- **Core Architecture Module (`geodiversity_core`):** Implemented a centralized core module standardizing input validations, environment settings (`memory\` workspace enforcement, Z/M flag disabling), lock removal, and robust error handling.
- **Auxiliary Outputs for `R_M`:** Added optional export of analytical profile lines (`RM_Lines`; global lines with a `Direction` attribute, one per unique centroid row/column) and extreme/border points (`RM_Points`; `Direction`, `Z` and `StatZoneID` attributes) to the target Geodatabase for advanced verification and scientific visualization. Controlled by `generate_profile_lines` and `generate_extreme_points` (default off); the index calculation is unchanged.
- **Diversity-domain naming (`diversity_domain`):** Added a D/GEO/MOR/PED/HYD/TOP selector to all partial-criterion tools (AR excluded) and unified default output names: `<Domain>_<Feature>_<ToolID>` for output feature classes and `<Feature>_<ToolID>` / `STD_<Feature>_<ToolID>` for fields. Names are derived from the input feature layer name and the selected domain; the domain is naming-only and does not affect calculations.

### Changed
- **Architectural Shift (Non-Destructive Processing):** Re-engineered the output workflow. Instead of modifying attributes directly within the input analytical grid, every tool now generates a dedicated, standalone polygon feature class containing both raw and globally Min-Max standardized criteria fields.
- **In-Memory Optimization:** Standardized intermediate geoprocessing steps to execute entirely within the fast `memory\` workspace, significantly reducing disk I/O overhead and improving execution speed.
- **Standardized Parameter Schema:** Unified all raster and vector tools to follow a consistent parameter schema (inputs, optional diversity domain, operational thresholds, paths, and dynamic field naming).

### Fixed
- **Topographic Noise:** Resolved false high-diversity values caused by unstable topographic derivatives (such as aspect or curvature) on flat landforms.
- **Workspace Concurrency & Locks:** Improved automatic lock releasing and temporary dataset cleanup (`arcpy.management.RemoveLocks`, `arcpy.ClearWorkspaceCache_management`), preventing schema locks during batch processing.

---

## [0.2.0] - 2026-02-02
### Added
- New Index: Introduced the Steinhaus Vertical Relief Index (`R_M`) for measuring landform energy and vertical diversity using a scale-independent, additive approach based on Steinhaus (1947).
- Spatial Overlap Validation: Added a pre-processing check to ensure that the landscape feature layer and the analytical grid have a common spatial extent.
- Data Format Enforcement: Added a restriction to prevent the use of shapefiles, ensuring all operations are performed within Geodatabases (`.gdb`) for data integrity.

### Fixed
- Coordinate System Inheritance: Prevented the automatic inheritance of Z- and M-coordinates in output feature classes, resolving potential geometry compatibility issues.
- Field Name Conflicts: Fixed an issue where the tool would fail if output fields already existed in the attribute table.
- Resource Cleanup: Improved the "intermediate data" removal process to ensure memory is cleared even if the script execution is interrupted.

### Changed
- Performance Overhaul: Re-engineered core logic using In-Memory Dictionary Mapping. Processing time for large datasets (~4,300 zones) was reduced from 40 minutes to under 60 seconds.
- Dynamic Attribute Naming: Improved the prefix generation logic for partial criteria attributes, making them more intuitive and based on source vector layer names.
- Enhanced Spatial Logic: Refined the assignment of extreme points to grid cells using optimized spatial join and axial validation.

---

## [0.1.0] - 2026-01-07
### Added
- Initial official release of Geodiversity Tools
- Tools for polygon, line, point, and raster diversity metrics
- **Included tools:**
  - **Vector:**
    - **polygon:**  
      - `A_Ne` – landscape element diversity (Ne metric)  
      - `A_Nc` – landscape element richness (Nc metric)  
      - `A_SHDI` – Shannon–Weaver diversity index  
    - **line:**  
      - `L_Tl` – line-based diversity / linear feature metrics  
    - **point:**  
      - `P_Ne` – point-based Ne metric  
      - `P_Nc` – point-based Nc metric  
      - `P_Hu` – point-based Shannon entropy metric  
  - **Raster:**  
    - `R_SD` – standard deviation of raster attribute  
    - `R_SDc` – circular standard deviation of raster attribute
- Documentation updated:
  - Installation instructions (including correct folder location outside ArcGIS Pro projects)
  - Input data requirements (`.gdb` recommended, `.shp` not fully supported)
  - Usage examples
- Sample test data (TestData.ppkx and TestData.md)
- Symbology files for five-class bonitation of statistical zones

### Fixed
- Folder naming issue: tools now work properly only if `GeodiversityTools/` folder name is preserved
- Handling of `.shp` vs `.gdb` input datasets clarified
- Script paths configuration documented
- Minor bug fixes in Python scripts for ArcGIS Pro 3.x compatibility

### Changed
- Python scripts adapted to avoid errors with temporary fields and workspace locks
- Documentation now highlights recommended installation outside project directories

---

## [0.0.1] - 2025-12-20
### Added
- Prototype scripts for polygon diversity metrics
- Test data and sample ArcGIS Pro project
- Initial documentation draft