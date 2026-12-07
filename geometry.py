"""Shared cross-section geometry for the solver and the live preview.

All lengths are millimetres.  Regression is a Euclidean offset of the initial
port, clipped to the circular grain.  The casing and grain ends do not burn.
Multiport means equally spaced circles on one ring.  Finocyl means the union of
a central circular port and radial slots with semicircular tips; ``fin_d_mm``
is the overall tip-to-tip diameter, not the tip-centre diameter.

Areas and burning perimeters are computed from the same continuous geometry.
There is no pixel contour approximation in the solver.  The legacy Finocyl
pixel/profile settings are consequently unnecessary for numerical accuracy.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

TAU = 2.0 * math.pi
_GAUSS_X, _GAUSS_W = np.polynomial.legendre.leggauss(24)


def _positive(value, name):
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite positive number.") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a finite positive number.")
    return number


def _count(value, name, minimum=1, maximum=64):
    number = _positive(value, name)
    if not number.is_integer() or not minimum <= number <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}.")
    return int(number)


def _parameters(cfg):
    kind = cfg.core_type
    if kind not in {"single", "multiport", "finocyl"}:
        raise ValueError("Unknown port geometry.")
    outer = _positive(cfg.fuel_od_mm, "Fuel OD") / 2.0
    core = _positive(cfg.core_d_mm, "Core/port diameter") / 2.0
    # A finite input can still overflow/underflow when squared for area. Keep
    # headroom for circle intersections and avoid subnormal geometric areas.
    tiny = np.finfo(float).tiny
    if (not math.isfinite(64.0 * outer * outer)
            or outer * outer < 64.0 * tiny
            or core * core < 64.0 * tiny):
        raise ValueError("Geometry dimensions are outside the numerically supported range; check millimetre units.")
    if core >= outer:
        raise ValueError("Core/port diameter must be smaller than fuel OD.")
    count, ring, fin_tip, half_width = 1, 0.0, 0.0, 0.0
    if kind == "multiport":
        count = _count(cfg.port_count, "Port count", minimum=2)
        minimum_ring = core / math.sin(math.pi / count)
        maximum_ring = outer - core
        if minimum_ring >= maximum_ring:
            raise ValueError(
                "Multiport circles cannot fit without overlap or casing contact. "
                "Reduce port diameter/count or increase fuel OD."
            )
        requested_ring = getattr(cfg, "port_ring_radius_mm", None)
        ring = ((minimum_ring + maximum_ring) / 2.0 if requested_ring is None
                else _positive(requested_ring, "Port ring radius"))
        if ring <= minimum_ring:
            raise ValueError("Multiport circles overlap or touch; increase port ring radius.")
        if ring >= maximum_ring:
            raise ValueError("Multiport circles touch or cross the casing; reduce port ring radius.")
    elif kind == "finocyl":
        count = _count(cfg.fin_count, "Fin count", minimum=2)
        fin_tip = _positive(cfg.fin_d_mm, "Fin overall diameter") / 2.0
        half_width = _positive(cfg.fin_width_mm, "Fin width") / 2.0
        if half_width > core:
            raise ValueError("Fin width must be no larger than core diameter.")
        if fin_tip - half_width < core:
            raise ValueError("Fin overall diameter must be at least core diameter + fin width.")
        if fin_tip >= outer:
            raise ValueError("Fin overall diameter must be smaller than fuel OD (casing clearance required).")
    return kind, outer, core, count, ring, fin_tip, half_width


def validate_geometry(cfg):
    """Validate only the currently selected shape; unused fields are ignored."""
    _parameters(cfg)


class GrainGeometry:
    def __init__(self, parameters):
        (self.kind, self.radius_mm, self.core_radius_mm, self.count,
         self.ring_radius_mm, self.fin_tip_radius_mm, self.fin_half_width_mm) = parameters
        outer, core, ring = self.radius_mm, self.core_radius_mm, self.ring_radius_mm
        self.grain_area_mm2 = math.pi * outer * outer
        if self.kind == "multiport":
            angles = np.arange(self.count) * TAU / self.count
            self.port_centers_mm = ring * np.column_stack((np.cos(angles), np.sin(angles)))
            furthest_boundary = math.sqrt(outer**2 + ring**2 - 2 * outer * ring * math.cos(math.pi / self.count))
            self.web_limit_mm = max(ring, furthest_boundary) - core
        else:
            self.port_centers_mm = np.zeros((1, 2))
            self.web_limit_mm = outer - core
        if self.kind == "finocyl":
            endpoint = self.fin_tip_radius_mm - self.fin_half_width_mm
            theta = math.pi / self.count
            tip_distance = math.hypot(max(outer * math.cos(theta) - endpoint, 0.0), outer * math.sin(theta))
            self.web_limit_mm = min(outer - core, tip_distance - self.fin_half_width_mm)
        if not math.isfinite(self.web_limit_mm) or self.web_limit_mm <= 0:
            raise ValueError("Geometry must have a finite positive regression distance to burnout.")
        self.initial_port_area_mm2 = self.area_mm2(0.0)
        if (not math.isfinite(self.grain_area_mm2)
                or not math.isfinite(self.initial_port_area_mm2)
                or not 0.0 < self.initial_port_area_mm2 < self.grain_area_mm2):
            raise ValueError("Geometry must have finite positive port and remaining fuel areas.")
        self.metadata = {
            "model": "continuous offset clipped to circular casing",
            "multiport_layout": "equally spaced single ring",
            "port_ring_radius_mm": self.ring_radius_mm,
            "fin_diameter_definition": "overall rounded-tip diameter",
            "numerical_method": "analytic arcs / radial Gauss quadrature",
            "mechanical_assumption": "remaining fuel/slivers stay retained after port merger and casing contact; casing and end faces are inhibited",
        }
        self.port_centers_mm.setflags(write=False)

    def _web(self, value):
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("Regression distance must be finite.")
        if value < -1e-12:
            raise ValueError("Regression distance cannot be negative.")
        return min(max(0.0, value), self.web_limit_mm)

    def area_mm2(self, web_mm):
        return self._measure(self._web(web_mm))[0]

    def perimeter_mm(self, web_mm):
        """Burning boundary, excluding casing; one-sided value at final burnout."""
        return self._measure(self._web(web_mm))[1]

    @lru_cache(maxsize=4096)
    def _measure(self, web):
        if self.kind == "single":
            radius = self.core_radius_mm + web
            return math.pi * radius * radius, TAU * radius
        if self.kind == "multiport":
            return self._multiport_measure(web)
        if web >= self.web_limit_mm:
            # Where the expanding central circle reaches the casing, a finite
            # burning arc can disappear instantaneously. Keep its left limit.
            left = max(0.0, web - max(1e-9, self.radius_mm * 1e-10))
            return self.grain_area_mm2, self._finocyl_measure(left)[1]
        return self._finocyl_measure(web)

    def _multiport_measure(self, web):
        if web >= self.web_limit_mm:
            return self.grain_area_mm2, 0.0
        r = self.core_radius_mm + web
        R, a, count = self.radius_mm, self.ring_radius_mm, self.count
        others = self.port_centers_mm[1:]
        dx, dy = others[:, 0] - a, others[:, 1]
        distances = np.hypot(dx, dy)
        intersecting = distances < 2.0 * r
        cuts = [0.0, TAU]
        for x, y, d in zip(dx[intersecting], dy[intersecting], distances[intersecting]):
            direction = math.atan2(float(y), float(x))
            half = math.acos(float(d) / (2.0 * r))
            cuts.extend(((direction - half) % TAU, (direction + half) % TAU))
        casing_cos = (R * R - a * a - r * r) / (2.0 * a * r)
        if -1.0 < casing_cos < 1.0:
            angle = math.acos(casing_cos)
            cuts.extend((angle, TAU - angle))
        cuts = np.unique(cuts)
        starts, ends = cuts[:-1], cuts[1:]
        mids = (starts + ends) / 2.0
        xs, ys = a + r * np.cos(mids), r * np.sin(mids)
        exposed = xs * xs + ys * ys < R * R
        if others.size:
            covered = ((xs[:, None] - others[:, 0])**2 + (ys[:, None] - others[:, 1])**2 < r * r).any(axis=1)
            exposed &= ~covered
        starts, ends = starts[exposed], ends[exposed]
        span = float(np.sum(ends - starts))
        area = 0.5 * count * (r * r * span + a * r * float(np.sum(np.sin(ends) - np.sin(starts))))
        # Casing arcs are stationary parts of the port boundary. They contribute
        # to the Green integral for area, but never to burning perimeter.
        casing_hit = (R * R + a * a - r * r) / (2.0 * R * a)
        if casing_hit < 1.0:
            half = math.acos(max(-1.0, casing_hit))
            area += 0.5 * R * R * min(TAU, 2.0 * count * half)
        return min(self.grain_area_mm2, max(0.0, area)), count * r * span

    def _finocyl_measure(self, web):
        R, count = self.radius_mm, self.count
        c = self.core_radius_mm + web
        s = self.fin_half_width_mm + web
        b = self.fin_tip_radius_mm - self.fin_half_width_mm
        wedge = math.pi / count
        # Every change between central circle, slot side, rounded tip and casing
        # is included as an integration boundary. Within an interval the radial
        # envelope and its derivative are smooth.
        cuts = [0.0, wedge, math.atan2(s, b)]
        for radius in (c, R):
            if s < radius:
                cuts.append(math.asin(s / radius))
            cosine = (radius * radius + b * b - s * s) / (2.0 * radius * b)
            if -1.0 < cosine < 1.0:
                cuts.append(math.acos(cosine))
        cuts = np.unique(np.clip(cuts, 0.0, wedge))
        half = (cuts[1:] - cuts[:-1]) / 2.0
        theta = (cuts[1:] + cuts[:-1])[:, None] / 2.0 + half[:, None] * _GAUSS_X
        sin, cos = np.sin(theta), np.cos(theta)
        tip_region = theta <= math.atan2(s, b)
        root = np.sqrt(np.maximum(s * s - b * b * sin * sin, np.finfo(float).tiny))
        # np.where evaluates both branches; these denominators are explicitly
        # safe even where the corresponding branch is inactive.
        radial_slot = np.where(tip_region, b * cos + root, s / np.maximum(sin, 1e-100))
        derivative_slot = np.where(tip_region, s / root, 1.0 / np.maximum(sin, 1e-100))
        slot_active = radial_slot > c
        radius = np.where(slot_active, radial_slot, c)
        derivative = np.where(slot_active, derivative_slot, 1.0)
        derivative = np.where(radius < R, derivative, 0.0)
        radius = np.minimum(radius, R)
        weights = half[:, None] * _GAUSS_W
        area = count * float(np.sum(weights * radius * radius))
        perimeter = 2.0 * count * float(np.sum(weights * radius * derivative))
        return min(self.grain_area_mm2, area), perimeter

    def signed_distance_mm(self, x, y):
        """Distance to the initial port (negative inside); shared with preview."""
        if self.kind == "multiport":
            distance = np.full(np.broadcast_shapes(np.shape(x), np.shape(y)), np.inf)
            for cx, cy in self.port_centers_mm:
                distance = np.minimum(distance, np.hypot(x - cx, y - cy) - self.core_radius_mm)
            return distance
        distance = np.hypot(x, y) - self.core_radius_mm
        if self.kind == "finocyl":
            endpoint = self.fin_tip_radius_mm - self.fin_half_width_mm
            for i in range(self.count):
                angle = TAU * i / self.count
                xx = x * math.cos(angle) + y * math.sin(angle)
                yy = -x * math.sin(angle) + y * math.cos(angle)
                slot_distance = np.hypot(xx - np.clip(xx, 0.0, endpoint), yy) - self.fin_half_width_mm
                distance = np.minimum(distance, slot_distance)
        return distance


@lru_cache(maxsize=32)
def _build_cached(parameters):
    return GrainGeometry(parameters)


def build_geometry(cfg, cancelled=None, progress=None):
    """Return an inexpensive cached continuous geometry for a config-like object."""
    if cancelled is not None and cancelled():
        raise RuntimeError("Calculation cancelled.")
    return _build_cached(_parameters(cfg))


def geometry_preview(cfg, resolution=400, web_mm=0.0):
    """Image: 0=fuel, 1=port, NaN=outside; display with ``origin='lower'``."""
    model = build_geometry(cfg)
    resolution = _count(resolution, "Preview resolution", minimum=16, maximum=2048)
    web = model._web(web_mm)
    R = model.radius_mm
    # Pixel centres match the extent used by imshow exactly.
    axis = (np.arange(resolution) + 0.5) * (2.0 * R / resolution) - R
    x, y = np.meshgrid(axis, axis)
    image = (model.signed_distance_mm(x, y) <= web).astype(float)
    image[x * x + y * y > R * R] = np.nan
    return {
        "image": image,
        "extent": (-R, R, -R, R),
        "port_centers_mm": model.port_centers_mm,
        "ring_radius_mm": model.ring_radius_mm,
        "web_mm": web,
        "area_mm2": model.area_mm2(web),
        "perimeter_mm": model.perimeter_mm(web),
        "web_limit_mm": model.web_limit_mm,
    }
