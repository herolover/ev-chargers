"""Feed adapters: each turns one external charging-data feed into normalised `Station` objects.

An adapter is a module with:
  NAME     short unique name (used for its cache file and in logs)
  fetch()  downloads the feed and returns list[stations.model.Station]

To add a feed: write a module here and add it to ALL.
"""
from . import chargy, eco_movement, ndw

ALL = [ndw, chargy, eco_movement]
