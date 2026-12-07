"""Size one fixed throat against peak chamber pressure over the requested burn.

In HyForge's regression model the flow/geometry history is independent of the
throat. At each state the throat needed at the pressure cap follows directly
from At = total_mass_flow * CEA_cstar(Pcap, O/F) / Pcap. This avoids an outer
loop of complete motor simulations and composes with oxidizer-flow search.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, replace
import math

import numpy as np
from scipy.optimize import minimize_scalar

import calculation as sim


AREA_MARGIN_FRACTION = 0.001
TIME_SAMPLES = 201
WEB_SAMPLES = 257
MAX_REFINED_PEAKS = 8


def _topology_webs(geometry):
    """Include sharp merger/contact states that a uniform grid can miss."""
    outer, core = geometry.radius_mm, geometry.core_radius_mm
    if geometry.kind == "multiport":
        centers = geometry.port_centers_mm
        distances = np.linalg.norm(centers[1:] - centers[0], axis=1)
        values = list(distances / 2.0 - core)
        values += [outer-geometry.ring_radius_mm-core, geometry.ring_radius_mm-core]
    elif geometry.kind == "finocyl":
        half_width = geometry.fin_half_width_mm
        endpoint = geometry.fin_tip_radius_mm-half_width
        angle = math.pi / geometry.count
        sine, cosine = math.sin(angle), math.cos(angle)
        values = [outer-geometry.fin_tip_radius_mm, outer-core]
        if 1-sine > 1e-12:
            values.append((core*sine-half_width)/(1-sine))
        denominator = 2*(core-half_width-endpoint*cosine)
        if abs(denominator) > 1e-12:
            values.append(-(core*core-half_width*half_width+endpoint*endpoint-2*endpoint*core*cosine)/denominator)
    else:
        values = []
    return [float(value) for value in values if math.isfinite(value) and value >= 0]


def _covers_request(frame, requested):
    tolerance = max(requested*1e-7, math.ulp(requested)*32)
    return (len(frame) >= 2 and frame.attrs.get("termination_reason") != "combustion_model_limit"
            and abs(float(frame.t_s.iloc[0])) <= tolerance
            and abs(float(frame.t_s.iloc[-1])-requested) <= tolerance)


def run_with_nozzle_sizing(cfg, progress=None, cancelled=None):
    """Return resolved config, normal result, eps_start, eps_avg, sizing report.

    Manual mode delegates unchanged to ``run_two_pass`` and returns report
    None. Pressure-limit mode requires a supported full requested burn and
    verifies the sized throat with the normal solver. The requested cap is a
    nominal-model constraint, with a 0.1% throat-area numerical allowance.
    """
    def check_cancel():
        sim._check_cancel(cancelled)

    check_cancel()
    if cfg.nozzle_mode == "manual":
        resolved = replace(cfg)
        frame, eps_start, eps_avg = sim.run_two_pass(resolved, progress=progress, cancelled=cancelled)
        return resolved, frame, eps_start, eps_avg, None
    if cfg.nozzle_mode != "pressure_limit":
        raise ValueError("nozzle_mode must be manual or pressure_limit.")

    # An unused manual throat entry cannot influence the automatic design.
    design_cfg = replace(cfg, throat_d_mm=12.0)
    sim.validate_config(design_cfg)
    cap = float(design_cfg.chamber_pressure_limit_bar)
    requested = float(design_cfg.burn_time_s)
    if progress:
        progress(0, 100, "Sizing throat from peak chamber pressure")
    geom = sim.build_geometry(design_cfg, cancelled=cancelled)
    # Deliberately independent of display/output dt.
    sampling_cfg = replace(design_cfg, dt_s=requested/(TIME_SAMPLES-1))
    times, time_webs, termination, dense_web = sim._geometry_history(sampling_cfg, geom, cancelled)
    tolerance = max(requested*1e-7, math.ulp(requested)*32)
    if abs(float(times[-1])-requested) > tolerance:
        raise sim.SimulationError(
            f"Automatic nozzle sizing cannot cover the requested {requested:g} s burn: "
            f"the grain burns out at {float(times[-1]):.6g} s. Shorten the duration or change the grain/flow."
        )
    final_web = float(time_webs[-1])
    if not math.isfinite(final_web) or final_web <= 0:
        raise sim.SimulationError("Automatic nozzle sizing requires a positive finite regression interval.")
    web_grid = np.unique(np.r_[time_webs, np.linspace(0., final_web, WEB_SAMPLES),
                               [web for web in _topology_webs(geom) if web <= final_web]])
    mdot_ox = design_cfg.mdot_ox_g_s*1e-3
    length = design_cfg.fuel_L_mm*1e-3
    states = {}
    refinements = []

    with sim._CEA_LOCK:
        cea = sim.make_cea(design_cfg)

        def required_area(web):
            check_cancel()
            web = float(np.clip(web, 0., final_web))
            if web in states:
                return states[web][0]
            port_area = geom.area_mm2(web)
            perimeter = geom.perimeter_mm(web)
            flux = mdot_ox/(port_area*1e-6)
            _, rdot = sim.compute_regression_rate(flux, design_cfg.fuel_reg_a_mm_s, design_cfg.fuel_reg_n,
                         True, design_cfg.fuel_reg_clamp_min_mm_s, design_cfg.fuel_reg_clamp_max_mm_s)
            mdot_fuel = design_cfg.fuel_rho_kg_m3*rdot*perimeter*1e-3*length
            if not math.isfinite(mdot_fuel) or mdot_fuel <= 1e-12:
                raise sim.SimulationError("Automatic nozzle sizing cannot resolve a zero-fuel-flow burnout tail over the requested interval.")
            mixture = mdot_ox/mdot_fuel
            sim._check_choked(cea, cap, mixture, design_cfg.pamb_bar)
            total = mdot_ox+mdot_fuel
            area = total*sim.cea_cstar(cea, cap, mixture)/(cap*1e5)
            if not math.isfinite(area) or area <= 0:
                raise sim.SimulationError("Automatic nozzle sizing produced a non-finite or non-positive throat area.")
            states[web] = (area, total, mixture)
            return area

        areas = []
        for index, web in enumerate(web_grid):
            areas.append(required_area(web))
            if progress and index % 16 == 0:
                progress(5+int(25*(index+1)/len(web_grid)), 100, "Sizing throat · evaluating the complete regression history")
        # Refine local maxima between adjacent sampled states. Explicit shape
        # contact/merger states above protect the non-smooth geometric peaks.
        peaks = [i for i in range(1, len(web_grid)-1)
                 if areas[i] >= areas[i-1] and areas[i] >= areas[i+1]
                 and (areas[i] > areas[i-1] or areas[i] > areas[i+1])]
        peaks.sort(key=lambda i: areas[i], reverse=True)
        for i in peaks[:MAX_REFINED_PEAKS]:
            check_cancel()
            lo, hi = float(web_grid[i-1]), float(web_grid[i+1])
            result = minimize_scalar(lambda web: -required_area(web), bounds=(lo, hi), method="bounded",
                                     options={"xatol": max(1e-10, final_web*1e-8), "maxiter":32})
            refinements.append({"web_min_mm":lo, "web_max_mm":hi, "success":bool(result.success),
                                "evaluations":int(result.nfev), "message":str(result.message)})
        peak_web, peak_state = max(states.items(), key=lambda item: item[1][0])
        required = float(peak_state[0])
        selected_area = required*(1+AREA_MARGIN_FRACTION)
        diameter = 2*math.sqrt(selected_area/math.pi)*1000
        if not math.isfinite(diameter) or diameter <= 0:
            raise sim.SimulationError("Automatic nozzle sizing produced an invalid throat diameter.")
        resolved = replace(design_cfg, throat_d_mm=diameter)
        # Verify the refined (possibly between-output-samples) limiting state.
        predicted_peak = sim.solve_pc_bar_from_mdot(cea, peak_state[1], selected_area, peak_state[2],
                            cap, resolved.pc_iters, resolved.pc_tolerance, cancelled)
        sim._check_choked(cea, predicted_peak, peak_state[2], resolved.pamb_bar)

    if progress:
        progress(35, 100, "Verifying sized throat over the full requested burn")

    def verification_progress(value, total, phase):
        check_cancel()
        if progress:
            progress(35+int(60*min(1., max(0., value/max(total, 1)))), 100, phase)

    frame, eps_start, eps_avg = sim.run_two_pass(resolved, progress=verification_progress, cancelled=cancelled)
    check_cancel()
    if not _covers_request(frame, requested):
        raise sim.SimulationError(
            "The pressure-limited throat cannot sustain a supported choked-nozzle state for the full requested burn. "
            "Increase the pressure limit, shorten the duration, or change the grain/oxidizer flow."
        )
    sampled_peak = float(frame.Pc_bar.max())
    verified_peak = max(sampled_peak, float(predicted_peak))
    if not math.isfinite(verified_peak) or verified_peak > cap:
        raise sim.SimulationError(
            f"Sized-nozzle verification exceeded the chamber-pressure limit: {verified_peak:.8g} > {cap:.8g} bar. "
            "The requested pressure-limited design was not accepted."
        )
    notes = ["Automatic throat sizing constrains the modeled peak chamber pressure over the full requested burn; throat area includes a 0.1% numerical allowance."]
    if len(peaks) > MAX_REFINED_PEAKS or any(not item["success"] for item in refinements):
        notes.append("Nozzle sizing retained the largest evaluated area; local refinement limits were reached. Review the reported samples and verification before increasing numerical precision.")
    report = {
        "method":"maximum mdot*cstar(Pcap,O/F)/Pcap over sampled and refined regression history",
        "requested_pressure_limit_bar":cap,
        "selected_throat_d_mm":diameter,
        "selected_throat_area_mm2":selected_area*1e6,
        "unmargined_required_throat_area_mm2":required*1e6,
        "area_margin_fraction":AREA_MARGIN_FRACTION,
        "limiting_regression_mm":float(peak_web),
        "predicted_peak_pressure_bar":float(predicted_peak),
        "verified_sampled_peak_pressure_bar":sampled_peak,
        "verified_peak_pressure_bar":verified_peak,
        "pressure_limit_satisfied":True,
        "requested_duration_s":requested,
        "simulated_duration_s":float(frame.t_s.iloc[-1]-frame.t_s.iloc[0]),
        "duration_coverage":float((frame.t_s.iloc[-1]-frame.t_s.iloc[0])/requested),
        "history_sample_count":int(len(web_grid)),
        "area_evaluation_count":len(states),
        "verification_sample_count":len(frame),
        "refinements":refinements,
        "warnings":notes,
    }
    frame.attrs["config"] = asdict(resolved)
    frame.attrs["nozzle_sizing"] = copy.deepcopy(report)
    frame.attrs["warnings"] = list(frame.attrs.get("warnings", []))+notes
    if progress:
        progress(100, 100, "Pressure-limited nozzle sizing complete")
    return resolved, frame, eps_start, eps_avg, report
