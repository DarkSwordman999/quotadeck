"""Conservative quota availability: known remainder is not guaranteed API access."""
from dataclasses import dataclass
from collections import defaultdict


def quota_state(snapshot, metrics, now=None):
    """Any exhausted current window blocks a scope. Unknown stays unknown."""
    quotas=[m for m in metrics if m.kind=="quota"]
    if snapshot is None or snapshot.stale or snapshot.status!="ok" or not quotas:
        return "unknown"
    current=[m for m in quotas if not m.expired(now)]
    if any(m.remaining is not None and m.remaining<=0 for m in current):
        return "exhausted"
    if len(current)!=len(quotas) or any(m.remaining is None for m in current):
        return "unknown"
    return "remaining" if all(m.remaining>0 for m in current) else "unknown"


def scoped_model_quotas(snapshot,row):
    """Only explicit model scope; never assign account/catalog limits to models."""
    scope=(row.provider_id+"/"+row.model) if row.provider_id else None
    if not scope:return []
    return [m for m in snapshot.metrics if m.kind=="quota" and m.scope==scope]


@dataclass(frozen=True)
class QuotaAvailability:
    remaining: tuple
    exhausted: tuple
    unknown: tuple
    remaining_models: tuple
    exhausted_models: tuple
    unknown_model_count: int
    known_windows: int
    exhausted_windows: int
    unknown_windows: int

    @property
    def all_confirmed_exhausted(self):
        return self.known_windows>0 and self.known_windows==self.exhausted_windows

    @property
    def fully_exhausted(self):
        return self.all_confirmed_exhausted and not self.unknown and not self.unknown_model_count and not self.unknown_windows


def summarize(snapshots,enabled,names,now=None):
    remaining=[];exhausted=[];unknown=[]
    available_models=[];blocked_models=[];unknown_models=0
    known_windows=exhausted_windows=unknown_windows=0
    buckets={"remaining":remaining,"exhausted":exhausted,"unknown":unknown}
    for key,on in enabled.items():
        if not on:continue
        snap=snapshots.get(key)
        name=names.get(key,key)
        if snap is None:
            unknown.append(name)
            continue
        groups=defaultdict(list)
        for metric in snap.metrics:
            if metric.kind=="quota":
                groups[metric.scope].append(metric)
                if snap.stale or snap.status!="ok" or metric.expired(now) or metric.remaining is None:
                    unknown_windows+=1
                else:
                    known_windows+=1
                    exhausted_windows+=metric.remaining<=0
        if not groups:
            unknown.append(name)
        for scope,metrics in groups.items():
            state=quota_state(snap,metrics,now)
            label=name if scope in {"account","codex","key"} else name+" · "+scope
            buckets[state].append(label)
        # A model is specifically identified only by an exact provider/model scope.
        for row in snap.models:
            if row.status not in {"catalog","active"}:continue
            state=quota_state(snap,scoped_model_quotas(snap,row),now)
            label=row.provider+" / "+row.model
            if state=="remaining":available_models.append(label)
            elif state=="exhausted":blocked_models.append(label)
            else:unknown_models+=1
    return QuotaAvailability(tuple(remaining),tuple(exhausted),tuple(unknown),
                             tuple(available_models),tuple(blocked_models),unknown_models,known_windows,exhausted_windows,unknown_windows)
