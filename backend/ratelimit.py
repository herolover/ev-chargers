"""Per-client rate limiting with token buckets (in memory, thread-safe).

Each client (IP address) has a bucket of `burst` tokens that refills at `per_second`.
A request takes a token; with none left it is refused until the bucket refills.
"""
import threading
import time

MAX_TRACKED_CLIENTS = 10_000  # bounds memory if many different IPs show up


class RateLimiter:
    def __init__(self, burst, per_second):
        self.burst, self.per_second = burst, per_second
        self.buckets = {}  # client -> (tokens, last update time)
        self.lock = threading.Lock()

    def allow(self, client):
        """Takes a token for this client; returns False if it has none left."""
        now = time.monotonic()
        with self.lock:
            tokens = self._tokens(client, now)
            if tokens < 1:
                self.buckets[client] = (tokens, now)
                return False
            self.buckets[client] = (tokens - 1, now)
            if len(self.buckets) > MAX_TRACKED_CLIENTS:
                self._forget_idle(now)
            return True

    def retry_after(self, client):
        """Seconds until this client gets a token again."""
        with self.lock:
            tokens = self._tokens(client, time.monotonic())
        return max(1, int((1 - tokens) / self.per_second) + 1)

    def _tokens(self, client, now):
        tokens, updated = self.buckets.get(client, (self.burst, now))
        return min(self.burst, tokens + (now - updated) * self.per_second)

    def _forget_idle(self, now):
        # Clients whose bucket has refilled completely behave like new ones: drop them.
        full = [c for c in self.buckets if self._tokens(c, now) >= self.burst]
        for client in full:
            del self.buckets[client]
