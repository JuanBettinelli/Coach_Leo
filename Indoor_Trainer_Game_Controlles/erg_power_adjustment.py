"""Shared manual ERG target adjustment controlled by Zwift Click."""

from __future__ import annotations


class ErgPowerAdjustment:
    def __init__(self, step_percent: int = 1, minimum_watts: int = 0, maximum_watts: int = 1000):
        self.step_percent = step_percent
        self.minimum_watts = minimum_watts
        self.maximum_watts = maximum_watts
        self.intensity_percent = 100

    def target(self, base_watts: int) -> int:
        scaled = round(int(base_watts) * self.intensity_percent / 100)
        return max(self.minimum_watts, min(self.maximum_watts, scaled))

    def change(self, direction: int, base_watts: int | None = None, *, announce: bool = True) -> int | None:
        previous_percent = self.intensity_percent
        self.intensity_percent += self.step_percent if direction > 0 else -self.step_percent
        if base_watts is not None:
            if self.target(base_watts) == self.target_at(base_watts, previous_percent):
                self.intensity_percent = previous_percent
                if announce:
                    print(f"ERG target unchanged: safety limit reached ({self.target(base_watts)} W)")
                return None
        if base_watts is None:
            if announce:
                print(f"Workout intensity: {self.intensity_percent}%")
            return None
        target = self.target(base_watts)
        if announce:
            print(f"Workout intensity adjusted to {self.intensity_percent}% ({target} W for this step)")
        return target

    def target_at(self, base_watts: int, percent: int) -> int:
        scaled = round(int(base_watts) * percent / 100)
        return max(self.minimum_watts, min(self.maximum_watts, scaled))
