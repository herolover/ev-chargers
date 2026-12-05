"""Source adapters: each turns one external feed into normalised `model.Station` objects.

An adapter is a module with:
  NAME     short unique name (used for its cache file and in logs)
  fetch()  downloads the feed and returns list[model.Station]
"""
from . import chargy, eco_movement, ndw

ALL = [ndw, chargy, eco_movement]
