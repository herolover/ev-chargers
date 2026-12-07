"""Feed adapters: each turns one external charging-data feed into normalised `Station` objects.

An adapter is a module with:
  NAME              short unique name (used for its cache file and in logs)
  fetch()           downloads the feed and returns list[stations.model.Station]
  REFRESH_SECONDS   optional: refresh less often than the server-wide interval
  lookup_status(id) optional: for feeds without bulk status, one charging point's live status
                    -> model.Point; stations list the ids in status_lookup_ids

To add a feed: write a module here and add it to ALL.
"""
from . import chargy, eco_movement_be, eco_movement_lu, ndw

ALL = [ndw, chargy, eco_movement_lu] + ([eco_movement_be] if eco_movement_be.TOKEN else [])
BY_NAME = {feed.NAME: feed for feed in ALL}
