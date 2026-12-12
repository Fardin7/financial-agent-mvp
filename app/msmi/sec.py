"""SEC filing metadata plus structured ownership and information-table parsing."""
from datetime import date
import re

from ..edgar import edgar
from ..research_sources import SourceError, timestamp
from .connectors import Result, day, make, numeric, xml
from .models import Category, Verification, now
from .registry import access
from .transport import request


def text(node, path, default=""):
    return node.findtext(path, default).strip()


def parse_ownership(body, accession, url, filed=None, published=None):
    root = xml(body)
    ticker = text(root, "issuer/issuerTradingSymbol")
    owners = root.findall("reportingOwner")
    names = [text(o, "reportingOwnerId/rptOwnerName") for o in owners]
    owner = "; ".join(n for n in names if n) or None
    footnotes = " ".join("".join(n.itertext()) for n in root.findall("./footnotes/footnote"))[:2000]
    planned = text(root, "aff10b5One") == "1" or bool(re.search(r"10b5[–-]1", footnotes, re.I))
    records = []
    for instrument, path in (("equity", "./nonDerivativeTable/nonDerivativeTransaction"),
                             ("derivative", "./derivativeTable/derivativeTransaction")):
        for i, row in enumerate(root.findall(path)):
            code = text(row, "transactionCoding/transactionCode")
            happened = day(text(row, "transactionDate/value"))
            shares = numeric(text(row, "transactionAmounts/transactionShares/value"))
            price = numeric(text(row, "transactionAmounts/transactionPricePerShare/value"))
            value = shares * price if shares is not None and price is not None else None
            flags = ["SEC confirms the filed disclosure, not the economic motivation."]
            if planned:
                flags.append("10b5-1 arrangement indicated; discretionary intent is not established.")
            records.append(make("sec", f"{accession}:{instrument}:{i}", f"{owner or 'Insider'}: Form {text(root, 'documentType')} code {code} for {ticker}",
                url, Category.INSIDERS, event_type="insider_transaction", ticker=ticker or None, primary_entity=owner,
                actual_transaction_owner=owner, entity_role="; ".join(text(o, "reportingOwnerRelationship/officerTitle") for o in owners) or None,
                related_entities=names[:30], company_name=text(root, "issuer/issuerName"), transaction_code=code,
                transaction_type=text(row, "transactionAmounts/transactionAcquiredDisposedCode/value"),
                instrument_type=instrument, event_date=happened, shares=shares, price=price,
                holdings_after=numeric(text(row, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
                transaction_value_min=value, transaction_value_max=value, transaction_currency="USD" if value is not None else None,
                filing_date=filed, published_at=published, first_available_at=published, date_precision="day",
                filing_accession_number=accession, original_document_url=url, planned_trade=planned,
                facts={"footnotes": footnotes, "ownership": text(row, "ownershipNature/directOrIndirectOwnership/value")}, risk_flags=flags))
    if not records:
        records.append(make("sec", accession, f"Form {text(root, 'documentType')}: ownership disclosure for {ticker}", url,
            Category.INSIDERS, event_type="ownership_snapshot", ticker=ticker or None, primary_entity=owner,
            actual_transaction_owner=owner, filing_date=filed, published_at=published, first_available_at=published,
            filing_accession_number=accession, claim_type="snapshot", facts={"footnotes": footnotes},
            risk_flags=["Ownership report; no executed transaction extracted."]))
    return records


def parse_13f(body, accession, url, manager, period, filed=None, published=None, mappings=()):
    root = xml(body)
    mapping = {m.cusip: m.ticker for m in mappings if m.evidence.authenticated and m.last_verified_at <= now()}
    records = []
    for i, row in enumerate(root.findall(".//infoTable")):
        cusip, option = text(row, "cusip"), text(row, "putCall")
        records.append(make("sec", f"{accession}:{cusip}:{option}:{i}", f"{manager}: reported {option or 'equity'} holding in {text(row, 'nameOfIssuer')}",
            url, Category.INSTITUTIONS, event_type="13f_holding", ticker=mapping.get(cusip), primary_entity=manager,
            company_name=text(row, "nameOfIssuer"), instrument_type=option or text(row, "titleOfClass"),
            shares=numeric(text(row, "shrsOrPrnAmt/sshPrnamt")), claim_type="snapshot", reporting_period_end=period,
            filing_date=filed, published_at=published, first_available_at=published, filing_accession_number=accession,
            original_document_url=url, facts={"cusip": cusip, "reported_value": numeric(text(row, "value")),
                                            "value_units": "As filed; schema-dependent units not assumed", "discretion": text(row, "investmentDiscretion")},
            risk_flags=["Historical 13F snapshot, not an executed trade or direct equity short.",
                        "No buy/sell comparison without amendment, split, merger and reporting-scope reconciliation."] +
                       ([] if cusip in mapping else ["CUSIP-to-ticker mapping unavailable; no ticker guessed."])))
    return records[:500]


class SecConnector:
    source_id = "sec"

    def get(self, url, identity, is_text=False):
        # Coordinate with the existing EDGAR client's lock and pacing.
        from time import monotonic, sleep
        with edgar.lock:
            if monotonic() < edgar.cooldown:
                raise SourceError("rate_limited", "SEC fair-access cooldown is active.")
            sleep(max(0, edgar.next_request - monotonic()))
            edgar.next_request = monotonic() + 0.3
            try:
                return request(url, headers={"User-Agent": identity}, text=is_text, ttl=900)
            except SourceError as exc:
                if exc.status in ("rate_limited", "access_denied"):
                    edgar.cooldown = monotonic() + 600
                raise

    def fetch(self, tickers, since, settings):
        identity, = access("sec")
        if not re.search(r"\S+@\S+\.\S+", identity) or "\n" in identity or "\r" in identity:
            raise SourceError("unconfigured", "SEC_USER_AGENT must identify your organization and contact email.")
        directory = self.get("https://www.sec.gov/files/company_tickers.json", identity)
        ciks = {str(r["cik_str"]): r["ticker"] for r in directory.values() if r["ticker"] in tickers}
        ciks.update({c.lstrip("0"): None for c in settings.institution_ciks})
        result = Result()
        if not settings.institution_ciks:
            result.warnings.append("No institutional CIKs configured; issuer submissions alone do not cover all investment managers.")
        for cik, ticker in ciks.items():
            try:
                payload = self.get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", identity)
                if int(payload["cik"]) != int(cik):
                    raise ValueError("SEC issuer mismatch")
                recent = payload["filings"]["recent"]
                count = 0
                for i, form in enumerate(recent["form"]):
                    bare = form.removesuffix("/A")
                    if bare not in ("3", "4", "5", "144", "13F-HR", "SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G", "8-K", "6-K", "10-Q", "10-K", "20-F"):
                        continue
                    filed = day(recent["filingDate"][i])
                    if not filed or filed < since.date() or filed > now().date():
                        continue
                    if count >= 5:
                        result.warnings.append(f"CIK {cik}: only five recent relevant filings retrieved; older filing shards are not crawled.")
                        break
                    count += 1
                    accession, document = recent["accessionNumber"][i], recent["primaryDocument"][i]
                    if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"[\w./-]+", document) or ".." in document:
                        result.warnings.append("Invalid SEC document metadata omitted.")
                        continue
                    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"
                    url = base + document
                    published = timestamp(recent.get("acceptanceDateTime", [None] * len(recent["form"]))[i])
                    period = day(recent.get("reportDate", [None] * len(recent["form"]))[i])
                    if bare in ("3", "4", "5"):
                        raw_url = base + document.split("/")[-1]
                        result.events.extend(parse_ownership(self.get(raw_url, identity, True), accession, raw_url, filed, published))
                    elif bare == "13F-HR":
                        index = self.get(base + "index.json", identity)
                        found = False
                        for item in index["directory"]["item"][:40]:
                            name = item["name"]
                            if not re.fullmatch(r"[\w.-]+\.xml", name) or name == document:
                                continue
                            content = self.get(base + name, identity, True)
                            if "informationTable" in content:
                                result.events.extend(parse_13f(content, accession, base + name, payload["name"], period, filed, published, settings.security_mappings))
                                found = True
                                break
                        if not found:
                            result.warnings.append(f"{accession}: information table unavailable.")
                    else:
                        cat = Category.INSIDERS if bare == "144" else Category.INSTITUTIONS if "13D" in bare or "13G" in bare else Category.NEWS
                        result.events.append(make("sec", accession, f"{payload['name']}: {form} filing", url, cat, event_type="filing_metadata",
                            ticker=ticker, primary_entity=payload["name"], filing_date=filed, published_at=published, first_available_at=published,
                            reporting_period_end=period, filing_accession_number=accession, facts={"form": form},
                            claim_type="proposed_transaction" if bare == "144" else "fact",
                            risk_flags=["Metadata only; filing body and actual position or transaction not inferred."] +
                                       (["Amendment: compare with original disclosure before interpreting changes."] if form.endswith("/A") else [])))
            except (SourceError, ValueError, KeyError, TypeError, IndexError) as exc:
                result.warnings.append(f"CIK {cik}: {exc.status if isinstance(exc, SourceError) else 'invalid_data'}; incomplete source coverage.")
        return result
