"""Bounded, full-simulation optimization of a constant oxidizer mass flow.

Each candidate uses the normal solver and its requested burn interval. A
partial result or early burnout is not eligible to win by shortening that
interval. The selected result is an already evaluated, full-precision run.
"""
from __future__ import annotations

from collections import Counter
import copy
from dataclasses import asdict, replace
import math

import numpy as np
from scipy.optimize import minimize_scalar

import calculation as sim
from nozzle_sizing import run_with_nozzle_sizing


MAX_EVALUATIONS = 35
COARSE_POINTS = 13


def _bound(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite and positive.")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite and positive.") from exc
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"{name} must be finite and positive.")
    return result


def optimize_oxidizer_flow(cfg, min_flow_g_s, max_flow_g_s, progress=None, cancelled=None):
    """Return ``(resolved_cfg, df, eps_start, eps_avg, report)``.

    Search uses a logarithmic coarse grid and at most two local bounded
    refinements, with a hard budget of 35 normal solver evaluations. The input
    configuration is never mutated. Only ``SimulationError`` makes a solver
    candidate infeasible; cancellation and unexpected failures propagate.
    """
    lower = _bound(min_flow_g_s, "Minimum oxidizer flow")
    upper = _bound(max_flow_g_s, "Maximum oxidizer flow")
    if lower >= upper:
        raise ValueError("Minimum oxidizer flow must be smaller than maximum oxidizer flow.")
    log_lower, log_upper = math.log(lower), math.log(upper)
    if log_lower == log_upper:
        raise ValueError("Oxidizer flow bounds must span a numerically distinguishable interval.")

    def check_cancel():
        if cancelled is not None and cancelled():
            raise sim.SimulationCancelled("Oxidizer flow optimization cancelled.")

    check_cancel()
    search_cfg = replace(cfg, oxidizer_flow_mode="auto", oxidizer_flow_min_g_s=lower, oxidizer_flow_max_g_s=upper)
    # Validate the design independently of a hidden/stale manual-flow field.
    validation_cfg = replace(search_cfg, mdot_ox_g_s=math.exp((log_lower + log_upper) / 2))
    if validation_cfg.nozzle_mode == "pressure_limit":
        validation_cfg = replace(validation_cfg, throat_d_mm=12.0)
    sim.validate_config(validation_cfg)
    oxidizer = sim.get_oxidizer_reference(search_cfg)
    requested = float(cfg.burn_time_s)
    time_tolerance = max(requested * 1e-7, math.ulp(requested) * 32)
    evaluations = []
    cache = {}
    best = None

    def evaluate(log_flow):
        nonlocal best
        check_cancel()
        if log_flow <= log_lower:
            flow = lower
        elif log_flow >= log_upper:
            flow = upper
        else:
            flow = min(upper, max(lower, math.exp(float(log_flow))))
        if flow in cache:
            return cache[flow]
        if len(evaluations) >= MAX_EVALUATIONS:
            return -math.inf
        index = len(evaluations)
        candidate = replace(search_cfg, mdot_ox_g_s=flow)
        entry = {"flow_g_s": flow, "feasible": False, "effective_isp_s": None}

        def candidate_progress(value, total, phase):
            check_cancel()
            if progress:
                fraction = min(1., max(0., value / max(total, 1)))
                progress(int(95 * (index + fraction) / MAX_EVALUATIONS), 100,
                         f"Optimizing {oxidizer.display_name} · {index + 1}/{MAX_EVALUATIONS} · {flow:.5g} g/s · {phase}")

        candidate_progress(0, 100, "Evaluating full burn")
        score = -math.inf
        try:
            candidate, frame, eps_start, eps_avg, sizing = run_with_nozzle_sizing(
                candidate, progress=candidate_progress, cancelled=cancelled)
            check_cancel()
            entry["throat_d_mm"] = float(candidate.throat_d_mm)
            if sizing is not None:
                entry["verified_peak_pressure_bar"] = float(sizing["verified_peak_pressure_bar"])
            termination = str(frame.attrs.get("termination_reason", "duration_reached"))
            entry["termination_reason"] = termination
            if termination == "combustion_model_limit":
                entry["reason"] = "Partial combustion-model result does not cover a valid full burn."
            elif len(frame) < 2:
                entry["reason"] = "Simulation has no positive sampled time interval."
            else:
                first, last = float(frame.t_s.iloc[0]), float(frame.t_s.iloc[-1])
                coverage = (last - first) / requested
                entry.update(simulated_duration_s=last-first if math.isfinite(last-first) else None,
                             duration_coverage=coverage if math.isfinite(coverage) else None)
                if (not math.isfinite(coverage) or abs(first) > time_tolerance
                        or abs(last - requested) > time_tolerance):
                    entry["reason"] = "Simulation ends before or outside the requested burn interval (including early fuel burnout)."
                else:
                    metrics = sim.summarize_metrics(frame, candidate, eps_avg)
                    value = float(metrics["effective_isp_s"])
                    summary_values = (value, float(metrics["OF_min"]), float(metrics["OF_mean"]),
                                      float(metrics["OF_max"]), float(eps_start), float(eps_avg))
                    if not all(math.isfinite(item) and item > 0 for item in summary_values):
                        entry["reason"] = "Full-burn effective specific impulse or required summary values are not finite and positive."
                    else:
                        score = value
                        entry.update(feasible=True, effective_isp_s=value)
                        if best is None or value > best["score"]:
                            best = dict(score=value, cfg=candidate, dataframe=frame, eps_start=float(eps_start),
                                        eps_avg=float(eps_avg), metrics=metrics, coverage=coverage,
                                        simulated_duration_s=last-first, termination_reason=termination)
        except sim.SimulationError as error:
            entry["reason"] = str(error)
        # Cancellation and programming errors intentionally do not become
        # ordinary infeasible candidates or a misleading completed search.
        evaluations.append(entry)
        cache[flow] = score
        candidate_progress(100, 100, "Candidate evaluated")
        return score

    grid = np.linspace(log_lower, log_upper, COARSE_POINTS)
    for point in grid:
        evaluate(float(point))
    try:
        initial_flow = float(cfg.mdot_ox_g_s)
    except (ValueError, TypeError, OverflowError):
        initial_flow = math.nan
    if math.isfinite(initial_flow) and lower < initial_flow < upper:
        evaluate(math.log(initial_flow))

    # Include the actual initial candidate when locating peaks, so a promising
    # feasible island discovered between coarse nodes receives refinement too.
    ordered = sorted(cache.items())
    grid = np.array([math.log(flow) for flow, _ in ordered])
    scores = [score for _, score in ordered]

    if best is None:
        reasons = Counter(entry.get("reason", "Unsupported candidate") for entry in evaluations)
        details = "; ".join(f"{reason} ({count} candidates)" for reason, count in reasons.most_common(3))
        raise sim.SimulationError(
            f"No feasible constant oxidizer flow was found in {lower:g}–{upper:g} g/s "
            f"for the full requested {requested:g} s burn. Adjust flow bounds, grain or nozzle, "
            f"or shorten the requested duration. {details}"
        )

    # Identify distinct coarse local peaks, including feasible edges next to a
    # domain boundary. A second bracket reduces reliance on unimodality.
    peaks = []
    for i, score in enumerate(scores):
        if not math.isfinite(score):
            continue
        left = scores[i-1] if i else -math.inf
        right = scores[i+1] if i+1 < len(scores) else -math.inf
        if score >= left and score >= right:
            peaks.append(i)
    peaks.sort(key=lambda i: scores[i], reverse=True)
    brackets = []
    for i in peaks:
        if any(abs(i - earlier) <= 1 for earlier in brackets):
            continue
        brackets.append(i)
        if len(brackets) == 2:
            break
    # A feasible initial manual value may reveal an island missed by the grid.
    if not brackets:
        center = math.log(best["cfg"].mdot_ox_g_s)
        brackets = [int(np.argmin(np.abs(grid - center)))]

    refinements = []
    for position, i in enumerate(brackets):
        check_cancel()
        remaining = MAX_EVALUATIONS - len(evaluations)
        if remaining < 3:
            break
        lo, hi = float(grid[max(0, i-1)]), float(grid[min(len(grid)-1, i+1)])
        budget = remaining if position == len(brackets)-1 else max(3, remaining // (len(brackets)-position))
        def loss(point):
            score = evaluate(point)
            # Infinite penalties cause inf-inf arithmetic in SciPy's parabolic
            # interpolation. Invalid candidates remain unselectable, while a
            # finite penalty keeps bounded-search arithmetic well-defined.
            return -score if math.isfinite(score) else 1e12
        result = minimize_scalar(loss, bounds=(lo, hi), method="bounded",
                                 options={"maxiter": budget, "xatol": max(1e-6, (log_upper-log_lower) * 1e-5)})
        refinements.append({"bounds_g_s": {"min": math.exp(lo), "max": math.exp(hi)},
                            "success": bool(result.success), "iterations": int(result.nit),
                            "function_evaluations": int(result.nfev), "message": str(result.message),
                            "evaluation_budget": budget})

    check_cancel()
    resolved, frame = best["cfg"], best["dataframe"]
    selected = float(resolved.mdot_ox_g_s)
    notes = [f"The selected constant {oxidizer.display_name} flow is the best evaluated full-burn effective-Isp candidate within the supplied bounds; a global physical optimum is not guaranteed."]
    budget_limited = (len(evaluations) >= MAX_EVALUATIONS
                      or any(not item["success"] and item["function_evaluations"] >= item["evaluation_budget"] for item in refinements))
    if budget_limited:
        notes.append("The evaluation budget limited one or more search refinements; the best evaluated candidate is returned without a convergence claim.")
    edge_tolerance = max(1e-5, (log_upper-log_lower) * 1e-3)
    if math.log(selected) - log_lower <= edge_tolerance:
        boundary = "lower"
    elif log_upper - math.log(selected) <= edge_tolerance:
        boundary = "upper"
    else:
        boundary = None
    if boundary:
        notes.append(f"The best evaluated flow is at or near the {boundary} search bound; review or widen the bounds before treating it as an interior optimum.")
    metrics = best["metrics"]
    feasible = sum(int(entry["feasible"]) for entry in evaluations)
    report = {
        "method": "logarithmic coarse grid with bounded local refinement",
        "objective": "effective_isp_s",
        "objective_definition": "total_impulse_Ns / (consumed_propellant_kg * 9.80665)",
        "bounds_g_s": {"min": lower, "max": upper},
        "max_evaluations": MAX_EVALUATIONS,
        "evaluation_count": len(evaluations),
        "feasible_count": feasible,
        "rejected_count": len(evaluations)-feasible,
        "budget_limited": budget_limited,
        "refinements": refinements,
        "selected_flow_g_s": selected,
        "oxidizer_key": resolved.oxidizer_key,
        "oxidizer_cea_name": oxidizer.cea_name,
        "oxidizer_reference": asdict(oxidizer),
        "selected_throat_d_mm": float(resolved.throat_d_mm),
        "nozzle_mode": resolved.nozzle_mode,
        "nozzle_sizing": copy.deepcopy(frame.attrs.get("nozzle_sizing")),
        "effective_isp_s": float(best["score"]),
        "of_min": float(metrics["OF_min"]),
        "of_mean": float(metrics["OF_mean"]),
        "of_max": float(metrics["OF_max"]),
        "duration_coverage": float(best["coverage"]),
        "coverage": {"requested_duration_s": requested, "simulated_duration_s": float(best["simulated_duration_s"]),
                     "fraction": float(best["coverage"]), "termination_reason": best["termination_reason"]},
        "boundary": boundary,
        "warnings": notes,
        "evaluations": evaluations,
    }
    frame.attrs["config"] = asdict(resolved)
    frame.attrs["oxidizer_optimization"] = copy.deepcopy(report)
    frame.attrs["warnings"] = list(frame.attrs.get("warnings", [])) + notes
    if progress:
        progress(100, 100, "Constant oxidizer flow optimization complete")
    return resolved, frame, best["eps_start"], best["eps_avg"], report
