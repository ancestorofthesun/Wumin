"""Which part of a Forge job is running right now.

Forge reports one progress state for a whole job. What it covers was measured on the real setup
(tests/data/forge_progress_adetailer.json):

  - job_no 0 is the image itself (with hires fix, its sampling restarts once for the second pass);
  - with Face & Hands, ADetailer runs *after* the image: it looks for faces, adds one inpaint pass per face it found
    (raising job_count by that number), then does the same for hands. Each pass is a full, shorter sampling run
    (30 steps x 0.4 = 13 steps). 2 faces + 4 hands = 6 extra passes;
  - Forge's own 'progress' fraction and 'eta_relative' jump backwards whenever job_count grows, so neither can be
    used as an overall percentage.

So Wumin reports the phase, which pass of how many *found so far*, and the steps of that pass. It never invents an
overall percentage.
"""

from __future__ import annotations


class PhaseTracker:
    def __init__(self, *, hires: bool = False, refine: dict | None = None, inpaint: bool = False):
        self.hires = bool(hires)
        self.inpaint = bool(inpaint)
        self.groups_wanted = [g for g in ("faces", "hands") if (refine or {}).get(g)]
        self.groups: list[dict] = []          # {"name", "start", "size"} in order found
        self.count = None                     # last job_count
        self.base_passes = 0                  # sampling runs seen in job 0 (2 with hires)
        self.last = (None, None)              # (job_no, step)
        self.started = False
        self.durations: dict[str, float] = {}  # seconds per phase, from the samples' timestamps
        self._prev_t = None
        self._prev_phase = None

    def update(self, ev: dict) -> dict:
        no, cnt = ev.get("job_no"), ev.get("job_count")
        step, steps = ev.get("step"), ev.get("steps")
        out = dict(ev)
        if not isinstance(no, int) or not isinstance(cnt, int):
            out.update(phase="image" if (step or 0) > 0 else "preparing")
            self._time(out)
            return out
        if self.count is not None and cnt > self.count:
            # ADetailer found areas for the next enabled part (faces first, then hands). Size the group against the
            # passes already accounted for, not the previous sample: on the real setup job_count can dip between
            # ADetailer's units and rise again, and that rise is not a new group.
            known = 1 + sum(g["size"] for g in self.groups)
            if cnt > known:
                name = self.groups_wanted[len(self.groups)] if len(self.groups) < len(self.groups_wanted) else "refine"
                self.groups.append({"name": name, "start": known, "size": cnt - known})
        self.count = cnt
        pno, pstep = self.last
        if no == 0:
            if isinstance(step, int) and step > 0:
                self.started = True
                if pno == 0 and isinstance(pstep, int) and step < pstep and self.base_passes < 2:
                    self.base_passes = 2
                elif self.base_passes == 0:
                    self.base_passes = 1
            if not self.started:
                out.update(phase="preparing")
            elif self.base_passes >= 2 and self.hires:
                out.update(phase="hires")
            else:
                out.update(phase="inpaint" if self.inpaint else "image")
        else:
            grp = next((g for g in self.groups if g["start"] <= no < g["start"] + g["size"]), None)
            if grp is None:
                # between passes: ADetailer is looking for the next part, or Forge is finishing up
                pending = [g for g in self.groups_wanted if g not in [x["name"] for x in self.groups]]
                out.update(phase="detecting" if pending else "finishing",
                           looking_for=pending[0] if pending else None)
            else:
                out.update(phase=grp["name"], pass_index=no - grp["start"] + 1, pass_count=grp["size"])
        self.last = (no, step)
        self._time(out)
        return out

    def _time(self, out: dict) -> None:
        t = out.get("t")
        if isinstance(t, (int, float)) and self._prev_t is not None and self._prev_phase:
            self.durations[self._prev_phase] = round(self.durations.get(self._prev_phase, 0.0) + (t - self._prev_t), 1)
        self._prev_t, self._prev_phase = t, out.get("phase")

    def summary(self) -> dict:
        return {"groups": [{"name": g["name"], "areas": g["size"]} for g in self.groups],
                "hires_pass": self.base_passes >= 2 and self.hires, "seconds": dict(self.durations)}
