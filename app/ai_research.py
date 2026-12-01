"""Read-only specialist handoffs, independent evidence review and final synthesis."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from time import perf_counter

from . import local_settings
from .llm import AgentOutput, Draft, Finding, LLMError, LLMProvider, Review, configured_llm


ROLES = {"news_ai": "news", "earnings_ai": "earnings"}
TIME_FIELDS = ("published_at", "published_date", "filing_date", "date", "last_updated", "retrieved_at")
FACT_FIELDS = set("""
title impact period form accession report_date items results_disclosure guidance eps_surprise_pct
revenue_growth_yoy_pct fiscal_year fiscal_period currency eps_method revenue_method date_status
actual_eps estimated_eps previous_eps actual_revenue estimated_revenue previous_revenue revenue_surprise_pct
min_eps_guidance max_eps_guidance min_revenue_guidance max_revenue_guidance release_type
period_end horizon eps_analyst_count revenue_analyst_count net_income comparison_note
provider_eps_surprise provider_eps_surprise_pct api_function
""".split())


def output(agent, symbol, origin="deterministic", status="completed"):
    return AgentOutput(agent=agent, symbol=symbol, origin=origin, status=status, assessment=status)


def prepare(report):
    """Assign local references before serialization. Never send URLs, credentials, or raw reports."""
    sources = {}
    for name, result in report["agents"].items():
        item = output(name, report["symbol"], status=result["status"])
        item.assessment = result["metrics"].get("assessment", result["status"])
        evidence = result["evidence"]
        for i, record in enumerate(evidence, 1):
            ref = f"{name}-{i}"
            record["ref"] = ref
            item.evidence_refs.append(ref)
            timestamps = [record[k] for k in TIME_FIELDS if isinstance(record.get(k), str)]
            item.data_timestamps.extend(timestamps)
            if name in ROLES.values():
                sources[ref] = record
        if name in ("technical", "risk"):
            item.data_timestamps.append(report["metadata"]["as_of_utc"])
        item.data_timestamps = sorted(set(item.data_timestamps))
        if result["status"] in ("unavailable", "insufficient_data", "invalid_data", "partial"):
            item.missing_information = list(result["reasons"])
        item.warnings = [warning for source in result["metrics"].get("sources", [])
                         for warning in source["warnings"]]
        result.update(item.model_dump())
    return sources


def packet_for(role, report, records, run):
    name = ROLES[role]
    mode = report["metadata"]["mode"]
    licensed_sources, = local_settings("FINAGENTS_LLM_LICENSED_SOURCES")
    allowed = {v.strip() for v in licensed_sources.lower().split(",")}
    packet = {}
    counts = {}
    for ref, row in records.items():
        if not ref.startswith(name + "-"):
            continue
        kind = row.get("kind", name)
        public_announcement = kind == "company_announcement" and row.get("provider_id") == "company_website"
        if mode == "provider" and kind != "filing" and not public_announcement:
            required = row.get("provider_id") or ("alpaca" if name == "news" else "massive")
            if required not in allowed:
                run.missing_information.append(f"{required} evidence excluded by source-sharing configuration.")
                continue
        if counts.get(kind, 0) >= 6:
            run.warnings.append(f"Only the first six {kind} records were supplied.")
            continue
        counts[kind] = counts.get(kind, 0) + 1
        data = dict(row)
        if mode != "provider" and name == "earnings":
            data.update(report["agents"][name]["metrics"])
        fields = FACT_FIELDS | set(TIME_FIELDS) | {"kind", "source_name", "provenance", "stale", "conflicting",
                                                 "company_issued", "date_precision"}
        if any(isinstance(data.get(k), str) and len(data[k]) > 600 for k in fields):
            run.warnings.append(f"{ref}: oversized evidence fields omitted.")
        if not any(data.get(k) for k in ("published_at", "published_date", "filing_date", "date")):
            run.warnings.append(f"{ref}: publication/event date unavailable; freshness cannot be established.")
        packet[ref] = {k: v for k, v in data.items() if k in fields and type(v) in (str, int, float, bool)
                       and (not isinstance(v, str) or len(v) <= 600)}
        if public_announcement:
            run.warnings.append("Company-issued headline metadata only; not independent reporting or full article analysis.")
    run.missing_information += report["agents"][name]["missing_information"]
    run.warnings += report["agents"][name]["warnings"]
    run.warnings.append("SIMULATED evidence only." if mode == "demo" else
                        "User-supplied evidence is not independently verified." if mode == "imported" else
                        "Interpretations depend on provider coverage and supplied metadata.")
    run.missing_information = list(dict.fromkeys(run.missing_information))
    run.warnings = list(dict.fromkeys(run.warnings))
    return packet


def citation_matches(raw, claimed):
    if type(raw) in (float, int):
        try:
            return Decimal(str(raw)) == Decimal(claimed)
        except InvalidOperation:
            return False
    if isinstance(raw, bool):
        return str(raw).lower() == claimed.lower()
    return isinstance(raw, str) and raw == claimed


def check_finding(finding, packet, originals, mode, today):
    if not finding.citations or len(finding.citations) > 5:
        return "missing_citations"
    if (not finding.interpretation.strip() or len(finding.interpretation) > 500
            or re.search(r"\d|https?://|www\.", finding.interpretation, re.I)):
        return "unsupported_text_or_number"
    for citation in finding.citations:
        record = packet.get(citation.ref)
        if not record or citation.field not in FACT_FIELDS or not citation_matches(record.get(citation.field), citation.value):
            return "unsupported_citation_or_value"
        if record.get("conflicting") or record.get("stale"):
            return "conflicting_or_stale_record"
        if mode == "provider" and not originals[citation.ref].get("source_url"):
            return "missing_original_source"
        day = record.get("published_at") or record.get("published_date") or record.get("filing_date") or record.get("date")
        if record.get("kind") in ("income_statement", "earnings_estimate"):
            # Retrieval freshness does not establish publication time or pre-release consensus.
            day = record.get("retrieved_at")
            if not record.get("comparison_note"):
                return "missing_comparison_context"
            if record.get("kind") == "income_statement":
                try:
                    if (today - date.fromisoformat(record["period_end"])).days > 180:
                        return "stale_or_future_evidence"
                except (KeyError, ValueError):
                    return "invalid_source_date"
        if not day and mode == "provider":
            return "missing_source_date"
        if day:
            try:
                age = (today - date.fromisoformat(day[:10])).days
            except ValueError:
                return "invalid_source_date"
            limit = 30 if citation.ref.startswith("news-") else 400 if record.get("kind") == "filing" else 120
            if age > limit or (age < 0 and record.get("kind") != "earnings"):
                return "stale_or_future_evidence"
    return None


def run_specialist(provider, run, mode, packet):
    if not packet:
        run.status = "no_evidence"
        return []
    started = perf_counter()
    try:
        draft = Draft.model_validate(provider.analyze(run.agent, run.symbol, mode, packet, run.usage))
        if len(draft.findings) > 4:
            raise LLMError("invalid_output")
        run.missing_information.extend(draft.missing)
        run.status = "awaiting_review" if draft.findings else "insufficient_evidence"
        return draft.findings
    except LLMError as exc:
        run.status = str(exc)
    except Exception:
        run.status = "invalid_output"
    finally:
        run.duration_ms = round((perf_counter() - started) * 1000, 1)
    return []


def finalize_refs(run, originals):
    run.evidence_refs = sorted({c.ref for finding in run.findings for c in finding.citations})
    run.data_timestamps = sorted({originals[ref][field] for ref in run.evidence_refs for field in TIME_FIELDS
                                  if isinstance(originals[ref].get(field), str)})


def add_research(report: dict, enabled: bool, provider: LLMProvider | None = None):
    """Own the configured SDK client; injected clients remain owned by their caller."""
    owned = None
    config_status = None
    if enabled and provider is None:
        try:
            owned = provider = configured_llm()
        except LLMError as exc:
            config_status = str(exc)
    try:
        _add_research(report, enabled, provider, config_status)
    finally:
        if owned is not None:
            owned.close()


def _add_research(report, enabled, provider, config_status):
    originals = prepare(report)
    symbol, mode = report["symbol"], report["metadata"]["mode"]
    synthesis = output("synthesis", symbol, status="disabled")
    runs = {}
    if enabled:
        runs = {role: output(role, symbol, "llm") for role in ROLES}
        review = output("evidence_review", symbol, "llm")
        packets = {}
        pending = {}
        today = datetime.fromisoformat(report["generated_at_utc"]).date()
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {}
            for role, run in runs.items():
                packets[role] = packet_for(role, report, originals, run)
                if config_status:
                    run.status = config_status
                else:
                    jobs[role] = pool.submit(run_specialist, provider, run, mode, packets[role])
            for role, job in jobs.items():
                for i, finding in enumerate(job.result(), 1):
                    issue = check_finding(finding, packets[role], originals, mode, today)
                    if issue:
                        review.warnings.append(f"{role} finding {i}: {issue}")
                        runs[role].warnings.append(f"Finding {i} withheld: {issue}")
                    else:
                        pending[f"{role}-{i}"] = (role, finding)
        review.status = config_status or "no_findings"
        if pending:
            check = {"symbol": symbol, "mode": mode, "findings": {
                key: finding.model_dump() for key, (_, finding) in pending.items()},
                "evidence": {ref: row for packet in packets.values() for ref, row in packet.items()}}
            started = perf_counter()
            try:
                verdicts = Review.model_validate(provider.review(check, review.usage)).verdicts
                if len(verdicts) != len(pending) or {v.finding_id for v in verdicts} != set(pending):
                    raise LLMError("invalid_review")
                for verdict in verdicts:
                    role, finding = pending[verdict.finding_id]
                    if verdict.decision == "supported":
                        runs[role].findings.append(finding)
                    else:
                        review.warnings.append(f"{verdict.finding_id}: {verdict.decision}")
                        runs[role].warnings.append(f"Finding withheld by review: {verdict.decision}")
                review.status = "completed"
            except LLMError as exc:
                review.status = str(exc)
            except Exception:
                review.status = "invalid_review"
            finally:
                review.duration_ms = round((perf_counter() - started) * 1000, 1)
        for run in runs.values():
            if run.status == "awaiting_review":
                run.status = "completed" if run.findings else "withheld"
                if review.status not in ("completed", "no_findings"):
                    run.warnings.append(f"Findings withheld because evidence review failed: {review.status}")
            run.assessment = ", ".join(dict.fromkeys(f.direction for f in run.findings)) or run.status
            finalize_refs(run, originals)
        findings = [f for run in runs.values() for f in run.findings]
        directions = {f.direction for f in findings}
        if "mixed" in directions or {"bullish", "bearish"} <= directions:
            review.warnings.append("Reviewed findings include opposing catalysts.")
        if review.warnings or any(run.missing_information for run in runs.values()):
            review.missing_information.append("Request current independent evidence for unresolved findings.")
        review.assessment = review.status
        review.evidence_refs = sorted({c.ref for _, f in pending.values() for c in f.citations})
        review.data_timestamps = sorted({originals[ref][field] for ref in review.evidence_refs
                                         for field in TIME_FIELDS if isinstance(originals[ref].get(field), str)})
        runs["evidence_review"] = review
        synthesis.status = "completed" if findings else config_status or "insufficient_evidence"
        synthesis.assessment = ("mixed" if "mixed" in directions or {"bullish","bearish"} <= directions
                                else ", ".join(sorted(directions))) or synthesis.status
        synthesis.findings = findings
        synthesis.warnings = list(review.warnings)
        synthesis.warnings.extend(f"{run.agent}: {run.status}" for run in runs.values()
                                  if run.status != "completed")
        synthesis.missing_information = list(dict.fromkeys(
            value for run in runs.values() for value in run.missing_information))
        finalize_refs(synthesis, originals)
    runs["synthesis"] = synthesis
    for name, run in runs.items():
        if run.status in ("disabled", "unconfigured"):
            run.assessment = run.status
        report["agents"][name] = {**run.model_dump(), "score": None, "metrics": {}, "evidence": [],
                                  "reasons": [run.assessment]}
        report["trace"].append({"agent": name, "status": run.status, "origin": run.origin,
                                "duration_ms": run.duration_ms, **run.usage.model_dump()})
