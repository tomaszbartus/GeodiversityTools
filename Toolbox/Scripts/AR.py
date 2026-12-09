# coding=utf-8
"""
Toolbox: GeodiversityTools (for ArcGIS Pro)
Tool: AR (Aggregating Ratings)
Version: v.1.0.0
Short description: Aggregates multiple standardized partial criteria feature classes that are full copies of the same analytical grid. The first criterion is used as the spatial template; OBJECTID is the join key.
Author: Tomasz Bartuś (bartus[at]agh.edu.pl)
2026-12-09

Parameter order (v1.0.0):
  0 criteria_table      (layer, field, weight)
  1 diversity_domain   (D / GEO / MOR / PED / HYD / TOP; naming only)
  2 output_fc_path      (output feature class)
  3 output_sum_field    (default AR for D; <Domain>_AR otherwise)
  4 output_std_field    (default STD_AR for D; <Domain>_STD_AR otherwise)

The grid and its identification field are intentionally not parameters:
all criteria must be full copies of the same analytical grid, so their
geometry and OBJECTID already define the output frame.
"""

import arcpy
import csv
import hashlib
import io
import os
import re

import geodiversity_core as core

arcpy.env.overwriteOutput = True
arcpy.env.outputZFlag = "Disabled"
arcpy.env.outputMFlag = "Disabled"

DEFAULT_DOMAIN = "D"
DOMAIN_CODES = ("D", "GEO", "MOR", "PED", "HYD", "TOP")
NUMERIC_FIELD_TYPES = ("Double", "Single", "Integer", "SmallInteger", "BigInteger")
RESERVED_FIELD_NAMES = {
    "objectid", "oid", "fid", "shape", "shape_length", "shape_area",
    "shape_leng", "shape_len",
}


# ----------------------------------------------------------------------
# small validation helpers
# ----------------------------------------------------------------------
def _fail(message):
    arcpy.AddError(message)
    raise arcpy.ExecuteError


def _normalize_domain(raw):
    text = (raw or "").strip().upper()
    if not text:
        return DEFAULT_DOMAIN
    if text in DOMAIN_CODES:
        return text
    match = re.search(r"\(\s*(D|GEO|MOR|PED|HYD|TOP)\s*\)", text)
    if match:
        return match.group(1)
    arcpy.AddWarning(
        f"Diversity domain '{raw}' is not recognized; using '{DEFAULT_DOMAIN}'."
    )
    return DEFAULT_DOMAIN


def _default_field_names(domain):
    if domain == DEFAULT_DOMAIN:
        return "AR", "STD_AR"
    return f"{domain}_AR", f"{domain}_STD_AR"


def _catalog_path(dataset):
    try:
        return arcpy.Describe(dataset).catalogPath
    except Exception:
        return dataset


def _norm_path(path):
    return os.path.normcase(os.path.abspath(path)).rstrip("\\/")


def _same_spatial_reference(a, b):
    if a is None or b is None:
        return a is b
    if a.factoryCode and b.factoryCode:
        return a.factoryCode == b.factoryCode
    return a.exportToString().strip().lower() == b.exportToString().strip().lower()


def _extent_close(a, b):
    if a is None or b is None:
        return False
    width = max(abs(a.XMax - a.XMin), abs(b.XMax - b.XMin), 1.0)
    height = max(abs(a.YMax - a.YMin), abs(b.YMax - b.YMin), 1.0)
    tolerance = 1e-6 * max(width, height)
    return all(
        abs(getattr(a, key) - getattr(b, key)) <= tolerance
        for key in ("XMin", "YMin", "XMax", "YMax")
    )


def _validate_output_workspace(output_fc_path):
    if not output_fc_path or not output_fc_path.strip():
        _fail("Error: Output feature class path is empty.")
    if output_fc_path.lower().endswith(".shp"):
        _fail(
            f"Error: Output '{output_fc_path}' is a shapefile. "
            f"Geodiversity Tools require GDB feature classes."
        )
    workspace = os.path.dirname(output_fc_path)
    if workspace and not arcpy.Exists(workspace):
        _fail(f"Error: Output workspace '{workspace}' does not exist.")
    if workspace:
        desc = arcpy.Describe(workspace)
        if getattr(desc, "workspaceType", None) == "FileSystem":
            _fail(
                f"Error: Output workspace '{workspace}' is a folder, not a "
                f"geodatabase. Choose a feature class inside a geodatabase."
            )


def _validate_field_name(name, role, other_name):
    if not name or not name.strip():
        _fail(f"Error: {role} name is empty.")
    name = name.strip()
    if len(name) > 64:
        _fail(f"Error: {role} name '{name}' is longer than 64 characters.")
    if not name[0].isalpha() or not all(ch.isalnum() or ch in "_ " for ch in name):
        _fail(
            f"Error: {role} name '{name}' is not a valid geodatabase field "
            f"name. Use letters, digits, underscores and spaces, starting "
            f"with a letter."
        )
    if other_name and name.lower() == other_name.strip().lower():
        _fail(
            f"Error: {role} name '{name}' is the same as the other output "
            f"field name. Choose two different names."
        )
    if name.lower() in RESERVED_FIELD_NAMES:
        _fail(
            f"Error: {role} name '{name}' is a system field name. "
            f"Choose another name."
        )
    return name


def _check_polygon_layer(layer, role):
    core.check_gdb_feature(layer)
    core.check_2d(layer, role)
    desc = arcpy.Describe(layer)
    if desc.shapeType != "Polygon":
        _fail(
            f"Error: {role} '{desc.name}' has geometry type "
            f"'{desc.shapeType}'. AR requires polygon feature classes."
        )
    return desc


def _geometry_hash(wkb):
    if wkb is None:
        return None
    return hashlib.sha1(bytes(wkb)).hexdigest()


# ----------------------------------------------------------------------
# criteria table parsing
# ----------------------------------------------------------------------
def _criterion_text(value):
    if value is None:
        return ""
    for attr in ("catalogPath", "name"):
        try:
            text = getattr(value, attr, None)
            if isinstance(text, str) and text:
                return text
        except Exception:
            pass
    return str(value)


def _criterion_weight(value):
    if value is None or str(value).strip() == "":
        return 1.0
    text = str(value).strip().replace(",", ".")
    try:
        return float(text)
    except ValueError:
        arcpy.AddWarning(
            f"Invalid criterion weight '{value}'; using 1.0 instead."
        )
        return 1.0


def _parse_criteria_table(raw):
    rows = []
    if not raw:
        return rows

    def parse_text_row(row_text):
        if not row_text:
            return None
        text = str(row_text).strip()
        if not text:
            return None
        try:
            parts = next(csv.reader(
                io.StringIO(text), delimiter=" ", quotechar="'",
                skipinitialspace=True
            ))
        except Exception:
            parts = text.split()
        parts = [part.strip() for part in parts]
        if len(parts) < 2:
            return None
        layer_path = parts[0].strip("'\"")
        field_name = parts[1].strip("'\"")
        weight = _criterion_weight(parts[2] if len(parts) >= 3 else None)
        if layer_path and field_name:
            return layer_path, field_name, weight
        return None

    # ArcGIS returns a ValueTable object for a GPValueTable parameter.
    if hasattr(raw, "rowCount") and hasattr(raw, "getRow"):
        try:
            for index in range(int(raw.rowCount)):
                row = parse_text_row(raw.getRow(index))
                if row:
                    rows.append(row)
            return rows
        except Exception:
            pass

    if isinstance(raw, (list, tuple)):
        for row in raw:
            if isinstance(row, (list, tuple)):
                values = list(row)
                if len(values) < 2:
                    continue
                layer_path = _criterion_text(values[0]).strip().strip("'\"")
                field_name = _criterion_text(values[1]).strip().strip("'\"")
                weight = _criterion_weight(values[2] if len(values) >= 3 else None)
                if layer_path and field_name:
                    rows.append((layer_path, field_name, weight))
            else:
                parsed = parse_text_row(row)
                if parsed:
                    rows.append(parsed)
        return rows

    for row_str in str(raw).split(";"):
        parsed = parse_text_row(row_str)
        if parsed:
            rows.append(parsed)
    return rows

# ----------------------------------------------------------------------
# template and criterion validation
# ----------------------------------------------------------------------
def _read_template(layer):
    desc = _check_polygon_layer(layer, "Template criterion")
    count = int(arcpy.management.GetCount(layer)[0])
    if count == 0:
        _fail(f"Error: Template criterion '{desc.name}' has no features.")

    oids = set()
    hashes = {}
    with arcpy.da.SearchCursor(layer, ["OID@", "SHAPE@WKB"]) as cursor:
        for oid, wkb in cursor:
            if oid is None:
                _fail(f"Error: Template criterion '{desc.name}' contains a NULL OBJECTID.")
            if oid in oids:
                _fail(f"Error: Template criterion '{desc.name}' contains duplicate OBJECTID {oid}.")
            geometry_hash = _geometry_hash(wkb)
            if geometry_hash is None:
                _fail(f"Error: Template criterion '{desc.name}' contains empty geometry at OBJECTID {oid}.")
            oids.add(oid)
            hashes[oid] = geometry_hash

    if len(oids) != count:
        _fail(
            f"Error: Template criterion '{desc.name}' returned {len(oids)} "
            f"OBJECTIDs but GetCount reports {count}."
        )
    return {
        "layer": layer,
        "desc": desc,
        "count": count,
        "oids": oids,
        "hashes": hashes,
    }


def _read_criterion(layer, field_value, template):
    desc = _check_polygon_layer(layer, "Criterion")
    name = desc.name

    if not _same_spatial_reference(desc.spatialReference, template["desc"].spatialReference):
        _fail(
            f"Error: Criterion '{name}' has a different coordinate system "
            f"than the template criterion '{template['desc'].name}'. "
            f"All criteria must be copies of the same analytical grid."
        )
    if not _extent_close(desc.extent, template["desc"].extent):
        _fail(
            f"Error: Criterion '{name}' has a different extent than the "
            f"template criterion '{template['desc'].name}'. All criteria "
            f"must be copies of the same analytical grid."
        )

    count = int(arcpy.management.GetCount(layer)[0])
    if count != template["count"]:
        _fail(
            f"Error: Criterion '{name}' has {count} features, but the "
            f"template criterion has {template['count']}. All criteria must "
            f"be full copies of the same analytical grid."
        )

    field_name = core.resolve_field_name(
        layer, field_value, f"Criterion value field ({name})"
    )
    field_obj = next(
        (f for f in arcpy.ListFields(layer) if f.name.lower() == field_name.lower()),
        None,
    )
    if field_obj is None:
        _fail(f"Error: Field '{field_name}' was not found in criterion '{name}'.")
    if field_obj.type not in NUMERIC_FIELD_TYPES:
        _fail(
            f"Error: Criterion field '{field_name}' in '{name}' has type "
            f"'{field_obj.type}'. AR requires a numeric field."
        )

    values = {}
    seen = set()
    with arcpy.da.SearchCursor(layer, ["OID@", field_name, "SHAPE@WKB"]) as cursor:
        for oid, value, wkb in cursor:
            if oid is None:
                _fail(f"Error: Criterion '{name}' contains a NULL OBJECTID.")
            if oid in seen:
                _fail(f"Error: Criterion '{name}' contains duplicate OBJECTID {oid}.")
            if oid not in template["oids"]:
                _fail(
                    f"Error: Criterion '{name}' contains OBJECTID {oid}, which "
                    f"is absent from the template criterion. All criteria must "
                    f"be copies of the same analytical grid."
                )
            geometry_hash = _geometry_hash(wkb)
            if geometry_hash is None:
                _fail(f"Error: Criterion '{name}' has empty geometry at OBJECTID {oid}.")
            if geometry_hash != template["hashes"][oid]:
                _fail(
                    f"Error: Criterion '{name}' has geometry that differs from "
                    f"the template criterion at OBJECTID {oid}. All criteria "
                    f"must be copies of the same analytical grid."
                )
            seen.add(oid)
            values[oid] = float(value) if value is not None else 0.0

    missing = template["oids"] - seen
    if missing:
        preview = ", ".join(str(v) for v in sorted(missing)[:5])
        suffix = "..." if len(missing) > 5 else ""
        _fail(
            f"Error: Criterion '{name}' is missing {len(missing)} OBJECTID(s) "
            f"present in the template criterion: {preview}{suffix}. All "
            f"criteria must be full copies of the same analytical grid."
        )
    return values


# ----------------------------------------------------------------------
# output creation and writing
# ----------------------------------------------------------------------
def _create_output(template, output_fc_path, output_sum_field, output_std_field):
    if arcpy.Exists(output_fc_path):
        arcpy.management.Delete(output_fc_path)

    arcpy.management.CopyFeatures(template["layer"], output_fc_path)
    if not arcpy.Exists(output_fc_path):
        _fail(f"Error: Output '{output_fc_path}' was not created.")

    output_oids = set()
    with arcpy.da.SearchCursor(output_fc_path, ["OID@"]) as cursor:
        for (oid,) in cursor:
            output_oids.add(oid)
    if output_oids != template["oids"]:
        arcpy.management.Delete(output_fc_path)
        _fail(
            "Error: OBJECTIDs in the output feature class do not match the "
            "template criterion. The output was removed. Rebuild the criteria "
            "from the same analytical grid and try again."
        )

    # Remove all criterion attributes; keep only geometry and system fields.
    fields_to_delete = []
    for field in arcpy.ListFields(output_fc_path):
        if field.type in ("OID", "Geometry"):
            continue
        if field.name.lower() in ("shape_length", "shape_area"):
            continue
        fields_to_delete.append(field.name)
    if fields_to_delete:
        arcpy.management.DeleteField(output_fc_path, fields_to_delete)

    arcpy.management.AddField(
        output_fc_path, output_sum_field, "DOUBLE", field_alias=output_sum_field
    )
    arcpy.management.AddField(
        output_fc_path, output_std_field, "DOUBLE", field_alias=output_std_field
    )
    return output_fc_path


def _write_output(output_fc_path, sums, output_sum_field, output_std_field):
    raw_values = []
    with arcpy.da.UpdateCursor(output_fc_path, ["OID@", output_sum_field]) as cursor:
        for row in cursor:
            raw_value = sums.get(row[0], 0.0)
            row[1] = raw_value
            cursor.updateRow(row)
            raw_values.append(raw_value)

    if not raw_values:
        _fail("Error: The output feature class contains no rows.")

    min_sum = float(min(raw_values))
    max_sum = float(max(raw_values))

    with arcpy.da.UpdateCursor(
        output_fc_path, [output_sum_field, output_std_field]
    ) as cursor:
        for raw_value, _std in cursor:
            if raw_value is None:
                std_value = 0.0
            elif max_sum == min_sum:
                std_value = 0.0
            else:
                std_value = (float(raw_value) - min_sum) / (max_sum - min_sum)
            cursor.updateRow([raw_value, std_value])


# ----------------------------------------------------------------------
# main
# ----------------------------------------------------------------------
try:
    # --- INPUT PARAMETERS (v1.0.0 order) ---
    criteria_table = arcpy.GetParameter(0)
    if criteria_table is None:
        criteria_table = arcpy.GetParameterAsText(0)
    diversity_domain = _normalize_domain(arcpy.GetParameterAsText(1))
    output_fc_path = arcpy.GetParameterAsText(2)
    output_sum_field = (arcpy.GetParameterAsText(3) or "").strip()
    output_std_field = (arcpy.GetParameterAsText(4) or "").strip()

    default_sum_field, default_std_field = _default_field_names(diversity_domain)
    if not output_sum_field:
        output_sum_field = default_sum_field
        arcpy.AddMessage(
            f"Sum output field not provided; using default '{default_sum_field}'."
        )
    if not output_std_field:
        output_std_field = default_std_field
        arcpy.AddMessage(
            f"Standardized output field not provided; using default "
            f"'{default_std_field}'."
        )

    criteria_rows = _parse_criteria_table(criteria_table)
    if not criteria_rows:
        _fail("Error: No valid criteria rows provided in the Value Table.")

    # Resolve layers to catalog paths, so selections/definition queries do not
    # silently reduce the input below a full copy of the analytical grid.
    resolved_rows = []
    for layer, field_value, weight in criteria_rows:
        resolved_rows.append((_catalog_path(layer), field_value, weight))
    criteria_rows = resolved_rows

    # Output path and field-name validation before anything is deleted.
    _validate_output_workspace(output_fc_path)
    output_sum_field = _validate_field_name(
        output_sum_field, "Raw output field", output_std_field
    )
    output_std_field = _validate_field_name(
        output_std_field, "Standardized output field", output_sum_field
    )

    protected = {_norm_path(layer) for layer, _f, _w in criteria_rows}
    output_catalog = (
        _catalog_path(output_fc_path)
        if arcpy.Exists(output_fc_path)
        else output_fc_path
    )
    if _norm_path(output_catalog) in protected:
        _fail(
            f"Error: Output '{output_fc_path}' points to an input criterion. "
            f"Choose a different output location."
        )

    arcpy.AddMessage(
        f"Loaded {len(criteria_rows)} criteria rows for aggregation."
    )

    # The first criterion is the spatial template for the output.
    template = _read_template(criteria_rows[0][0])
    arcpy.AddMessage(
        f"Using the first criterion as template: "
        f"'{template['desc'].name}' ({template['count']} features)."
    )

    # Read and validate every criterion; collect values by OBJECTID.
    sums = {oid: 0.0 for oid in template["oids"]}
    for index, (layer, field_value, weight) in enumerate(criteria_rows, start=1):
        name = arcpy.Describe(layer).name
        arcpy.AddMessage(
            f"Processing criterion {index}: '{name}' "
            f"(field: {field_value}, weight: {weight})."
        )
        values = _read_criterion(layer, field_value, template)
        for oid, value in values.items():
            sums[oid] += value * weight

    # Copy the template, keep geometry + OBJECTID, drop criterion attributes.
    _create_output(template, output_fc_path, output_sum_field, output_std_field)
    _write_output(output_fc_path, sums, output_sum_field, output_std_field)
    arcpy.AddMessage("Aggregation and Min-Max standardization completed.")

    # Add to the active map when running inside ArcGIS Pro.
    try:
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        map_obj = aprx.activeMap
        if map_obj:
            map_obj.addDataFromPath(output_fc_path)
        arcpy.AddMessage("Output layer added to the active map.")
    except Exception as exc:
        arcpy.AddWarning(
            f"Aggregation completed successfully, but the output could not be "
            f"added to the current map: {exc}"
        )

except arcpy.ExecuteError:
    arcpy.AddError("Geoprocessing error occurred:")
    arcpy.AddError(arcpy.GetMessages(2))
    raise

except Exception as exc:
    arcpy.AddError(f"Python error occurred: {exc}")
    raise

finally:
    arcpy.ClearWorkspaceCache_management()
