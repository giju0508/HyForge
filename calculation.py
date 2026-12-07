# calculation.py
from __future__ import annotations

import hashlib
import contextlib
import io
import math
import os
import tempfile
import re
import threading
from collections import OrderedDict
from time import perf_counter
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional, Dict, Tuple, Callable, Literal, List

import numpy as np
import pandas as pd
from matplotlib.figure import Figure


@contextlib.contextmanager
def _rocketcea_import_context():
    old_expanduser = os.path.expanduser
    candidates = [
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "HyForge",
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "HyForge",
        Path(tempfile.gettempdir()) / "HyForge",
    ]
    rocketcea_home = None
    for candidate in candidates:
        if " " in str(candidate):
            continue
        try:
            candidate.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        rocketcea_home = candidate
        break
    if rocketcea_home is None:
        rocketcea_home = Path.home()

    def expanduser(path: str) -> str:
        if path in {"~", "~/", "~\\"}:
            return str(rocketcea_home) + os.sep
        return old_expanduser(path)

    os.path.expanduser = expanduser
    try:
        yield
    finally:
        os.path.expanduser = old_expanduser


with contextlib.redirect_stdout(io.StringIO()), _rocketcea_import_context():
    from rocketcea.cea_obj import add_new_fuel
    from rocketcea.cea_obj_w_units import CEA_Obj

from propellant_data import FuelPreset, FUEL_PRESETS
from oxidizer_data import OXIDIZER_PRESETS, N2O_REFERENCE_PRESETS, get_oxidizer_reference, regression_applicability_warning
from geometry import build_geometry, validate_geometry, geometry_preview

G0 = 9.80665
ProgressCb = Callable[[int, int, str], None]
CoreType = Literal["single", "multiport", "finocyl"]
FuelKey = Literal["abs", "pla", "paraffin", "custom"]
MIN_RDOT_MM_S = 0.0
MAX_RDOT_MM_S = 5.0
MAX_OUTPUT_SAMPLES = 100_001
_CEA_LOCK = threading.RLock()
_CEA_OBJECTS: OrderedDict = OrderedDict()
_DEFINED_FUELS: set = set()
# Kept only for clients which used clear(); actual caches are per CEA object.
_CEA_CACHE: Dict[tuple, float] = {}


class SimulationError(ValueError):
    """A requested state is outside the supported combustion/nozzle model."""


class ModelDomainError(SimulationError):
    """The quasi-steady combustion state is outside the model domain."""


class SimulationCancelled(Exception):
    pass


def _check_cancel(cancelled=None):
    if cancelled is not None and cancelled():
        raise SimulationCancelled("Calculation cancelled.")


@dataclass
class SimConfig:
    mdot_ox_g_s: float
    fuel_od_mm: float
    fuel_L_mm: float
    core_type: CoreType
    core_d_mm: float
    throat_d_mm: float
    port_count: int = 1
    port_ring_radius_mm: Optional[float] = None
    fin_d_mm: float = 48.0
    fin_width_mm: float = 6.0
    fin_count: int = 8
    # Retained for old setup files; the new geometry is independent of pixel size.
    fin_pixel_size_mm: float = 0.10
    fin_profile_steps: int = 220
    nozzle_efficiency: float = 0.90
    burn_time_s: float = 5.0
    dt_s: float = 0.02
    pamb_bar: float = 1.01325
    fuel_key: FuelKey = "abs"
    fuel_formula: Optional[str] = None
    fuel_rho_kg_m3: Optional[float] = None
    fuel_reg_a_mm_s: Optional[float] = None
    fuel_reg_n: Optional[float] = None
    fuel_reg_clamp_min_mm_s: Optional[float] = MIN_RDOT_MM_S
    fuel_reg_clamp_max_mm_s: Optional[float] = MAX_RDOT_MM_S
    fuel_h_cal_per_mol: Optional[float] = None
    fuel_rho_g_cc: Optional[float] = None
    pc0_guess_bar: float = 20.0
    pc_iters: int = 80
    pc_tolerance: float = 1e-6
    eps_avg_mode: str = "time"
    oxidizer_flow_mode: str = "manual"
    oxidizer_flow_min_g_s: float = 10.0
    oxidizer_flow_max_g_s: float = 500.0
    nozzle_mode: str = "manual"
    chamber_pressure_limit_bar: float = 20.0
    oxidizer_key: str = "gox"
    n2o_reference: str = "liquid_nbp"

    def __post_init__(self):
        preset = FUEL_PRESETS.get(self.fuel_key, FUEL_PRESETS["abs"])
        for key in ("fuel_formula", "fuel_rho_kg_m3", "fuel_reg_a_mm_s", "fuel_reg_n",
                    "fuel_h_cal_per_mol"):
            if getattr(self, key) is None:
                setattr(self, key, getattr(preset, "formula" if key == "fuel_formula" else key))
        if self.fuel_rho_g_cc is None:
            self.fuel_rho_g_cc = float(self.fuel_rho_kg_m3) / 1000.0


def _positive(name, value, allow_zero=False):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a finite number.") from None
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        relation = ">= 0" if allow_zero else "> 0"
        raise ValueError(f"{name} must be finite and {relation}.")
    return number


def _finite(name, value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a finite number.") from None
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number.")
    return value


def _integer(name, value, minimum, maximum):
    v = _finite(name, value)
    if not v.is_integer() or not minimum <= v <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}.")


def validate_config(cfg: SimConfig) -> None:
    get_oxidizer_reference(cfg)
    if cfg.nozzle_mode not in {"manual", "pressure_limit"}:
        raise ValueError("nozzle_mode must be manual or pressure_limit.")
    if cfg.oxidizer_flow_mode not in {"manual", "auto"}:
        raise ValueError("oxidizer_flow_mode must be manual or auto.")
    if cfg.oxidizer_flow_mode == "auto":
        lower = _positive("oxidizer_flow_min_g_s", cfg.oxidizer_flow_min_g_s)
        upper = _positive("oxidizer_flow_max_g_s", cfg.oxidizer_flow_max_g_s)
        if lower >= upper:
            raise ValueError("oxidizer_flow_max_g_s must exceed oxidizer_flow_min_g_s.")
    for key in ("mdot_ox_g_s", "fuel_od_mm", "fuel_L_mm", "core_d_mm", "throat_d_mm",
                "burn_time_s", "dt_s", "pamb_bar", "fuel_rho_kg_m3", "fuel_rho_g_cc",
                "pc0_guess_bar"):
        _positive(key, getattr(cfg, key))
    if cfg.nozzle_mode == "pressure_limit":
        pressure_limit = _positive("chamber_pressure_limit_bar", cfg.chamber_pressure_limit_bar)
        if pressure_limit <= cfg.pamb_bar:
            raise ValueError("chamber_pressure_limit_bar must exceed pamb_bar.")
    sample_ratio = cfg.burn_time_s / cfg.dt_s
    if not math.isfinite(sample_ratio) or sample_ratio > MAX_OUTPUT_SAMPLES - 1:
        raise ValueError(f"dt_s creates more than {MAX_OUTPUT_SAMPLES:,} samples; increase dt.")
    if cfg.fuel_key not in (*FUEL_PRESETS, "custom"):
        raise ValueError("fuel_key is not a supported preset.")
    if not isinstance(cfg.fuel_formula, str) or not cfg.fuel_formula.strip():
        raise ValueError("fuel_formula must contain element/count pairs, e.g. C 3 H 4 O 2.")
    parts = cfg.fuel_formula.split()
    if len(parts) % 2 or len(parts) > 40:
        raise ValueError("fuel_formula must contain element/count pairs, e.g. C 3 H 4 O 2.")
    elements = set("H HE LI BE B C N O F NE NA MG AL SI P S CL AR K CA SC TI V CR MN FE CO NI CU ZN GA GE AS SE BR KR RB SR Y ZR NB MO TC RU RH PD AG CD IN SN SB TE I XE CS BA LA CE PR ND PM SM EU GD TB DY HO ER TM YB LU HF TA W RE OS IR PT AU HG TL PB BI PO AT RN FR RA AC TH PA U".split())
    for element, count in zip(parts[::2], parts[1::2]):
        if element.upper() not in elements or re.fullmatch(r"[A-Za-z]{1,2}", element) is None:
            raise ValueError(f"fuel_formula contains an invalid element: {element}.")
        _positive("fuel_formula atom count", count)
    _positive("fuel_reg_a_mm_s", cfg.fuel_reg_a_mm_s)
    _finite("fuel_reg_n", cfg.fuel_reg_n)
    _finite("fuel_h_cal_per_mol", cfg.fuel_h_cal_per_mol)
    if not math.isclose(cfg.fuel_rho_g_cc * 1000.0, cfg.fuel_rho_kg_m3, rel_tol=1e-6):
        raise ValueError("fuel_rho_g_cc must equal fuel_rho_kg_m3 / 1000.")
    for key in ("fuel_reg_clamp_min_mm_s", "fuel_reg_clamp_max_mm_s"):
        if getattr(cfg, key) is not None:
            _positive(key, getattr(cfg, key), allow_zero=True)
    low, high = cfg.fuel_reg_clamp_min_mm_s, cfg.fuel_reg_clamp_max_mm_s
    if high is not None and high <= 0:
        raise ValueError("fuel_reg_clamp_max_mm_s must be > 0 or unset.")
    if low is not None and high is not None and low > high:
        raise ValueError("fuel_reg_clamp_min_mm_s must not exceed the maximum clamp.")
    if not 0 < _finite("nozzle_efficiency", cfg.nozzle_efficiency) <= 1:
        raise ValueError("nozzle_efficiency must be in (0, 1].")
    _integer("pc_iters", cfg.pc_iters, 1, 1000)
    if not 1e-10 <= _positive("pc_tolerance", cfg.pc_tolerance) <= 1e-3:
        raise ValueError("pc_tolerance must be between 1e-10 and 1e-3.")
    if cfg.eps_avg_mode not in ("time", "thrust"):
        raise ValueError("eps_avg_mode must be time or thrust.")
    validate_geometry(cfg)
    grain_radius = cfg.fuel_od_mm * .0005
    grain_volume = math.pi * grain_radius * grain_radius * cfg.fuel_L_mm * .001
    _positive("Derived grain mass", grain_volume * cfg.fuel_rho_kg_m3)
    throat_radius = cfg.throat_d_mm * .0005
    _positive("Derived throat area", math.pi * throat_radius * throat_radius)


def _k(*vals):
    return tuple(float(v) if isinstance(v, (float, np.floating)) else v for v in vals)


def _cea_fuel_name(cfg):
    preset = FUEL_PRESETS.get(cfg.fuel_key)
    if (preset is not None and preset.cea_card_name and cfg.fuel_formula.strip() == preset.formula
            and cfg.fuel_h_cal_per_mol == preset.fuel_h_cal_per_mol
            and cfg.fuel_rho_g_cc == preset.fuel_rho_g_cc):
        return preset.cea_card_name
    sig = repr((cfg.fuel_formula.strip(), cfg.fuel_h_cal_per_mol, cfg.fuel_rho_g_cc))
    return "HYF" + hashlib.sha1(sig.encode()).hexdigest()[:14].upper()


def ensure_fuel_defined(fuel_name, formula, h_cal, rho_g_cc):
    signature = (fuel_name, formula, h_cal, rho_g_cc)
    if signature not in _DEFINED_FUELS:
        card = (f"fuel {fuel_name} {' '.join(formula.split())} wt%=100.0\n"
                f"h,cal={h_cal:.12g} t(k)=298.15 rho={rho_g_cc:.12g}\n")
        add_new_fuel(fuel_name, card)
        _DEFINED_FUELS.add(signature)


def make_cea(cfg):
    fuel_name = _cea_fuel_name(cfg)
    oxidizer = get_oxidizer_reference(cfg)
    key = (fuel_name, cfg.fuel_formula, cfg.fuel_h_cal_per_mol, cfg.fuel_rho_g_cc, oxidizer.cea_name)
    with _CEA_LOCK:
        if key in _CEA_OBJECTS:
            _CEA_OBJECTS.move_to_end(key)
            return _CEA_OBJECTS[key]
        ensure_fuel_defined(fuel_name, cfg.fuel_formula, cfg.fuel_h_cal_per_mol, cfg.fuel_rho_g_cc)
        cea = CEA_Obj(oxName=oxidizer.cea_name, fuelName=fuel_name, pressure_units="Bar",
                      cstar_units="m/s", temperature_units="K", sonic_velocity_units="m/s",
                      density_units="kg/m^3", specific_heat_units="kJ/kg-K")
        cea._hyforge_cache = {}
        _CEA_OBJECTS[key] = cea
        while len(_CEA_OBJECTS) > 8:
            _CEA_OBJECTS.popitem(last=False)
        return cea


def _cea_scalar(cea, kind, args, get_value, minimum=0.0):
    cache = getattr(cea, "_hyforge_cache", None)
    if cache is None:
        cache = cea._hyforge_cache = {}
    key = (kind,) + _k(*args)
    with _CEA_LOCK:
        if key in cache:
            return cache[key]
        try:
            with np.errstate(divide="raise", invalid="raise", over="raise"):
                val = float(get_value())
        except Exception as error:
            raise ModelDomainError(f"CEA {kind} failed: {error}") from error
        if not math.isfinite(val) or val <= minimum:
            raise ModelDomainError(f"CEA returned invalid {kind}={val}; check mixture and operating conditions.")
        if len(cache) >= 100_000:
            cache.clear()
        cache[key] = val
        return val


def cea_cstar(cea, pc_bar, MR):
    return _cea_scalar(cea, "cstar", (pc_bar, MR), lambda: cea.get_Cstar(Pc=pc_bar, MR=MR))


def cea_pc_over_pe(cea, pc_bar, MR, eps):
    return _cea_scalar(cea, "Pc/Pe", (pc_bar, MR, eps),
                       lambda: cea.get_PcOvPe(Pc=pc_bar, MR=MR, eps=eps), minimum=1.0)


def cea_cf_ambient(cea, pc_bar, MR, eps, pamb_bar):
    def value():
        result = cea.get_PambCf(Pamb=pamb_bar, Pc=pc_bar, MR=MR, eps=eps)
        return result[1] if isinstance(result, (tuple, list)) else result
    return _cea_scalar(cea, "ambient Cf", (pc_bar, MR, eps, pamb_bar), value)


def _check_choked(cea, pc_bar, MR, pamb_bar):
    if not math.isfinite(pc_bar) or pc_bar <= pamb_bar:
        raise ModelDomainError(f"Pc={pc_bar:.5g} bar is not above ambient {pamb_bar:.5g} bar. "
                              "The choked-nozzle model does not apply; check flow and throat size.")
    ratio = _cea_scalar(cea, "throat Pc/Pt", (pc_bar, MR),
                        lambda: cea.get_Throat_PcOvPe(Pc=pc_bar, MR=MR), minimum=1.0)
    if pc_bar / pamb_bar <= ratio * (1.0 + 1e-7):
        raise ModelDomainError(f"Pc/Pamb={pc_bar/pamb_bar:.4g} is below the choked-flow limit {ratio:.4g}.")


def eps_match_pe_pamb(cea, pc_bar, MR, pamb_bar):
    _check_choked(cea, pc_bar, MR, pamb_bar)
    def value():
        result = cea.get_eps_at_PcOvPe(Pc=pc_bar, MR=MR, PcOvPe=pc_bar / pamb_bar)
        return result[0] if isinstance(result, tuple) else result
    eps = _cea_scalar(cea, "matched expansion ratio", (pc_bar, MR, pamb_bar), value)
    if eps < 1.0 - 1e-8:
        raise ModelDomainError("CEA matched expansion ratio must be >= 1.")
    return max(eps, 1.0)


def compute_regression_rate(gox_kg_m2_s, regression_A, regression_n, clamp=True,
                            clamp_min_mm_s=MIN_RDOT_MM_S, clamp_max_mm_s=MAX_RDOT_MM_S):
    a = _positive("Regression A", regression_A, allow_zero=True)
    n = _finite("Regression n", regression_n)
    gox = _positive("Gox", gox_kg_m2_s, allow_zero=True)
    lo, hi = clamp_min_mm_s, clamp_max_mm_s
    if lo is not None:
        lo = _positive("Regression minimum clamp", lo, allow_zero=True)
    if hi is not None:
        hi = _positive("Regression maximum clamp", hi, allow_zero=True)
    if lo is not None and hi is not None and lo > hi:
        raise ValueError("Regression minimum clamp exceeds maximum clamp.")
    if gox == 0:
        return 0.0, 0.0
    try:
        rdot = a * gox ** n
    except OverflowError:
        raise ValueError("Regression rate overflow; check coefficients and flux.") from None
    if not math.isfinite(rdot):
        raise ValueError("Regression rate must be finite.")
    if clamp:
        if lo is not None:
            rdot = max(rdot, lo)
        if hi is not None:
            rdot = min(rdot, hi)
    return rdot, rdot * 1e-3


def regression_rdot_from_flux(Gox_kg_m2_s, a_mm_s, n, clamp_min_mm_s, clamp_max_mm_s):
    return compute_regression_rate(Gox_kg_m2_s, a_mm_s, n, True, clamp_min_mm_s, clamp_max_mm_s)[1]


def solve_pc_bar_from_mdot(cea, mdot_total_kg_s, At_m2, MR, pc_init_bar, iters,
                           tolerance=1e-6, cancelled=None):
    _positive("Total mass flow", mdot_total_kg_s)
    _positive("Throat area", At_m2)
    _positive("O/F", MR)
    pc = _positive("Initial chamber pressure", pc_init_bar)
    _integer("Pressure iterations", iters, 1, 1000)
    for _ in range(int(iters)):
        _check_cancel(cancelled)
        target = mdot_total_kg_s * cea_cstar(cea, pc, MR) / At_m2 / 1e5
        residual = abs(target - pc) / max(target, pc)
        if residual <= tolerance:
            return pc
        # c* depends only weakly on pressure; undamped Picard is substantially faster.
        pc = target
    raise SimulationError(f"Chamber pressure did not converge in {iters} iterations "
                          f"(relative residual {residual:.3g}). Increase Pc iterations.")


def _sample_times(end_time, dt):
    times = np.arange(int(math.floor(end_time / dt)) + 1, dtype=float) * dt
    if len(times) == 0:
        times = np.array([0.0])
    if len(times) == 1 and end_time > 0:
        return np.array([0., end_time])
    if end_time - times[-1] > max(1e-12, end_time * 1e-12):
        times = np.append(times, end_time)
    else:
        times[-1] = end_time
    return times


def _geometry_history(cfg, geom, cancelled=None):
    from scipy.integrate import solve_ivp
    def rhs(_t, web):
        _check_cancel(cancelled)
        area = geom.area_mm2(float(np.clip(web[0], 0.0, geom.web_limit_mm)))
        gox = cfg.mdot_ox_g_s * 1e3 / area
        rdot, _ = compute_regression_rate(gox, cfg.fuel_reg_a_mm_s, cfg.fuel_reg_n,
                     True, cfg.fuel_reg_clamp_min_mm_s, cfg.fuel_reg_clamp_max_mm_s)
        if rdot <= 0:
            raise SimulationError("Regression rate is zero; this model requires an actively burning grain.")
        return [rdot]
    def burnout(_t, web):
        return geom.web_limit_mm - web[0]
    burnout.terminal = True
    burnout.direction = -1
    sol = solve_ivp(rhs, (0.0, cfg.burn_time_s), [0.0], events=burnout, dense_output=True,
                    rtol=2e-8, atol=1e-10, max_step=max(cfg.burn_time_s / 40, 1e-6))
    if not sol.success:
        raise SimulationError(f"Regression integration failed: {sol.message}")
    ended = bool(len(sol.t_events[0]))
    end_time = float(sol.t_events[0][0]) if ended else cfg.burn_time_s
    # dt is an upper bound. A minimum performance grid prevents severe impulse
    # and expansion-ratio integration errors for dt larger than the burn.
    times = _sample_times(end_time, min(cfg.dt_s, end_time / 200.0))
    webs = np.clip(sol.sol(times)[0], 0, geom.web_limit_mm)
    if ended:
        webs[-1] = geom.web_limit_mm
    return times, webs, "fuel_burnout" if ended else "duration_reached", sol.sol


def _combustion_history(cea, cfg, progress=None, cancelled=None):
    _check_cancel(cancelled)
    if progress:
        progress(0, 100, "Preparing geometry")
    try:
        geom = build_geometry(cfg, cancelled=cancelled)
    except Exception:
        _check_cancel(cancelled)
        raise
    times, webs, termination, dense_web = _geometry_history(cfg, geom, cancelled)
    length = cfg.fuel_L_mm * 1e-3
    area_throat = math.pi * (cfg.throat_d_mm * 0.0005) ** 2
    mdot_ox = cfg.mdot_ox_g_s * 1e-3
    pc_guess = cfg.pc0_guess_bar
    rows, eps_opt, domain_warnings = [], [], []
    stride = max(1, len(times) // 150)

    def state(t, web, guess):
        _check_cancel(cancelled)
        area = geom.area_mm2(float(web))
        perimeter = geom.perimeter_mm(float(web))
        gox = mdot_ox / (area * 1e-6)
        rdot, rdot_si = compute_regression_rate(gox, cfg.fuel_reg_a_mm_s, cfg.fuel_reg_n,
                            True, cfg.fuel_reg_clamp_min_mm_s, cfg.fuel_reg_clamp_max_mm_s)
        burn_area = perimeter * 1e-3 * length
        mdot_f = cfg.fuel_rho_kg_m3 * rdot_si * burn_area
        if mdot_f <= 1e-12:
            raise ModelDomainError("Fuel flow vanishes; finite-mixture CEA cannot describe the burnout tail.")
        mr = mdot_ox / mdot_f
        pc = solve_pc_bar_from_mdot(cea, mdot_ox + mdot_f, area_throat, mr,
                                    guess, cfg.pc_iters, cfg.pc_tolerance, cancelled)
        eps = eps_match_pe_pamb(cea, pc, mr, cfg.pamb_bar)
        cstar = cea_cstar(cea, pc, mr)
        equivalent_d = 2 * math.sqrt(area / math.pi)
        row = dict(t_s=float(t), Pc_bar=pc, MR_OF=mr, mdot_ox_g_s=cfg.mdot_ox_g_s,
             mdot_f_g_s=mdot_f*1000, mdot_total_g_s=(mdot_ox+mdot_f)*1000,
             Gox_kg_m2_s=gox, rdot_mm_s=rdot, port_area_mm2=area,
             port_d_each_mm=(cfg.core_d_mm + 2*web) if cfg.core_type == "single" else equivalent_d,
             equivalent_port_d_mm=equivalent_d, burn_perimeter_mm=perimeter,
             burn_area_m2=burn_area, web_burn_mm=float(web),
             web_remain_mm=max(geom.web_limit_mm-web, 0.0), cstar_m_s=cstar,
             port_count=cfg.port_count if cfg.core_type == "multiport" else 1)
        return row, eps

    for i, (t, web) in enumerate(zip(times, webs)):
        try:
            row, eps = state(t, web, pc_guess)
        except ModelDomainError as exc:
            if not rows:
                raise SimulationError(f"At t={t:.6g} s: {exc}") from exc
            # Locate the last supported state without inventing thrust, mixture
            # ratio or chamber pressure at a fully depleted / unchoked state.
            lo, hi = rows[-1]["t_s"], float(t)
            best = None
            for _ in range(28):
                if hi-lo <= max(1e-10, abs(t)*1e-9):
                    break
                mid = (lo+hi)*.5
                mid_web = float(np.clip(dense_web(mid)[0], 0., geom.web_limit_mm))
                try:
                    candidate = state(mid, mid_web, pc_guess)
                except ModelDomainError:
                    hi = mid
                else:
                    lo, best = mid, candidate
            if best is not None and best[0]["t_s"] > rows[-1]["t_s"]:
                rows.append(best[0]); eps_opt.append(best[1])
            if len(rows) < 2:
                raise SimulationError(f"No supported combustion interval: {exc}") from exc
            termination = "combustion_model_limit"
            domain_warnings.append(f"Partial result: combustion model limit at {lo:.6g} s. {exc} "
                                   "Remaining propellant and later thrust are not simulated.")
            break
        except SimulationError as exc:
            raise SimulationError(f"At t={t:.6g} s: {exc}") from exc
        rows.append(row); eps_opt.append(eps)
        pc_guess = row["Pc_bar"]
        if progress and i % stride == 0:
            progress(5 + int(65*i/max(len(times)-1, 1)), 100, "Combustion and matched nozzle")
    df = pd.DataFrame(rows)
    df.attrs.update(termination_reason=termination, geometry=dict(getattr(geom, "metadata", {})),
                    domain_warnings=domain_warnings,
                    initial_fuel_mass_kg=(geom.grain_area_mm2 - geom.initial_port_area_mm2)*1e-6*length*cfg.fuel_rho_kg_m3)
    return df, np.array(eps_opt), area_throat


def _apply_nozzle(cea, cfg, df, eps, area_throat, cancelled=None):
    force, isps, pes, cfs = [], [], [], []
    cutoff = None
    for i, row in enumerate(df.itertuples(index=False)):
        _check_cancel(cancelled)
        try:
            cf = cea_cf_ambient(cea, row.Pc_bar, row.MR_OF, eps, cfg.pamb_bar)
            ratio = cea_pc_over_pe(cea, row.Pc_bar, row.MR_OF, eps)
        except ModelDomainError as exc:
            if i < 2:
                raise SimulationError(f"At t={row.t_s:.6g} s, fixed nozzle: {exc}") from exc
            cutoff = (i, str(exc))
            break
        f = cfg.nozzle_efficiency * cf * row.Pc_bar * 1e5 * area_throat
        force.append(f)
        isps.append(f / (row.mdot_total_g_s * 1e-3 * G0))
        pes.append(row.Pc_bar / ratio)
        cfs.append(cf)
    df = df.iloc[:len(force)].copy()
    if cutoff is not None:
        df.attrs["termination_reason"] = "combustion_model_limit"
        df.attrs["domain_warnings"] = [
            f"Partial result: fixed-nozzle CEA limit after t={df.t_s.iloc[-1]:.6g} s. {cutoff[1]} "
            "Remaining propellant and later thrust are not simulated."]
    df["F_N"] = force
    df["Isp_s"] = isps
    df["Pe_bar"] = pes
    df["eps_AeAt"] = eps
    df["Cf_amb"] = cfs
    df["Cf_eff"] = np.asarray(cfs) * cfg.nozzle_efficiency
    if not np.isfinite(df.select_dtypes(include=[np.number]).to_numpy()).all():
        raise SimulationError("Simulation produced a non-finite output.")
    return df


def _warnings(cfg, df):
    notes = list(df.attrs.get("domain_warnings", []))
    oxidizer = get_oxidizer_reference(cfg)
    applicability = regression_applicability_warning(cfg)
    if applicability:
        notes.append(applicability)
    if cfg.oxidizer_key == "n2o":
        notes.append(oxidizer.reference_note)
    preset = FUEL_PRESETS.get(cfg.fuel_key)
    if preset:
        overridden = [field for field in ("fuel_rho_kg_m3", "fuel_reg_a_mm_s", "fuel_reg_n", "fuel_h_cal_per_mol")
                      if getattr(cfg, field) != getattr(preset, field)]
        if cfg.fuel_formula.strip() != preset.formula:
            overridden.append("fuel_formula")
        if overridden:
            notes.append("Preset values were overridden (" + ", ".join(overridden) +
                         "); literature provenance applies to the original preset, not these overrides.")
        if preset.warning_note:
            notes.append(preset.warning_note)
        for attr, column, label in (("gox", "Gox_kg_m2_s", "Gox"), ("of", "MR_OF", "O/F")):
            low = getattr(preset, "valid_"+attr+"_min"+("_kg_m2_s" if attr=="gox" else ""))
            high = getattr(preset, "valid_"+attr+"_max"+("_kg_m2_s" if attr=="gox" else ""))
            values = df[column].to_numpy()
            if (low is not None and values.min() < low) or (high is not None and values.max() > high):
                notes.append(f"{label} range {values.min():.3g}–{values.max():.3g} is outside the "
                             f"preset reference range {low}–{high}; regression is extrapolated.")
    else:
        notes.append("Custom fuel properties and regression coefficients are user supplied and not independently validated.")
    rdot = df.rdot_mm_s.to_numpy()
    for bound, label in ((cfg.fuel_reg_clamp_min_mm_s, "minimum"), (cfg.fuel_reg_clamp_max_mm_s, "maximum")):
        if bound is not None and np.any(np.isclose(rdot, bound, rtol=1e-8, atol=1e-10)):
            notes.append(f"Regression rate reached the {label} clamp ({bound:g} mm/s).")
    if cfg.core_type != "single":
        notes.append("Uniform normal regression is assumed; local flux maldistribution, sliver detachment and grain mechanics are not modeled.")
    return notes


def run_two_pass(cfg, progress=None, cancelled=None):
    """One combustion solve plus a fixed-nozzle postpass (Pc is independent of Ae/At)."""
    start = perf_counter()
    validate_config(cfg)
    with _CEA_LOCK:
        _check_cancel(cancelled)
        cea = make_cea(cfg)
        df, eps_opt, at = _combustion_history(cea, cfg, progress, cancelled)
        eps_start = float(eps_opt[0])
        if progress:
            progress(75, 100, "Fixed-nozzle performance")
        # A nozzle-domain cutoff changes the design interval. Re-average over
        # the supported interval and verify the fixed nozzle again.
        for attempt in range(8):
            t = df.t_s.to_numpy()
            if len(t) < 2 or t[-1] <= t[0]:
                raise SimulationError("No positive supported simulation interval.")
            if cfg.eps_avg_mode == "thrust":
                initial = _apply_nozzle(cea, cfg, df, eps_start, area_throat=at, cancelled=cancelled)
                if len(initial) < len(df):
                    df = initial
                    eps_opt = eps_opt[:len(df)]
                    t = df.t_s.to_numpy()
                weight = initial.F_N.to_numpy()
                denom = float(np.trapezoid(weight, t))
                eps_avg = float(np.trapezoid(eps_opt * weight, t) / denom)
            else:
                eps_avg = float(np.trapezoid(eps_opt, t) / (t[-1] - t[0]))
            if not math.isfinite(eps_avg) or eps_avg < 1:
                raise SimulationError("The averaged nozzle expansion ratio is invalid.")
            final = _apply_nozzle(cea, cfg, df, eps_avg, at, cancelled)
            if len(final) == len(df):
                df = final
                break
            df = final
            eps_opt = eps_opt[:len(df)]
        else:
            raise SimulationError("Nozzle model cutoff did not stabilize; shorten the requested duration.")
        masses = mass_profiles(df, cfg)
        df["fuel_used_kg"] = masses["fuel_used_kg"]
        df["fuel_remaining_kg"] = masses["fuel_remaining_kg"]
        df["oxidizer_used_kg"] = masses["ox_used_kg"]
        df["propellant_used_kg"] = masses["prop_used_kg"]
        oxidizer = get_oxidizer_reference(cfg)
        df.attrs.update(warnings=_warnings(cfg, df), config=asdict(cfg), oxidizer=oxidizer.display_name,
                        oxidizer_key=cfg.oxidizer_key, oxidizer_cea_name=oxidizer.cea_name,
                        oxidizer_state=oxidizer.state, oxidizer_reference=asdict(oxidizer),
                        oxidizer_temperature_K=oxidizer.temperature_K, fuel_temperature_K=298.15,
                        elapsed_s=perf_counter()-start)
    if progress:
        progress(100, 100, "Simulation complete")
    return df, eps_start, eps_avg


def simulate_hybrid(cea, cfg, eps_fixed=None, progress=None, phase="Run", step_offset=0,
                    step_total=100, progress_stride=1, finocyl_profile=None, cancelled=None):
    """Compatibility entry point for direct single-pass users."""
    validate_config(cfg)
    with _CEA_LOCK:
        df, eps_opt, at = _combustion_history(cea, cfg, progress, cancelled)
        eps = float(eps_fixed) if eps_fixed is not None else float(eps_opt[0])
        if not math.isfinite(eps) or eps < 1:
            raise ValueError("Nozzle expansion ratio must be finite and >= 1.")
        return _apply_nozzle(cea, cfg, df, eps, at, cancelled)


def find_cea_opt_of_for_pc(cfg, pc_bar, eps, mr_min=0.3, mr_max=20.0, cancelled=None):
    from scipy.optimize import minimize_scalar
    _positive("Pc", pc_bar)
    _positive("Expansion ratio", eps)
    if not 0 < mr_min < mr_max:
        raise ValueError("The O/F search interval must be positive and increasing.")
    with _CEA_LOCK:
        cea = make_cea(cfg)
        def isp(mr):
            _check_cancel(cancelled)
            _check_choked(cea, pc_bar, mr, cfg.pamb_bar)
            return cea_cstar(cea, pc_bar, mr) * cea_cf_ambient(cea, pc_bar, mr, eps, cfg.pamb_bar) / G0
        grid = np.linspace(mr_min, mr_max, 65)
        values = []
        for mr in grid:
            try:
                values.append(isp(float(mr)))
            except SimulationError:
                values.append(-np.inf)
        if not np.isfinite(values).any():
            raise SimulationError("No valid CEA state in the O/F search interval.")
        idx = int(np.argmax(values))
        lo, hi = grid[max(idx-1, 0)], grid[min(idx+1, len(grid)-1)]
        def loss(mr):
            try:
                return -isp(mr)
            except SimulationError:
                return float("inf")
        result = minimize_scalar(loss, bounds=(lo, hi), method="bounded", options={"xatol":1e-4})
        return float(result.x) if result.success and -result.fun >= values[idx] else float(grid[idx])


def _cumulative_mass_kg(t_s, mdot_g_s):
    t, mdot = np.asarray(t_s, float), np.asarray(mdot_g_s, float) * 1e-3
    if t.shape != mdot.shape or not np.isfinite(t).all() or not np.isfinite(mdot).all():
        raise ValueError("Time and mass-flow arrays must be finite and have equal shape.")
    if np.any(np.diff(t) < 0):
        raise ValueError("Sample times must not decrease.")
    return np.r_[0., np.cumsum(np.diff(t) * (mdot[:-1]+mdot[1:]) * .5)] if t.size else np.array([])


def mass_profiles(df, cfg):
    t = df.t_s.to_numpy(float)
    area = df.port_area_mm2.to_numpy(float)
    grain_area = math.pi * (cfg.fuel_od_mm * .5)**2
    factor = cfg.fuel_L_mm * 1e-9 * cfg.fuel_rho_kg_m3
    initial = (grain_area - area[0]) * factor
    used = (area - area[0]) * factor
    remaining = (grain_area - area) * factor
    tolerance = max(initial * 1e-8, 1e-10)
    if initial <= 0 or used.min() < -tolerance or remaining.min() < -tolerance or np.any(np.diff(used) < -tolerance):
        raise SimulationError("Geometry violates fuel mass conservation.")
    remaining = np.maximum(remaining, 0.)  # only roundoff after explicit conservation check
    ox = (t-t[0]) * cfg.mdot_ox_g_s * 1e-3
    return dict(fuel_used_kg=used, ox_used_kg=ox, prop_used_kg=used+ox,
                fuel_remaining_kg=remaining, fuel_initial_kg=float(initial))


def summarize_metrics(df, cfg, eps_avg):
    if df.empty:
        raise ValueError("No simulation data to summarize.")
    t = df.t_s.to_numpy(float)
    duration = float(t[-1] - t[0])
    def mean(key):
        v = df[key].to_numpy(float)
        return float(np.trapezoid(v, t) / duration) if duration > 0 else float(v[0])
    masses = mass_profiles(df, cfg)
    fuel = float(masses["fuel_used_kg"][-1])
    ox = float(masses["ox_used_kg"][-1])
    prop = fuel + ox
    initial = masses["fuel_initial_kg"]
    impulse = float(np.trapezoid(df.F_N.to_numpy(), t))
    out = dict(t_end_s=float(t[-1]), F_mean_N=mean("F_N"), F_peak_N=float(df.F_N.max()),
        Pc_mean_bar=mean("Pc_bar"), Pc_peak_bar=float(df.Pc_bar.max()), Isp_mean_s=mean("Isp_s"),
        OF_mean=mean("MR_OF"), OF_min=float(df.MR_OF.min()), OF_max=float(df.MR_OF.max()),
        eps_avg=float(eps_avg), cstar_mean_m_s=mean("cstar_m_s"),
        mdot_ox_g_s=float(cfg.mdot_ox_g_s), throat_d_mm=float(cfg.throat_d_mm),
        nozzle_exit_d_mm=float(cfg.throat_d_mm*math.sqrt(eps_avg)),
        rdot_min_mm_s=float(df.rdot_mm_s.min()), rdot_max_mm_s=float(df.rdot_mm_s.max()),
        mdot_f_mean_g_s=fuel*1000/duration if duration else mean("mdot_f_g_s"),
        mdot_total_mean_g_s=prop*1000/duration if duration else mean("mdot_total_g_s"),
        fuel_mass_used_kg=fuel, fuel_mass_initial_kg=initial, fuel_mass_used_ratio=fuel/initial,
        oxidizer_mass_kg=ox, propellant_mass_kg=prop, web_burn_end_mm=float(df.web_burn_mm.iloc[-1]),
        web_rem_end_mm=float(df.web_remain_mm.iloc[-1]), port_d_end_mm=float(df.port_d_each_mm.iloc[-1]),
        port_area_end_mm2=float(df.port_area_mm2.iloc[-1]), port_count=int(df.port_count.iloc[-1]),
        noz_eff=cfg.nozzle_efficiency, total_impulse_Ns=impulse,
        effective_isp_s=impulse/(prop*G0) if prop else 0.0,
        warnings=df.attrs.get("warnings", []), termination_reason=df.attrs.get("termination_reason", "duration_reached"))
    return out


def build_figures(df, cfg=None, _eps_avg_unused=0., of_opt_line=None, of_opt_note=None):
    """Standalone figures for exports; legends are inside axes and survive resizing."""
    figs = {}
    definitions = {
        "thrust": ("Thrust", "Thrust [N]", [("F_N", "Thrust", "#0F766E")]),
        "pc": ("Chamber pressure", "Pressure [bar absolute]", [("Pc_bar", "Chamber", "#2563EB"), ("Pe_bar", "Exit", "#94A3B8")]),
        "isp": ("Specific impulse", "Isp [s]", [("Isp_s", "Isp", "#0F766E")]),
        "of": ("Mixture ratio", "O/F [kg/kg]", [("MR_OF", "O/F", "#7C3AED")]),
        "web_port": ("Grain regression", "Distance [mm]", [("web_remain_mm", "Regression distance to burnout", "#334155"), ("port_d_each_mm", "Equivalent port diameter" if cfg and cfg.core_type != "single" else "Port diameter", "#D97706")]),
        "port_area": ("Port flow area", "Area [mm²]", [("port_area_mm2", "Total port area", "#0891B2")]),
    }
    for key, (title, ylabel, series) in definitions.items():
        fig = Figure(figsize=(7.2, 4.5), dpi=100, layout="constrained", facecolor="white")
        ax = fig.add_subplot(111)
        for col, label, color in series:
            ax.plot(df.t_s, df[col], label=label, color=color, linewidth=1.8)
        if key == "of" and of_opt_line is not None and math.isfinite(of_opt_line):
            ax.axhline(of_opt_line, linestyle="--", color="#DC2626", label=of_opt_note or f"CEA optimum {of_opt_line:.3f}")
        ax.set(title=title, xlabel="Time [s]", ylabel=ylabel)
        ax.set_ylim(bottom=0)
        ax.grid(alpha=.18)
        ax.legend(loc="best", fontsize=8, framealpha=.9)
        figs[key] = fig
    fig = Figure(figsize=(7.2, 4.5), dpi=100, layout="constrained", facecolor="white")
    ax = fig.add_subplot(111)
    if cfg is not None:
        masses = mass_profiles(df, cfg)
        ax.plot(df.t_s, masses["fuel_used_kg"]*1000, label="Fuel consumed", color="#0F766E")
        ax.plot(df.t_s, masses["fuel_remaining_kg"]*1000, label="Fuel remaining", color="#2563EB")
        ax.axhline(masses["fuel_initial_kg"]*1000, linestyle="--", label="Initial fuel", color="#94A3B8")
    else:
        ax.plot(df.t_s, _cumulative_mass_kg(df.t_s, df.mdot_f_g_s)*1000, label="Integrated fuel flow")
    ax.set(title="Fuel mass balance", xlabel="Time [s]", ylabel="Mass [g]")
    ax.set_ylim(bottom=0)
    ax.grid(alpha=.18)
    ax.legend(loc="best", fontsize=8)
    figs["result"] = fig
    return figs
