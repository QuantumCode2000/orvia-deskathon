"""Límite compartido también por los subagentes que corren en hilos distintos."""
import os
from collections import deque
from threading import Lock
from time import monotonic

from fastapi import HTTPException


class Window:
    def __init__(self, maximum, seconds):
        self.maximum = maximum
        self.seconds = seconds
        self.hits = deque()
        self.lock = Lock()

    def take(self):
        with self.lock:
            now = monotonic()
            while self.hits and self.hits[0] <= now - self.seconds:
                self.hits.popleft()
            if len(self.hits) >= self.maximum:
                return False
            self.hits.append(now)
            return True


budget = int(os.environ.get('ORVIA_DEMO_AI_CALLS', '0'))
calls = Window(budget, 86400) if budget > 0 else None


def reserve_call():
    if calls is not None and not calls.take():
        raise HTTPException(429, 'La demo alcanzó su límite diario de IA. Prueba más tarde.')
