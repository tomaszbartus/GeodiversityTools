# coding=utf-8
"""
Toolbox: GeodiversityTools (for ArcGIS Pro)
Module: grid_core
Version: v.1.1.0
Short description: Shared engine for artificial analytical grids (AG tool and future grid tools).
Author: Tomasz Bartuś (bartus[at]agh.edu.pl)
2026-12-29

The infinite lattice (origin, shape, cell area) is defined first; cells are then
selected or clipped to the working area. The grid coordinate system must be
projected; cell area is given in square metres (m²); offsets and buffer in metres.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from typing import Callable, Dict, Iterator, List, Optional, Sequence, Tuple

import arcpy

SHAPES = ("SQUARE", "BRICK", "HEXAGON", "TRIANGLE")
ANCHORS = ("EXTENT", "CRS")
BOUNDARY_MODES = ("CONTAINED", "CLIP", "FULL", "CENTROID")

# arcpy.Geometry.intersect(other, dimension): 4 = wynik dwuwymiarowy (poligon)
_POLYGON_DIMENSION = 4
_FULL_REL_TOL = 1e-7
_MIN_REL_AREA = 1e-10
_MIN_ABS_AREA = 1e-9
_MAX_CANDIDATE_CELLS = 2_000_000

LogFn = Optional[Callable[[str], None]]


class GridError(Exception):
    """Input data or configuration error with a user-facing message."""


@dataclass(frozen=True)
class ShapeSpec:
    """Parametry jednej pelnej komorki i kraty w jednostkach ukladu."""

    shape: str
    area: float                  # pole pelnej komorki [jednostki^2]
    side: Optional[float]        # bok: kwadrat, cegielka, trojkat
    radius: Optional[float]      # promien okregu opisanego: szesciokat
    cell_width: float            # szerokosc bbox komorki
    cell_height: float           # wysokosc bbox komorki
    col_pitch: float             # podzialka w poziomie (sasiednie komorki / rzedy)
    row_pitch: float             # podzialka w pionie (miedzy wierszami)
    stagger: float               # przesuniecie wiersza nieparzystego w X
    pattern_period_y: float      # okres powtarzania parzystosci wierszy w Y


def make_shape_spec(shape: str, area_units2: float) -> ShapeSpec:
    """Return lattice geometry for the requested full cell area.

    The cell area is the common canonical measure of "cell size" for all shapes,
    so full cells always have the same area.
    """
    shape_key = str(shape or "").strip().upper()
    area = float(area_units2)
    if not math.isfinite(area) or area <= 0.0:
        raise GridError("Cell area must be a positive, finite number.")
    if shape_key not in SHAPES:
        raise GridError("Unknown grid shape: %r. Allowed: %s." % (shape, ", ".join(SHAPES)))

    if shape_key == "SQUARE":
        side = math.sqrt(area)
        return ShapeSpec(
            shape=shape_key, area=area, side=side, radius=None,
            cell_width=side, cell_height=side,
            col_pitch=side, row_pitch=side, stagger=0.0, pattern_period_y=side,
        )

    if shape_key == "BRICK":
        side = math.sqrt(area)
        return ShapeSpec(
            shape=shape_key, area=area, side=side, radius=None,
            cell_width=side, cell_height=side,
            col_pitch=side, row_pitch=side,
            stagger=side / 2.0, pattern_period_y=2.0 * side,
        )

    if shape_key == "HEXAGON":
        # Szesciokat "pointy-top" (wierzcholki na gorze i dole), wiersze poziome,
        # wiersze nieparzyste przesuniete o pol szerokosci.
        # Pole = (3*sqrt(3)/2) * R^2, szerokosc = sqrt(3)*R,
        # wysokosc = 2*R, podzialka wierszy = 1.5*R.
        radius = math.sqrt(2.0 * area / (3.0 * math.sqrt(3.0)))
        width = math.sqrt(3.0) * radius
        row_pitch = 1.5 * radius
        return ShapeSpec(
            shape=shape_key, area=area, side=None, radius=radius,
            cell_width=width, cell_height=2.0 * radius,
            col_pitch=width, row_pitch=row_pitch,
            stagger=width / 2.0, pattern_period_y=2.0 * row_pitch,
        )

    # TRIANGLE: trojkat rownoboczny, podstawa pozioma, naprzemienne rzedy
    # "gora/dol"; pole = sqrt(3)/4 * a^2, wysokosc = sqrt(3)/2 * a.
    side = math.sqrt(4.0 * area / math.sqrt(3.0))
    height = math.sqrt(3.0) * side / 2.0
    return ShapeSpec(
        shape=shape_key, area=area, side=side, radius=None,
        cell_width=side, cell_height=height,
        col_pitch=side, row_pitch=height,
        stagger=side / 2.0, pattern_period_y=2.0 * height,
    )


# ---------------------------------------------------------------------------
# Uklad wspolrzednych, extent, maska
# ---------------------------------------------------------------------------

def _coerce_sr(value) -> Optional[object]:
    if value is None or value == "":
        return None
    if hasattr(value, "exportToString") and hasattr(value, "type"):
        return value
    if isinstance(value, int):
        return arcpy.SpatialReference(value)
    text = str(value).strip()
    match = re.match(r"^(?:EPSG:)?(\d+)$", text, re.IGNORECASE)
    if match:
        return arcpy.SpatialReference(int(match.group(1)))
    return arcpy.SpatialReference(text)


def _same_sr(a, b) -> bool:
    try:
        ca = int(getattr(a, "factoryCode", 0) or 0)
        cb = int(getattr(b, "factoryCode", 0) or 0)
        if ca != 0 and ca == cb:
            return True
    except Exception:
        pass
    try:
        return a.exportToString() == b.exportToString()
    except Exception:
        return getattr(a, "name", None) == getattr(b, "name", None)


def meters_per_unit(grid_sr) -> float:
    """Waliduje uklad siatki i zwraca liczbe metrow na jednostke ukladu."""
    sr = _coerce_sr(grid_sr)
    if sr is None:
        raise GridError("Grid coordinate system was not specified.")
    sr_type = getattr(sr, "type", None)
    if sr_type == "Geographic":
        raise GridError(
            "The grid coordinate system is geographic (degrees). A regular grid with "
            "cell area in m² requires a projected coordinate system, e.g. EPSG:2180 – "
            "in degrees, cells would not be regular or equal in area on the ground."
        )
    if sr_type != "Projected":
        raise GridError(
            "The grid coordinate system must be projected; received type: %r." % (sr_type,)
        )
    mpu = getattr(sr, "metersPerUnit", None)
    try:
        mpu = float(mpu)
    except Exception:
        mpu = 0.0
    if not math.isfinite(mpu) or mpu <= 0.0:
        raise GridError("Cannot determine the metres-per-unit factor of the grid coordinate system.")
    return mpu


def _coerce_extent(value) -> Tuple[float, float, float, float]:
    """Convert arcpy.Extent / tuple / text 'xmin ymin xmax ymax' to a tuple."""
    if value is None:
        raise GridError("Extent was not specified.")
    if isinstance(value, (tuple, list)) and len(value) == 4:
        try:
            vals = tuple(float(v) for v in value)
        except Exception:
            raise GridError("Extent must contain four numbers: xmin, ymin, xmax, ymax.")
    elif all(hasattr(value, attr) for attr in ("XMin", "YMin", "XMax", "YMax")):
        vals = (float(value.XMin), float(value.YMin), float(value.XMax), float(value.YMax))
    else:
        text = str(value).replace(",", " ").strip()
        parts = text.split()
        if len(parts) != 4:
            raise GridError("Cannot read the extent (expected: xmin ymin xmax ymax).")
        try:
            vals = tuple(float(p) for p in parts)
        except Exception:
            raise GridError("Cannot read the extent (expected four numbers).")
    xmin, ymin, xmax, ymax = vals
    if not all(math.isfinite(v) for v in vals):
        raise GridError("Extent contains infinite or NaN values.")
    if xmax <= xmin or ymax <= ymin:
        raise GridError("Extent must have positive width and height (xmax > xmin, ymax > ymin).")
    return (xmin, ymin, xmax, ymax)


def _layer_extent(layer: str, target_sr) -> Tuple[float, float, float, float]:
    """Extent of the layer in target_sr, respecting the layer selection and definition query.

    arcpy.Describe(layer).extent returns the extent of the whole source (ignoring the
    selection), so when the layer feature count differs from the source feature count,
    the extent is computed from the geometry actually visible in the layer (SearchCursor).
    """
    desc = arcpy.Describe(layer)
    src_sr = getattr(desc, "spatialReference", None)
    if src_sr is None or getattr(src_sr, "type", None) == "Unknown":
        raise GridError("The extent source layer has no recognized coordinate system.")
    same = _same_sr(src_sr, target_sr)

    use_cursor = False
    try:
        layer_count = int(arcpy.management.GetCount(layer)[0])
        catalog_path = getattr(desc, "catalogPath", None)
        source_count = None
        if catalog_path:
            try:
                source_count = int(arcpy.management.GetCount(catalog_path)[0])
            except Exception:
                source_count = None
        if layer_count == 0:
            raise GridError(
                "The extent source layer is empty (no features or empty selection)."
            )
        if source_count is not None and layer_count != source_count:
            use_cursor = True
    except GridError:
        raise
    except Exception:
        use_cursor = False

    if not use_cursor:
        ext = getattr(desc, "extent", None)
        if ext is None or any(
            not math.isfinite(float(v))
            for v in (ext.XMin, ext.YMin, ext.XMax, ext.YMax)
        ):
            raise GridError("The extent source layer is empty or has an invalid extent.")
        if ext.XMax <= ext.XMin or ext.YMax <= ext.YMin:
            raise GridError("The extent source layer has zero width or height.")
        if same:
            return (float(ext.XMin), float(ext.YMin), float(ext.XMax), float(ext.YMax))
        ring = arcpy.Polygon(
            arcpy.Array([
                arcpy.Point(ext.XMin, ext.YMin),
                arcpy.Point(ext.XMax, ext.YMin),
                arcpy.Point(ext.XMax, ext.YMax),
                arcpy.Point(ext.XMin, ext.YMax),
            ]),
            src_sr,
        )
        try:
            projected = ring.projectAs(target_sr)
        except Exception as exc:
            raise GridError(
                "Failed to project the extent of the source layer to the grid coordinate system: %s" % (exc,)
            )
        pe = projected.extent
        return (float(pe.XMin), float(pe.YMin), float(pe.XMax), float(pe.YMax))

    # Wolniejsza, dokladna sciezka dla warstwy z zaznaczeniem / filtrem.
    xmin = ymin = float("inf")
    xmax = ymax = float("-inf")
    count = 0
    with arcpy.da.SearchCursor(layer, ["SHAPE@"]) as cur:
        for row in cur:
            geom = row[0]
            if geom is None:
                continue
            if not same:
                try:
                    geom = geom.projectAs(target_sr)
                except Exception as exc:
                    raise GridError(
                        "Failed to project the geometry of the source layer to the "
                        "grid coordinate system: %s" % (exc,)
                    )
            e = geom.extent
            if e is None or e.XMin is None:
                continue
            if not all(math.isfinite(float(v)) for v in (e.XMin, e.YMin, e.XMax, e.YMax)):
                continue
            xmin = min(xmin, float(e.XMin))
            ymin = min(ymin, float(e.YMin))
            xmax = max(xmax, float(e.XMax))
            ymax = max(ymax, float(e.YMax))
            count += 1
    if count == 0:
        raise GridError("The extent source layer contains no geometry (empty layer or empty selection).")
    if xmax <= xmin or ymax <= ymin:
        raise GridError("The extent source layer has zero width or height.")
    return (xmin, ymin, xmax, ymax)


def resolve_extent(
    in_features: Optional[str],
    manual_extent,
    grid_crs,
    buffer_m: float = 0.0,
) -> Tuple[Tuple[float, float, float, float], object, float]:
    """Determine the extent in the grid coordinate system.

    Returns (extent, grid_sr, meters_per_unit).

    - in_features: layer/feature class used to derive the extent (and the default CRS),
    - manual_extent: optional extent overriding the layer extent; coordinates are
      always in the grid coordinate system (grid_crs or the layer CRS),
    - grid_crs: optional grid coordinate system; if given, the layer extent is
      projected to it,
    - buffer_m: optional expansion (positive) / shrink (negative) of the extent
      in metres.
    """
    if not in_features and manual_extent is None:
        raise GridError("Specify an extent source layer or provide the extent manually.")

    layer_sr = None
    if in_features:
        desc = arcpy.Describe(in_features)
        layer_sr = getattr(desc, "spatialReference", None)

    sr = _coerce_sr(grid_crs)
    if sr is None:
        sr = layer_sr
    if sr is None:
        raise GridError(
            "Cannot determine the grid coordinate system: specify grid_crs or an extent source layer."
        )
    mpu = meters_per_unit(sr)

    if manual_extent is not None:
        ext = _coerce_extent(manual_extent)
    else:
        ext = _layer_extent(in_features, sr)

    try:
        buf_m = float(buffer_m) if buffer_m is not None else 0.0
    except Exception:
        raise GridError("Extent buffer must be a number.")
    if not math.isfinite(buf_m):
        raise GridError("Extent buffer must be a finite number.")
    buf = buf_m / mpu
    xmin, ymin, xmax, ymax = ext
    ext = (xmin - buf, ymin - buf, xmax + buf, ymax + buf)
    ext = _coerce_extent(ext)
    return ext, sr, mpu


def load_union_geometry(feature_layer: str, target_sr) -> object:
    """Wczytuje poligony warstwy (z zaznaczeniem/filtrem) i zwraca ich sume w target_sr."""
    desc = arcpy.Describe(feature_layer)
    shape_type = getattr(desc, "shapeType", None)
    if shape_type != "Polygon":
        raise GridError(
            "The mask layer must contain polygons (received type: %r)." % (shape_type,)
        )
    src_sr = getattr(desc, "spatialReference", None)
    if src_sr is None or getattr(src_sr, "type", None) == "Unknown":
        raise GridError("The mask layer has no recognized coordinate system.")
    same = _same_sr(src_sr, target_sr)

    merged = None
    with arcpy.da.SearchCursor(feature_layer, ["SHAPE@"]) as cur:
        for row in cur:
            geom = row[0]
            if geom is None:
                continue
            if not same:
                try:
                    geom = geom.projectAs(target_sr)
                except Exception as exc:
                    raise GridError(
                        "Failed to project the mask geometry to the grid coordinate system: %s" % (exc,)
                    )
            merged = geom if merged is None else merged.union(geom)
    if merged is None or merged.area <= 0.0:
        raise GridError("The mask layer is empty (no polygon geometry).")
    return merged


# ---------------------------------------------------------------------------
# Krata: kandydaci komorek
# ---------------------------------------------------------------------------

@dataclass
class Cell:
    col: int
    row: int
    points: Tuple[Tuple[float, float], ...]
    tri_dir: Optional[int]      # 1 = trojkat skierowany w gore, 0 = w dol, None = inny ksztalt
    cx: float                   # srodek / centroid
    cy: float
    minx: float
    miny: float
    maxx: float
    maxy: float


def _make_cell(col, row, points, tri_dir, cx, cy) -> Cell:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return Cell(
        col=int(col), row=int(row), points=tuple(points), tri_dir=tri_dir,
        cx=float(cx), cy=float(cy),
        minx=min(xs), miny=min(ys), maxx=max(xs), maxy=max(ys),
    )


def _bbox_overlaps(cell: Cell, bbox: Tuple[float, float, float, float]) -> bool:
    rxmin, rymin, rxmax, rymax = bbox
    # tylko dodatnie pole wspolne; styczne krawedzie / wierzcholki pomijamy
    return cell.maxx > rxmin and cell.minx < rxmax and cell.maxy > rymin and cell.miny < rymax


def _candidate_ranges(spec: ShapeSpec, ox: float, oy: float, bbox):
    rxmin, rymin, rxmax, rymax = bbox
    i0 = int(math.floor((rxmin - ox) / spec.col_pitch)) - 2
    i1 = int(math.floor((rxmax - ox) / spec.col_pitch)) + 2
    j0 = int(math.floor((rymin - oy) / spec.row_pitch)) - 2
    j1 = int(math.floor((rymax - oy) / spec.row_pitch)) + 2
    return i0, i1, j0, j1


def _iter_candidates(spec: ShapeSpec, ox: float, oy: float, bbox) -> Iterator[Cell]:
    """Generuje wszystkie komorki kraty, ktorych bbox dodatnio przecina bbox obszaru."""
    i0, i1, j0, j1 = _candidate_ranges(spec, ox, oy, bbox)
    shape = spec.shape

    if shape in ("SQUARE", "BRICK"):
        s = spec.side
        for j in range(j0, j1 + 1):
            y0 = oy + j * s
            y1 = y0 + s
            if y1 <= bbox[1] or y0 >= bbox[3]:
                continue
            shift = spec.stagger if (shape == "BRICK" and (j & 1)) else 0.0
            for i in range(i0, i1 + 1):
                x0 = ox + (i * s) + shift
                x1 = x0 + s
                if x1 <= bbox[0] or x0 >= bbox[2]:
                    continue
                pts = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
                cell = _make_cell(i, j, pts, None, (x0 + x1) / 2.0, (y0 + y1) / 2.0)
                if _bbox_overlaps(cell, bbox):
                    yield cell
        return

    if shape == "HEXAGON":
        r = spec.radius
        width = spec.cell_width
        h_total = spec.cell_height
        rp = spec.row_pitch
        half_w = width / 2.0
        cos_vals = tuple(math.cos(math.radians(30.0 + 60.0 * k)) * r for k in range(6))
        sin_vals = tuple(math.sin(math.radians(30.0 + 60.0 * k)) * r for k in range(6))
        for j in range(j0, j1 + 1):
            cy = oy + r + j * rp
            y0 = cy - r
            y1 = cy + r
            if y1 <= bbox[1] or y0 >= bbox[3]:
                continue
            shift = spec.stagger if (j & 1) else 0.0
            for i in range(i0, i1 + 1):
                cx = ox + half_w + i * width + shift
                x0 = cx - half_w
                x1 = cx + half_w
                if x1 <= bbox[0] or x0 >= bbox[2]:
                    continue
                pts = tuple((cx + dx, cy + dy) for dx, dy in zip(cos_vals, sin_vals))
                cell = _make_cell(i, j, pts, None, cx, cy)
                if _bbox_overlaps(cell, bbox):
                    yield cell
        return

    # TRIANGLE
    s = spec.side
    h = spec.cell_height
    for j in range(j0, j1 + 1):
        yb = oy + j * h
        yt = yb + h
        if yt <= bbox[1] or yb >= bbox[3]:
            continue
        parity = j & 1
        for k in range(i0, i1 + 1):
            if parity == 0:
                # gorujacy: podstawa [k, k+1] na dole, wierzcholek na (k+0.5, gora)
                up_pts = (
                    (ox + k * s, yb),
                    (ox + (k + 1.0) * s, yb),
                    (ox + (k + 0.5) * s, yt),
                )
                # dolujacy: podstawa [k+0.5, k+1.5] na gorze, wierzcholek na (k+1, dol)
                down_pts = (
                    (ox + (k + 0.5) * s, yt),
                    (ox + (k + 1.0) * s, yb),
                    (ox + (k + 1.5) * s, yt),
                )
            else:
                # wiersz nieparzysty: dolne wierzcholki przesuniete o 0.5*s
                up_pts = (
                    (ox + (k + 0.5) * s, yb),
                    (ox + (k + 1.5) * s, yb),
                    (ox + (k + 1.0) * s, yt),
                )
                down_pts = (
                    (ox + k * s, yt),
                    (ox + (k + 0.5) * s, yb),
                    (ox + (k + 1.0) * s, yt),
                )

            cx = sum(p[0] for p in up_pts) / 3.0
            cy = sum(p[1] for p in up_pts) / 3.0
            cell = _make_cell(2 * k, j, up_pts, 1, cx, cy)
            if _bbox_overlaps(cell, bbox):
                yield cell

            cx = sum(p[0] for p in down_pts) / 3.0
            cy = sum(p[1] for p in down_pts) / 3.0
            cell = _make_cell(2 * k + 1, j, down_pts, 0, cx, cy)
            if _bbox_overlaps(cell, bbox):
                yield cell


# ---------------------------------------------------------------------------
# Raport
# ---------------------------------------------------------------------------

@dataclass
class GridReport:
    shape: str
    spec: ShapeSpec
    grid_sr_name: str
    grid_sr_code: Optional[int]
    meters_per_unit: float
    field_area_m2: float
    cell_area_units2: float
    extent: Tuple[float, float, float, float]
    anchor_mode: str
    offset_x_m: float
    offset_y_m: float
    origin_x_units: float
    origin_y_units: float
    boundary_mode: str
    has_mask: bool
    region_area_units2: float
    count_total: int
    count_full: int
    count_fragments: int
    out_area_units2: float
    coverage_ratio: float
    grid_id_min: int
    grid_id_max: int
    row_min: Optional[int]
    row_max: Optional[int]
    col_min: Optional[int]
    col_max: Optional[int]
    triangle_up: int
    triangle_down: int
    out_features: str


def _fmt_pitch_relation(total_units: float, pitch_units: float, mpu: float) -> str:
    ratio = total_units / pitch_units
    nearest = int(round(ratio))
    rem_m = (total_units - nearest * pitch_units) * mpu
    return "%.6f (nearest multiple: %d × %.3f m; remainder: %+.6f m)" % (
        ratio, nearest, pitch_units * mpu, rem_m,
    )


def format_report(rep: GridReport) -> str:
    spec = rep.spec
    mpu = rep.meters_per_unit
    m2 = mpu * mpu
    xmin, ymin, xmax, ymax = rep.extent
    width = xmax - xmin
    height = ymax - ymin
    lines: List[str] = []
    lines.append("AG – Artificial Grids – control report")
    sr_label = rep.grid_sr_name or "(unnamed coordinate system)"
    if rep.grid_sr_code:
        sr_label += " (EPSG:%s)" % rep.grid_sr_code
    lines.append("Shape: %s | full cell area: %.3f m² | coordinate system: %s" % (
        rep.shape, rep.field_area_m2, sr_label,
    ))

    if rep.shape == "SQUARE":
        detail = "side = %.3f m" % (spec.side * mpu)
    elif rep.shape == "BRICK":
        detail = "side = %.3f m; row shift = %.3f m" % (
            spec.side * mpu, spec.stagger * mpu,
        )
    elif rep.shape == "HEXAGON":
        detail = (
            "circumradius R = %.3f m; width = %.3f m; height = %.3f m; "
            "row pitch = %.3f m; row shift = %.3f m"
            % (
                spec.radius * mpu, spec.cell_width * mpu, spec.cell_height * mpu,
                spec.row_pitch * mpu, spec.stagger * mpu,
            )
        )
    else:
        detail = (
            "side = %.3f m; height = %.3f m; row pitch = %.3f m; "
            "row shift = %.3f m"
            % (
                spec.side * mpu, spec.cell_height * mpu,
                spec.row_pitch * mpu, spec.stagger * mpu,
            )
        )
    lines.append("Geometry: " + detail)
    lines.append(
        "Lattice: cell bbox = %.3f × %.3f m; pitch X = %.3f m, Y = %.3f m; "
        "row parity period Y = %.3f m"
        % (
            spec.cell_width * mpu, spec.cell_height * mpu,
            spec.col_pitch * mpu, spec.row_pitch * mpu,
            spec.pattern_period_y * mpu,
        )
    )
    lines.append(
        "Extent: X %.3f..%.3f (W = %.3f m), Y %.3f..%.3f (H = %.3f m); area = %.3f m²"
        % (xmin, xmax, width * mpu, ymin, ymax, height * mpu, width * height * m2)
    )
    lines.append(
        "Anchor: %s; dx = %+.3f m, dy = %+.3f m; grid origin = (%.3f, %.3f) m"
        % (
            rep.anchor_mode, rep.offset_x_m, rep.offset_y_m,
            rep.origin_x_units * mpu, rep.origin_y_units * mpu,
        )
    )
    lines.append(
        "Working area: %.3f m² (%s)"
        % (rep.region_area_units2 * m2, "extent + mask" if rep.has_mask else "extent")
    )
    lines.append("W / pitch X = " + _fmt_pitch_relation(width, spec.col_pitch, mpu))
    lines.append("H / pitch Y = " + _fmt_pitch_relation(height, spec.row_pitch, mpu))
    lines.append("Boundary mode: " + rep.boundary_mode)
    pct = 100.0 * rep.coverage_ratio
    lines.append(
        "Result: cells = %d (full = %d, fragments = %d); total cell area = %.3f m²; "
        "share of working area = %.3f%%"
        % (
            rep.count_total, rep.count_full, rep.count_fragments,
            rep.out_area_units2 * m2, pct,
        )
    )
    if rep.row_min is not None:
        idx_line = "Indices: GRID_ID %d..%d; ROW_I %d..%d; COL_I %d..%d" % (
            rep.grid_id_min, rep.grid_id_max,
            rep.row_min, rep.row_max, rep.col_min, rep.col_max,
        )
        if rep.shape == "TRIANGLE":
            idx_line += "; triangles up = %d, down = %d" % (
                rep.triangle_up, rep.triangle_down,
            )
        lines.append(idx_line)
    lines.append("Feature class: " + rep.out_features)

    if rep.boundary_mode == "CLIP":
        if rep.count_fragments == 0:
            if rep.has_mask:
                lines.append(
                    "Conclusion: CLIP – no fragments; all cells within the area are full cells."
                )
            else:
                lines.append(
                    "Conclusion: CLIP – no fragments; the extent is covered by full cells."
                )
        else:
            lines.append(
                "Conclusion: CLIP – %d of %d cells are clipped (fragments)."
                % (rep.count_fragments, rep.count_total)
            )
            if not rep.has_mask:
                if rep.shape == "SQUARE":
                    lines.append(
                        "  The rectangular extent does not align with the grid lines: "
                        "check the W/H remainders and the offset."
                    )
                else:
                    lines.append(
                        "  For BRICK/HEXAGON/TRIANGLE, cell edges do not align with the "
                        "rectangular extent (shifted rows or slanted sides), so "
                        "boundary fragments are normal."
                    )
            else:
                lines.append("  Fragments may result from the extent boundary and/or the mask boundary.")
    elif rep.boundary_mode == "CONTAINED":
        if pct >= 99.9995:
            lines.append(
                "Conclusion: CONTAINED – %d full cells entirely inside the working "
                "area; no fragments; the area is fully covered." % rep.count_total
            )
        else:
            lines.append(
                "Conclusion: CONTAINED – %d full cells entirely inside the working "
                "area; no fragments; cells do not extend outside the area (area share "
                "%.1f%%)." % (rep.count_total, pct)
            )
            lines.append(
                "  The remaining part of the area along the boundary is not covered – "
                "cells intersected by the boundary were rejected."
            )
    elif rep.boundary_mode == "FULL":
        lines.append(
            "Conclusion: FULL – %d full cells, no fragments; cells may extend outside "
            "the area (area share %.1f%%)." % (rep.count_total, pct)
        )
    else:
        lines.append(
            "Conclusion: CENTROID – %d full cells selected by centroid, no fragments "
            "(area share %.1f%%)." % (rep.count_total, pct)
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Generowanie siatki
# ---------------------------------------------------------------------------

def _as_geometry(cell: Cell, grid_sr):
    arr = arcpy.Array([arcpy.Point(x, y) for x, y in cell.points])
    return arcpy.Polygon(arr, grid_sr)


def _extent_polygon(extent, grid_sr):
    xmin, ymin, xmax, ymax = extent
    return arcpy.Polygon(
        arcpy.Array([
            arcpy.Point(xmin, ymin),
            arcpy.Point(xmax, ymin),
            arcpy.Point(xmax, ymax),
            arcpy.Point(xmin, ymax),
        ]),
        grid_sr,
    )


def _delete_quiet(path: str) -> None:
    try:
        if arcpy.Exists(path):
            arcpy.management.Delete(path)
    except Exception:
        pass


def generate_grid(
    out_features: str,
    grid_shape: str,
    field_area_m2: float,
    extent: Sequence[float],
    grid_sr,
    anchor_mode: str = "EXTENT",
    offset_x_m: float = 0.0,
    offset_y_m: float = 0.0,
    boundary_mode: str = "CONTAINED",
    mask_geometry=None,
    log: LogFn = None,
) -> GridReport:
    """Create a regular analytical grid and return the control report.

    Parameters
    ----------
    out_features : path of the output feature class (file geodatabase)
    grid_shape : SQUARE | BRICK | HEXAGON | TRIANGLE
    field_area_m2 : full cell area in square metres (common to all shapes)
    extent : (xmin, ymin, xmax, ymax) in the grid coordinate system
    grid_sr : arcpy.SpatialReference (projected)
    anchor_mode : EXTENT (origin at the lower-left corner of the extent + offset)
                  or CRS (origin at (0, 0) of the coordinate system + offset)
    offset_x_m, offset_y_m : grid offsets in metres (positive = right / up)
    boundary_mode : CONTAINED (default; only full cells entirely inside the working
                    area - cell edges may coincide with the area boundary), CLIP
                    (clip cells to the area), FULL (only full cells with any common
                    area with the working area; may extend outside the area),
                    CENTROID (only full cells whose centroid lies inside the area)
    mask_geometry : optional polygon (in the grid coordinate system); working area =
                    extent intersected with mask
    log : optional function accepting a text message
    """
    log_fn = log or (lambda _msg: None)
    if not out_features:
        raise GridError("Output feature class path was not specified.")

    shape_key = str(grid_shape or "").strip().upper()
    anchor_key = str(anchor_mode or "").strip().upper()
    boundary_key = str(boundary_mode or "").strip().upper()
    if anchor_key not in ANCHORS:
        raise GridError("Unknown anchor mode: %r. Allowed: %s." % (anchor_mode, ", ".join(ANCHORS)))
    if boundary_key not in BOUNDARY_MODES:
        raise GridError(
            "Unknown boundary mode: %r. Allowed: %s." % (boundary_mode, ", ".join(BOUNDARY_MODES))
        )

    grid_sr = _coerce_sr(grid_sr)
    mpu = meters_per_unit(grid_sr)
    area_m2 = float(field_area_m2)
    if not math.isfinite(area_m2) or area_m2 <= 0.0:
        raise GridError("Cell area (field_area_m2) must be a positive number.")
    try:
        dx_m = float(offset_x_m) if offset_x_m is not None else 0.0
        dy_m = float(offset_y_m) if offset_y_m is not None else 0.0
    except Exception:
        raise GridError("Offsets offset_x and offset_y must be numbers.")
    if not math.isfinite(dx_m) or not math.isfinite(dy_m):
        raise GridError("Offsets offset_x and offset_y must be finite numbers.")

    extent_t = _coerce_extent(extent)
    xmin, ymin, xmax, ymax = extent_t
    area_units2 = area_m2 / (mpu * mpu)
    spec = make_shape_spec(shape_key, area_units2)

    dx_units = dx_m / mpu
    dy_units = dy_m / mpu
    if anchor_key == "EXTENT":
        ox = xmin + dx_units
        oy = ymin + dy_units
    else:
        ox = dx_units
        oy = dy_units

    # Obszar roboczy = extent (i opcjonalnie czesc wspolna z maska).
    try:
        region_geom = _extent_polygon(extent_t, grid_sr)
    except Exception as exc:
        raise GridError("Cannot build the extent geometry: %s" % (exc,))
    has_mask = mask_geometry is not None
    if has_mask:
        try:
            region_geom = region_geom.intersect(mask_geometry, _POLYGON_DIMENSION)
        except Exception as exc:
            raise GridError("Error while computing the intersection of the extent and the mask: %s" % (exc,))
        if region_geom is None or region_geom.area <= 0.0:
            raise GridError("The intersection of the extent and the mask is empty.")
    region_area = float(region_geom.area)
    re = region_geom.extent
    region_bbox = (float(re.XMin), float(re.YMin), float(re.XMax), float(re.YMax))

    # Zabezpieczenie przed przypadkowym wygenerowaniem milionow komorek.
    i0, i1, j0, j1 = _candidate_ranges(spec, ox, oy, region_bbox)
    estimated = (i1 - i0 + 1) * (j1 - j0 + 1) * (2 if shape_key == "TRIANGLE" else 1)
    if estimated > _MAX_CANDIDATE_CELLS:
        raise GridError(
            "The grid would be too large: estimated %d cells (limit %d). "
            "Increase the cell area or reduce the extent." % (estimated, _MAX_CANDIDATE_CELLS)
        )

    x0, y0, x1, y1 = extent_t
    full_tol = max(spec.area * _FULL_REL_TOL, _MIN_ABS_AREA)
    min_area = max(spec.area * _MIN_REL_AREA, _MIN_ABS_AREA)

    out_dir, out_name = os.path.split(out_features)
    if not out_dir:
        raise GridError("The output path must include a workspace (file geodatabase).")

    log_fn(
        "AG: generating %s grid, cell area %.3f m², boundary mode %s, estimated %d candidate cells..."
        % (shape_key, area_m2, boundary_key, estimated)
    )

    created = False
    out_fc = None
    try:
        if arcpy.Exists(out_features):
            arcpy.management.Delete(out_features)
        fc_result = arcpy.management.CreateFeatureclass(
            out_dir, out_name, "POLYGON",
            spatial_reference=grid_sr, has_m="DISABLED", has_z="DISABLED",
        )
        created = True
        if hasattr(fc_result, "getOutput"):
            out_fc = fc_result.getOutput(0)
        else:
            out_fc = fc_result
        out_fc = str(out_fc)
        arcpy.management.AddField(out_fc, "GRID_ID", "LONG")
        arcpy.management.AddField(out_fc, "ROW_I", "LONG")
        arcpy.management.AddField(out_fc, "COL_I", "LONG")
        arcpy.management.AddField(out_fc, "TRI_DIR", "SHORT")
        arcpy.management.AddField(out_fc, "AREA_M2", "DOUBLE")
        arcpy.management.AddField(out_fc, "FULL_AREA", "DOUBLE")

        gid = 0
        count_full = 0
        count_fragments = 0
        out_area = 0.0
        row_min = col_min = None
        row_max = col_max = None
        triangle_up = 0
        triangle_down = 0

        fields = ["SHAPE@", "GRID_ID", "ROW_I", "COL_I", "TRI_DIR", "AREA_M2", "FULL_AREA"]
        with arcpy.da.InsertCursor(out_fc, fields) as cur:
            for cell in _iter_candidates(spec, ox, oy, region_bbox):
                out_geom = None
                part_area = 0.0
                selected = False
                is_full = False

                if boundary_key == "CONTAINED":
                    # Tylko komorki w calosci wewnatrz obszaru roboczego
                    # (styk granic jest dozwolony); wynik to pelna komorka.
                    if not has_mask:
                        if not (
                            cell.minx >= x0 and cell.maxx <= x1
                            and cell.miny >= y0 and cell.maxy <= y1
                        ):
                            continue
                        out_geom = _as_geometry(cell, grid_sr)
                        part_area = spec.area
                        is_full = True
                        selected = True
                    else:
                        cell_geom = _as_geometry(cell, grid_sr)
                        part = cell_geom.intersect(region_geom, _POLYGON_DIMENSION)
                        if part is None:
                            continue
                        # pole czesci wspolnej ~ A oznacza, ze komorka jest
                        # w calosci zawarta w obszarze (z tolerancja numeryczna)
                        if float(part.area) < spec.area - full_tol:
                            continue
                        out_geom = cell_geom
                        part_area = spec.area
                        is_full = True
                        selected = True

                elif boundary_key == "CLIP":
                    if not has_mask:
                        # Szybka sciezka: komorka w calosci w extentcie.
                        if (
                            cell.minx >= x0 and cell.maxx <= x1
                            and cell.miny >= y0 and cell.maxy <= y1
                        ):
                            out_geom = _as_geometry(cell, grid_sr)
                            part_area = spec.area
                            is_full = True
                            selected = True
                        else:
                            cell_geom = _as_geometry(cell, grid_sr)
                            part = cell_geom.intersect(region_geom, _POLYGON_DIMENSION)
                            if part is None:
                                continue
                            part_area = float(part.area)
                            if part_area <= min_area:
                                continue
                            out_geom = part
                            is_full = part_area >= spec.area - full_tol
                            selected = True
                    else:
                        cell_geom = _as_geometry(cell, grid_sr)
                        part = cell_geom.intersect(region_geom, _POLYGON_DIMENSION)
                        if part is None:
                            continue
                        part_area = float(part.area)
                        if part_area <= min_area:
                            continue
                        out_geom = part
                        is_full = part_area >= spec.area - full_tol
                        selected = True

                elif boundary_key == "FULL":
                    if not has_mask:
                        if (
                            cell.minx >= x0 and cell.maxx <= x1
                            and cell.miny >= y0 and cell.maxy <= y1
                        ):
                            out_geom = _as_geometry(cell, grid_sr)
                            selected = True
                        else:
                            cell_geom = _as_geometry(cell, grid_sr)
                            part = cell_geom.intersect(region_geom, _POLYGON_DIMENSION)
                            if part is None or part.area <= min_area:
                                continue
                            out_geom = cell_geom
                            selected = True
                    else:
                        cell_geom = _as_geometry(cell, grid_sr)
                        part = cell_geom.intersect(region_geom, _POLYGON_DIMENSION)
                        if part is None or part.area <= min_area:
                            continue
                        out_geom = cell_geom
                        selected = True
                    is_full = True
                    part_area = spec.area

                else:  # CENTROID
                    inside = False
                    if not has_mask:
                        inside = (x0 < cell.cx < x1) and (y0 < cell.cy < y1)
                    else:
                        point_geom = arcpy.PointGeometry(
                            arcpy.Point(cell.cx, cell.cy), grid_sr
                        )
                        inside = bool(region_geom.contains(point_geom))
                    if not inside:
                        continue
                    out_geom = _as_geometry(cell, grid_sr)
                    is_full = True
                    part_area = spec.area
                    selected = True

                if not selected or out_geom is None:
                    continue

                gid += 1
                tri_dir = -1 if cell.tri_dir is None else int(cell.tri_dir)
                if cell.tri_dir == 1:
                    triangle_up += 1
                elif cell.tri_dir == 0:
                    triangle_down += 1
                cur.insertRow([
                    out_geom, gid, cell.row, cell.col, tri_dir, area_m2, spec.area,
                ])

                if boundary_key == "CLIP":
                    out_area += part_area
                    if is_full:
                        count_full += 1
                    else:
                        count_fragments += 1
                else:
                    out_area += spec.area
                    count_full += 1

                row_min = cell.row if row_min is None else min(row_min, cell.row)
                row_max = cell.row if row_max is None else max(row_max, cell.row)
                col_min = cell.col if col_min is None else min(col_min, cell.col)
                col_max = cell.col if col_max is None else max(col_max, cell.col)

        if gid == 0:
            if boundary_key == "CONTAINED":
                raise GridError(
                    "No full cell lies entirely within the working area. "
                    "Decrease the cell area, change the offset, or select another "
                    "boundary mode (CLIP, FULL, or CENTROID)."
                )
            raise GridError("No grid cell was created within the working area.")
    except BaseException as exc:
        if created and out_fc:
            _delete_quiet(out_fc)
        elif created:
            _delete_quiet(out_features)
        if isinstance(exc, GridError):
            raise
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        raise GridError("Error while creating the grid: %s" % (exc,))

    sr_code = None
    try:
        code = int(getattr(grid_sr, "factoryCode", 0) or 0)
        sr_code = code if code > 0 else None
    except Exception:
        sr_code = None

    report = GridReport(
        shape=shape_key,
        spec=spec,
        grid_sr_name=getattr(grid_sr, "name", "") or "",
        grid_sr_code=sr_code,
        meters_per_unit=mpu,
        field_area_m2=area_m2,
        cell_area_units2=spec.area,
        extent=extent_t,
        anchor_mode=anchor_key,
        offset_x_m=dx_m,
        offset_y_m=dy_m,
        origin_x_units=ox,
        origin_y_units=oy,
        boundary_mode=boundary_key,
        has_mask=has_mask,
        region_area_units2=region_area,
        count_total=gid,
        count_full=count_full,
        count_fragments=count_fragments,
        out_area_units2=out_area,
        coverage_ratio=(out_area / region_area) if region_area > 0 else 0.0,
        grid_id_min=1,
        grid_id_max=gid,
        row_min=row_min,
        row_max=row_max,
        col_min=col_min,
        col_max=col_max,
        triangle_up=triangle_up,
        triangle_down=triangle_down,
        out_features=out_fc or out_features,
    )
    log_fn(format_report(report))
    return report
