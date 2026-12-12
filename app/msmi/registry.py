"""Source access inventory; configuration presence is not proof of connectivity."""
from dataclasses import asdict, dataclass
from .. import local_settings


@dataclass(frozen=True)
class Source:
    source_id: str
    name: str
    website: str
    documentation_url: str
    categories: tuple[str, ...]
    official: bool
    access_method: str
    keys: tuple[str, ...] = ()
    subscription: str = "None"
    permitted_use: str = "Public metadata for local research; retain attribution and follow source terms."
    expected_delay: str = "Unknown; use source publication timestamps."
    min_interval: int = 300
    reliability: str = "primary"
    implemented: bool = True

    def public(self):
        value = asdict(self)
        value["supported_markets"] = ["US"]
        value["supported_data_types"] = list(self.categories)
        value["missing_keys"] = [k for k, v in zip(self.keys, local_settings(*self.keys)) if not v]
        value["configuration_status"] = "not_implemented" if not self.implemented else "unconfigured" if value["missing_keys"] else "configured_not_verified"
        return value


SOURCES = {s.source_id: s for s in [
    Source("company", "Official company newsrooms", "https://nvidianews.nvidia.com/", "https://www.coherent.com/company/newsroom/press-releases", ("news", "industry"), True, "RSS/HTML", min_interval=900),
    Source("alpaca", "Alpaca News", "https://alpaca.markets/", "https://docs.alpaca.markets/us/docs/historical-news-data", ("news",), False, "API", ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY"), "News entitlement", "Use subject to account license; metadata only.", reliability="secondary"),
    Source("sec", "SEC EDGAR", "https://www.sec.gov/", "https://www.sec.gov/about/developer-resources", ("insiders", "institutions", "news"), True, "filing/API", ("SEC_USER_AGENT",), expected_delay="13F: historical quarter-end snapshot; insider filings also lag transactions.", min_interval=900),
    Source("fed", "Federal Reserve releases", "https://www.federalreserve.gov/", "https://www.federalreserve.gov/feeds/feeds.htm", ("macro",), True, "RSS"),
    Source("cisa", "CISA known exploited vulnerabilities", "https://www.cisa.gov/", "https://github.com/cisagov/kev-data", ("industry",), True, "official JSON mirror", expected_delay="Date added to catalog; not necessarily first exploitation or first disclosure.", min_interval=3600),
    Source("fred", "FRED economic observations", "https://fred.stlouisfed.org/", "https://fred.stlouisfed.org/docs/api/fred/series_observations.html", ("macro",), True, "API", ("FRED_API_KEY",), expected_delay="Series-specific; revisions are possible. Observation date is not release time.", min_interval=3600),
    Source("quiver", "Quiver Congress and 13F", "https://api.quiverquant.com/", "https://api.quiverquant.com/docs", ("congress", "institutions"), False, "API", ("QUIVER_API_KEY",), "Dataset-specific paid access", "Requires MSMI_LICENSED_SOURCES=quiver and MSMI_POLITICAL_USE_CONFIRMED=true for political data. User must verify applicable disclosure-use restrictions.", "Delayed disclosure, not live transactions.", 3600, "secondary"),
    Source("unusual_whales", "Unusual Whales options flow", "https://unusualwhales.com/public-api", "https://api.unusualwhales.com/docs/api/option-trade/flow-alerts", ("positioning",), False, "API", ("UNUSUAL_WHALES_API_KEY",), "API plan with required data entitlement", "Requires unusual_whales in MSMI_LICENSED_SOURCES; metadata retention must be permitted.", min_interval=300, reliability="secondary"),
    Source("whalewisdom", "WhaleWisdom 13F holdings", "https://whalewisdom.com/", "https://whalewisdom.com/help/api", ("institutions",), False, "API", ("WHALEWISDOM_SHARED_KEY", "WHALEWISDOM_SECRET_KEY"), "Account; latest data depends on subscription", "Requires whalewisdom in MSMI_LICENSED_SOURCES and configured filer IDs. Maximum 20 requests/minute.", "Historical quarterly holdings", 3600, "secondary"),
    Source("manual", "User-reviewed public evidence", "https://www.sec.gov/", "https://www.sec.gov/about/developer-resources", tuple(["congress", "institutions", "insiders", "sentiment", "positioning", "news", "macro", "industry"]), False, "manual", reliability="unverified"),
    Source("house_senate_oge", "House / Senate / OGE portals", "https://disclosures-clerk.house.gov/", "https://efdsearch.senate.gov/search/home/", ("congress",), True, "manual", permitted_use="Restricted disclosure uses and access declarations require review. No automatic scraping or acceptance of declarations.", implemented=False),
    Source("specialist_publications", "Investor letters / social / industry research", "https://substack.com/", "https://www.cisa.gov/", ("sentiment", "industry"), False, "manual", permitted_use="Import permitted excerpts with original evidence; no paywall or private-account access.", reliability="varies", implemented=False),
]}


def access(source_id):
    from ..research_sources import SourceError
    source = SOURCES[source_id]
    missing = source.public()["missing_keys"]
    if missing:
        raise SourceError("unconfigured", "Missing settings: " + ", ".join(missing))
    if source_id in ("quiver", "unusual_whales", "whalewisdom"):
        allowed, = local_settings("MSMI_LICENSED_SOURCES")
        if source_id not in {v.strip() for v in allowed.split(",")}:
            raise SourceError("license_confirmation_required", "Confirm your subscription permits collection, storage and local research in MSMI_LICENSED_SOURCES.")
    return local_settings(*source.keys)
