"""Acoustic events before notation. Time is always in seconds from the source."""

from dataclasses import dataclass


@dataclass
class Hit:
    start: float
    end: float
    pitch: int
    track: str
    confidence: float
    velocity: int = 80
    technique: str = ""
    cents: float = 0.0
    voice: int = 1
