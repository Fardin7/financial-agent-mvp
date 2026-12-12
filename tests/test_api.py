import io
import csv
import re
from functools import partial
from shutil import copytree
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from app import datasource, server
from app.server import app
from app.datasource import parse_csv, DataError, import_csv
from app.engine import Orchestrator
from app.paper import record_paper_trade, list_paper_trades

client=TestClient(app)

@pytest.fixture(autouse=True)
def isolate_local_data(tmp_path, monkeypatch):
    copytree(datasource.DATA / "demo", tmp_path / "demo")
    monkeypatch.setattr(datasource, "DATA", tmp_path)
    db = tmp_path / "paper.sqlite3"
    monkeypatch.setattr(server, "record_paper_trade", partial(record_paper_trade, db=db))
    monkeypatch.setattr(server, "list_paper_trades", partial(list_paper_trades, db=db))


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
    assert r["status"]==("STALE_DATA" if r["metadata"]["stale"] else "DEMO_ONLY")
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
    imported=client.post('/api/import/csv',json={"symbol":symbol,"csv_text":make_csv(days_ago=10),"source_name":"Test vendor"})
    assert imported.status_code==200
    r=client.get(f'/api/analyze/{symbol}?mode=imported').json()
    assert r["status"]=="STALE_DATA"
    assert r["metadata"]["validated_market_feed"] is False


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
    import_csv(symbol,make_csv(days_ago=1),"Imported test CSV")
    r=Orchestrator(use_llm=False).analyze(symbol,mode='imported')
    assert r['status'] != 'CONFIRMED_LONG'
    assert r['metadata']['provenance']=='USER-SUPPLIED / NOT VERIFIED'
    assert r['agents']['news']['status']=='unavailable'
    assert r['agents']['earnings']['status']=='unavailable'


def test_api_health_and_ui():
    assert client.get('/api/health').json()['broker_execution'] is False
    for path in ('/', '/intelligence'):
        response = client.get(path)
        assert '<html lang="en" dir="ltr">' in response.text
        assert response.headers['cache-control'] == 'no-cache'
        # Versioned URLs replace scripts cached before the English UI update.
        assets = re.findall(r'(?:src|href)="(/static/[^\"]+)"', response.text)
        assert assets and all('?v=' in asset for asset in assets)
        for asset in assets:
            resource = client.get(asset)
            assert resource.status_code == 200
            assert resource.headers['cache-control'] == 'no-cache'
            assert not re.search(r'[\u0600-\u06ff]', resource.text)
            cached = client.get(asset, headers={'If-None-Match': resource.headers['etag']})
            assert cached.status_code == 304
            assert cached.headers['cache-control'] == 'no-cache'
    assert 'NVDA' in client.get('/api/symbols').text


def test_paper_api_entry_and_list():
    response=client.post('/api/paper/trades',json={"symbol":"MU","side":"BUY","quantity":1,"mode":"demo"})
    assert response.status_code==200
    payload=response.json()
    assert payload['symbol']=='MU' and 'PAPER-ONLY' in payload['note']
    listing=client.get('/api/paper/trades')
    assert listing.status_code==200
    assert any(x['id']==payload['id'] for x in listing.json()['trades'])
