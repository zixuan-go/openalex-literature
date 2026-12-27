"""Small cross-process request pacer for scholarly APIs."""
from __future__ import annotations

import email.utils
import fcntl
import json
import os
import random
import re
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse


def _retry(value):
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        try:
            date = email.utils.parsedate_to_datetime(str(value))
            return max(0.0, date.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return None


class Pacer:
    """Share conservative rate slots and cooldowns across local CLI processes."""

    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.state_dir / "pacing.json"
        self.lock_path = self.state_dir / "pacing.lock"
        self.lock_path.touch(mode=0o600, exist_ok=True)

    def _scopes(self, url, params):
        host = (urlparse(url).hostname or "").lower()
        p = params or {}
        if host in ("api.openalex.org","content.openalex.org"):
            scopes = [("oa-global", 1 / 30)]  # free-key shared ceiling
            if host=="content.openalex.org":return scopes+[("oa-content",1.0)]
            text = " ".join(str(p.get(k, "")) for k in ("search", "filter"))
            if sum(len(re.findall(r"\b" + op + r"\b", text, re.I)) for op in ("AND", "OR", "NOT")) > 5:
                scopes.append(("oa-broad-boolean", .5))
            if p.get("search.semantic"):
                scopes.append(("oa-semantic", 1.0))
            filt = str(p.get("filter", ""))
            values = re.findall(r"(?:topics\.id|primary_topic\.id|concepts?\.id):([^,]+)", filt, re.I)
            if any(len(x.split("|")) > 10 for x in values):
                scopes.append(("oa-wide-or-filter", 1.0))
            return scopes
        if host == "api.semanticscholar.org":
            return [("s2", 1.0)]
        if host == "api.crossref.org":
            return [("crossref", 1.0)]
        return [("other:" + (host or "unknown"), 1.0)]

    @contextmanager
    def _locked(self):
        with self.lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                state=json.loads(self.path.read_text())
            except FileNotFoundError:
                state={}
            yield state
            tmp=self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state,separators=(",",":")))
            os.chmod(tmp,0o600)
            tmp.replace(self.path)

    def acquire(self, url, params):
        scopes = self._scopes(url, params)
        while True:
            with self._locked() as state:
                now = time.time()
                entries = [state.setdefault(k, {"next": 0, "cool": 0, "interval": interval, "backoff": 0}) for k, interval in scopes]
                cool = max((x.get("cool", 0) for x in entries), default=0)
                if cool > now:
                    scope, entry = max(((k, x) for (k, _), x in zip(scopes, entries)), key=lambda pair: pair[1].get("cool", 0))
                    reason = entry.get("reason", "rate_limited")
                    return dict(status="quota_exhausted" if reason == "daily_budget" else "cooldown",
                                retry_after_s=round(cool - now, 3), rate_scope=scope, reason=reason)
                slot = max((x.get("next", 0) for x in entries), default=now)
                if slot <= now:
                    for x, (_, interval) in zip(entries, scopes):
                        x["interval"] = max(interval, x.get("interval", interval))
                        x["next"] = now + x["interval"]
                    return None
                delay = slot - now
                if delay > 15:
                    scope, _ = max(((k, x) for (k, _), x in zip(scopes, entries)), key=lambda pair: pair[1].get("next", 0))
                    return dict(status="cooldown", retry_after_s=round(delay, 3), rate_scope=scope, reason="pacing_delay")
            time.sleep(delay)

    def observe(self, url, params, response):
        status=response.status_code
        scopes=self._scopes(url,params)
        if status!=429:
            if 200<=status<300:
                with self._locked() as state:
                    for name,base in scopes:
                        entry=state.get(name)
                        if entry and entry.get("cool",0)<=time.time():
                            entry["backoff"]=0
                            entry["interval"]=max(base,entry["interval"]*.9)
            return {}
        try:body=response.json()
        except ValueError:body={}
        if not isinstance(body,dict):body={}
        reason=str(body.get("reason",""))
        if "daily_budget" in response.text:reason="daily_budget"
        target={"requests_per_second":"oa-global","daily_budget":"oa-global",
                "broad_boolean_query":"oa-broad-boolean","semantic_search":"oa-semantic",
                "wide_or_filter":"oa-wide-or-filter"}.get(reason)
        # A provider-wide 429 applies to all its queues. Never pause the other provider.
        name,base=next((scope for scope in scopes if scope[0]==target),scopes[-1])
        quota=reason=="daily_budget"
        retry=_retry(response.headers.get("Retry-After"))
        if quota and retry is None:
            retry=_retry(response.headers.get("X-RateLimit-Reset"))
            if retry is None:retry=86400
        try:limit=float(body.get("perSecondLimit",0))
        except (ValueError,TypeError):limit=0
        with self._locked() as state:
            now=time.time()
            entry=state.setdefault(name,{"next":0,"cool":0,"interval":base})
            entry["backoff"]=min(12,entry.get("backoff",0)+1)
            entry["interval"]=max(base,1/limit if limit>0 else 0, min(base*8,entry["interval"]*1.5))
            delay=max(retry or 0, max(.5,base)*2**entry["backoff"])+random.uniform(.05,.5)
            entry["cool"]=max(entry["cool"],now+delay)
            # Only store known reason codes. Response prose can contain private details.
            reason=reason if target else "rate_limited"
            entry["reason"]=reason
            delay=entry["cool"]-now
        return dict(status="quota_exhausted" if quota else "429",http_status=429,
                    retry_after_s=round(delay,3),rate_scope=name,reason=reason)
