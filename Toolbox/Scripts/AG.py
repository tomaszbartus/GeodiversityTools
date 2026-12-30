# coding=utf-8
"""
Toolbox: GeodiversityTools (for ArcGIS Pro)
Tool: AG (Artificial Grids)
Version: v.1.1.0
Short description: Creates a regular artificial analytical grid (SQUARE, BRICK, HEXAGON or TRIANGLE) with a specified cell area, grid origin mode and boundary mode.
Author: Tomasz Bartuś (bartus[at]agh.edu.pl)
2026-12-29
"""

import os
import re

import arcpy

import geodiversity_core as core
import grid_core


def _choice(value, allowed):
    """Normalize a coded value or label to one of the allowed tokens."""
    text = (value or "").strip()
    if not text:
        return ""
    upper = text.upper()
    if upper in allowed:
        return upper
    pattern = r"(?<![A-Z])(" + "|".join(re.escape(item) for item in allowed) + r")(?![A-Z])"
    match = re.search(pattern, upper)
    if match:
        return match.group(1)
    return upper


def _number(value, default, label):
    text = (value or "").strip()
    if not text:
        return default
    try:
        return float(text)
    except Exception:
        raise grid_core.GridError("%s must be a number." % label)


def _as_sr(value):
    if value is None or value == "":
        return None
    if hasattr(value, "exportToString") and hasattr(value, "type"):
        return value
    text = str(value).strip()
    if not text:
        return None
    match = re.match(r"^(?:EPSG:)?(\d+)$", text, re.IGNORECASE)
    if match:
        return arcpy.SpatialReference(int(match.group(1)))
    # ArcGIS Pro may pass WKT2 (PROJCRS[...]) for a GPCoordinateSystem
    # parameter, which arcpy.SpatialReference(text) does not accept directly.
    # First try loadFromString, then the regular constructor, then EPSG code.
    try:
        sr = arcpy.SpatialReference()
        sr.loadFromString(text)
        if getattr(sr, "name", None) or int(getattr(sr, "factoryCode", 0) or 0) > 0:
            return sr
    except Exception:
        pass
    try:
        return arcpy.SpatialReference(text)
    except Exception:
        match = re.search(r'ID\["EPSG"\s*,\s*"?(\d+)"?\s*\]', text)
        if match:
            return arcpy.SpatialReference(int(match.group(1)))
        raise grid_core.GridError("Cannot read the grid coordinate system.")


def _norm_path(path):
    try:
        return os.path.normcase(os.path.abspath(str(path))).rstrip("\\/")
    except Exception:
        return str(path).lower()


try:
    # ----------------------------------------------------------------------
    # INPUT PARAMETERS FROM TOOL
    # ----------------------------------------------------------------------
    in_extent_features = (arcpy.GetParameterAsText(0) or "").strip() or None
    extent_text = (arcpy.GetParameterAsText(1) or "").strip() or None
    grid_crs_text = (arcpy.GetParameterAsText(2) or "").strip() or None
    extent_buffer_text = (arcpy.GetParameterAsText(3) or "").strip()
    grid_shape_text = (arcpy.GetParameterAsText(4) or "").strip()
    field_area_text = (arcpy.GetParameterAsText(5) or "").strip()
    offset_x_text = (arcpy.GetParameterAsText(6) or "").strip()
    offset_y_text = (arcpy.GetParameterAsText(7) or "").strip()
    anchor_text = (arcpy.GetParameterAsText(8) or "").strip()
    boundary_text = (arcpy.GetParameterAsText(9) or "").strip()
    in_mask_features = (arcpy.GetParameterAsText(10) or "").strip() or None
    out_features = (arcpy.GetParameterAsText(11) or "").strip()

    grid_shape = _choice(grid_shape_text, grid_core.SHAPES)
    anchor_mode = _choice(anchor_text, grid_core.ANCHORS)
    boundary_mode = _choice(boundary_text, grid_core.BOUNDARY_MODES)

    extent_buffer_m = _number(extent_buffer_text, 0.0, "Extent buffer")
    offset_x_m = _number(offset_x_text, 0.0, "Offset X")
    offset_y_m = _number(offset_y_text, 0.0, "Offset Y")
    if not field_area_text:
        raise grid_core.GridError("Cell area (field_area_m2) was not specified.")
    try:
        field_area_m2 = float(field_area_text)
    except Exception:
        raise grid_core.GridError("Cell area (field_area_m2) must be a number.")

    # ----------------------------------------------------------------------
    # INPUT VALIDATION
    # ----------------------------------------------------------------------
    grid_sr = _as_sr(grid_crs_text)

    if in_extent_features:
        core.check_gdb_feature(in_extent_features)
    if in_mask_features:
        core.check_gdb_feature(in_mask_features)

    if not out_features:
        raise grid_core.GridError("Output feature class path was not specified.")
    out_features = core.resolve_output_geodatabase(
        out_features, in_extent_features or in_mask_features
    )
    core._validate_output_workspace(out_features)

    protected = set()
    for layer in (in_extent_features, in_mask_features):
        if layer:
            try:
                protected.add(_norm_path(core._catalog_path(layer)))
            except Exception:
                protected.add(_norm_path(layer))
    if _norm_path(out_features) in protected:
        raise grid_core.GridError(
            "Output feature class path points to an input layer. "
            "Choose a different output location."
        )

    # ----------------------------------------------------------------------
    # EXTENT AND WORKING AREA
    # ----------------------------------------------------------------------
    extent_t, sr, mpu = grid_core.resolve_extent(
        in_features=in_extent_features,
        manual_extent=extent_text,
        grid_crs=grid_sr,
        buffer_m=extent_buffer_m,
    )

    mask_geom = None
    if in_mask_features:
        mask_geom = grid_core.load_union_geometry(in_mask_features, sr)

    # ----------------------------------------------------------------------
    # GRID GENERATION
    # ----------------------------------------------------------------------
    report = grid_core.generate_grid(
        out_features=out_features,
        grid_shape=grid_shape,
        field_area_m2=field_area_m2,
        extent=extent_t,
        grid_sr=sr,
        anchor_mode=anchor_mode,
        offset_x_m=offset_x_m,
        offset_y_m=offset_y_m,
        boundary_mode=boundary_mode,
        mask_geometry=mask_geom,
        log=arcpy.AddMessage,
    )

    arcpy.AddMessage("Artificial grid created successfully.")

except grid_core.GridError as exc:
    arcpy.AddError(str(exc))

except arcpy.ExecuteError:
    arcpy.AddError("Geoprocessing error occurred:")
    arcpy.AddError(arcpy.GetMessages(2))

except Exception as exc:
    arcpy.AddError("Python error occurred:")
    arcpy.AddError(str(exc))

finally:
    try:
        arcpy.ClearWorkspaceCache_management()
    except Exception:
        pass
