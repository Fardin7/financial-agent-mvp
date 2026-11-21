import io
import csv
from pathlib import Path
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from app.server import app
from app.datasource import parse_csv, DataError, import_csv, read_bars, DATA
from app.engine import Orchestrator
from app.paper import record_paper_trade, list_paper_trades

client=TestClient(app)


def make_csv(days_ago=1,n=70):
    end=datetime.now(timezone.utc)-timedelta(days=days_ago)
    buf=io.StringIO();writer=csv.writer(buf)
    writer.writerow(["timestamp","open","high","low","close","volume"])
    for i in range(n):
        stamp=end-timedelta(days=n-i-1)
        writer.writerow([stamp.isoformat(),100+i/10,102+i/10,99+i/10,101+i/10,10000+i*50])
    return buf.getvalue()


def test_demo_metadata_and_no_live_signal():
    response=client.get('/api/analyze/NVDA')
    assert response.status_code==200
    r=response.json()
    assert r["status"]=="DEMO_ONLY"
    assert r["metadata"]["provenance"]=="SIMULATED / NOT LIVE"
    assert r["metadata"]["validated_market_feed"] is False
    assert r["agents"]["technical"]["metrics"]["vwap_session"] is None
    assert set(["technical","news","earnings","risk","synthesis"])<=r["agents"].keys()
    assert len(r["trace"])==5


def test_csv_validation():
    with pytest.raises(DataError):parse_csv(make_csv().replace('101.0','-5.0'))
    with pytest.raises(DataError):parse_csv(make_csv().replace('+00:00',''))
    with pytest.raises(DataError):parse_csv('timestamp,open,high\n')


def test_import_and_stale():
    symbol='TESTMVP'
    try:
        imported=client.post('/api/import/csv',json={"symbol":symbol,"csv_text":make_csv(days_ago=10),"source_name":"Test vendor"})
        assert imported.status_code==200
        r=client.get(f'/api/analyze/{symbol}?mode=imported').json()
        assert r["status"]=="STALE_DATA"
        assert r["metadata"]["validated_market_feed"] is False
    finally:
        (DATA/'imported'/f'{symbol}.csv').unlink(missing_ok=True)
        (DATA/'imported'/'manifest.json').unlink(missing_ok=True)


def test_invalid_risk_limits():
    response=client.get('/api/analyze/MU?capital_usd=100&max_loss_usd=300')
    assert response.status_code==400


def test_paper_never_routes_to_broker(tmp_path):
    db=tmp_path/'paper.sqlite3'
    x=record_paper_trade('NVDA','BUY',2,'demo',db=db)
    assert x['mode']=='demo'
    assert 'PAPER-ONLY' in x['note']
    assert len(list_paper_trades(db=db))==1
    with pytest.raises(ValueError):record_paper_trade('NVDA','BUY',-1,'demo',db=db)


def test_status_on_recent_import_remains_unverified():
    symbol='TESTCUR'
    try:
        import_csv(symbol,make_csv(days_ago=1),"Imported test CSV")
        r=Orchestrator(use_llm=False).analyze(symbol,mode='imported')
        assert r['status'] != 'CONFIRMED_LONG'
        assert r['metadata']['provenance']=='USER-SUPPLIED / NOT VERIFIED'
        assert r['agents']['news']['status']=='unavailable'
        assert r['agents']['earnings']['status']=='unavailable'
    finally:
        (DATA/'imported'/f'{symbol}.csv').unlink(missing_ok=True)
        (DATA/'imported'/'manifest.json').unlink(missing_ok=True)


def test_api_health_and_ui():
    assert client.get('/api/health').json()['broker_execution'] is False
    assert '<html lang="fa" dir="rtl">' in client.get('/').text
    assert 'NVDA' in client.get('/api/symbols').text


def test_paper_api_entry_and_list():
    from app.paper import DB_PATH
    # API-level test against local SQLite; cleanup afterward to keep download pristine.
    response=client.post('/api/paper/trades',json={"symbol":"MU","side":"BUY","quantity":1,"mode":"demo"})
    assert response.status_code==200
    payload=response.json()
    assert payload['symbol']=='MU' and 'PAPER-ONLY' in payload['note']
    listing=client.get('/api/paper/trades')
    assert listing.status_code==200
    assert any(x['id']==payload['id'] for x in listing.json()['trades'])
    DB_PATH.unlink(missing_ok=True)
