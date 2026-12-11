from __future__ import annotations
import pytest
from fastapi import HTTPException
from app.routers import stats

def test_analytics_rejects_unsupported_route_filters()->None:
    with pytest.raises(HTTPException) as exc_info: stats.get_analytics(view="route_reliability",origin="Brussel-Zuid")
    assert exc_info.value.status_code==422; assert "origin" in str(exc_info.value.detail); assert "/api/reports/route" in str(exc_info.value.detail)

def test_analytics_without_unsupported_filters_still_delegates(monkeypatch:pytest.MonkeyPatch)->None:
    captured={}
    def fake_get_analytics(view,from_date,to_date,train_type,station,days): captured.update(view=view,from_date=from_date,to_date=to_date,train_type=train_type,station=station,days=days); return {"view":view,"data":[]}
    monkeypatch.setattr(stats.stats_service,"get_analytics",fake_get_analytics); monkeypatch.setattr(stats.stats_presenter,"present_analytics",lambda payload:payload); result=stats.get_analytics(view="delay_by_hour",station="Gent-Sint-Pieters",days=14); assert result=={"view":"delay_by_hour","data":[]}; assert captured=={"view":"delay_by_hour","from_date":None,"to_date":None,"train_type":None,"station":"Gent-Sint-Pieters","days":14}

@pytest.mark.parametrize("filter_kwargs",[{"station":"Brussel-Zuid"},{"train_id":"IC 1832"}])
def test_couplings_rejects_unsupported_filters(filter_kwargs:dict[str,str])->None:
    with pytest.raises(HTTPException) as exc_info: stats.get_couplings(**filter_kwargs)
    assert exc_info.value.status_code==422; assert "/api/couplings" in str(exc_info.value.detail)

def test_couplings_without_filters_still_delegates(monkeypatch:pytest.MonkeyPatch)->None:
    captured={}
    def fake_get_couplings(days:int): captured["days"]=days; return {"hotspots":[],"count":0}
    monkeypatch.setattr(stats.stats_service,"get_couplings",fake_get_couplings); monkeypatch.setattr(stats.stats_presenter,"present_couplings",lambda payload:payload); result=stats.get_couplings(days=21); assert result=={"hotspots":[],"count":0}; assert captured=={"days":21}
