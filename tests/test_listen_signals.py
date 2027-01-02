"""First Listen reports evidence about the saved clip without judging accuracy."""

import asyncio

import pytest
from test_astra import Provider, draft, job, tone

from server import astra, codex, listening


def version(**kw):
    return listening.Version(phase="draft", draft=astra.Draft(**draft(**kw)))


def test_diagnostics_and_old_journal(tmp_path, monkeypatch):
    fake = Provider(tmp_path)
    monkeypatch.setattr(codex, "connection", fake.connect)
    j = job(tmp_path)
    j.test = True
    assert j.public()["passages"][0]["signals"] is None
    asyncio.run(listening.Journal(j, tmp_path).run())
    saved = listening.Job.model_validate_json((tmp_path / "job.json").read_bytes())
    assert saved.state == "complete"
    assert saved.public()["test"] is True
    assert saved.public()["passages"][0]["signals"] == dict(
        checked=True, stable=False, timing=None, matched=None, compared=None, reassigned=None
    )
    old = saved.model_dump()
    del old["test"]
    for v in old["passages"][0]["readers"][0]["versions"]:
        del v["checked"]
    reopened = listening.Job.model_validate(old).public()
    assert reopened["test"] is False
    assert reopened["passages"][0]["signals"]["checked"] is False


def test_wait_for_all_readers_and_preserve_initial_comparison(tmp_path):
    j = job(tmp_path, "meticulous", 3)
    a, b, c = j.passages[0].readers
    a.versions.append(version(notes=[tone(), tone(staff=1)]))
    b.versions.append(version(notes=[tone(start=0.33, staff=1, cents=10, voice=2)]))
    assert j.public()["passages"][0]["signals"] is None
    c.versions.append(version(notes=[tone(), tone(staff=2), tone(pitch=71)], meter="3/4"))
    initial = j.public()["passages"][0]["signals"]
    assert initial == dict(
        checked=False, stable=None, timing=False, matched=3, compared=5, reassigned=1
    )
    for r in (a, b, c):
        r.versions.append(listening.Version(phase="revise", draft=a.versions[0].draft))
    assert j.public()["passages"][0]["signals"] == dict(initial, stable=True)


@pytest.mark.parametrize(
    "other, expected",
    [({"bpm": 122.4, "first": 0.3}, True), ({"bpm": 117.59}, False), ({"first": 0.301}, False)],
)
def test_independent_timing_bounds(other, expected):
    a = version(first=0.2)
    b = version(**{"first": 0.2, **other}, notes=[tone(start=0.331)])
    p = listening.Passage(start=0, end=2, readers=[listening.Reader(versions=[v]) for v in (a, b)])
    signals = p.signals()
    assert signals["timing"] is expected
    assert signals["matched"] == 0
    assert signals["compared"] == 1
