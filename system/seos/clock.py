"""The time an agent, a stage or a round has. Waiting for the cluster does not count."""
import contextlib
import threading
import time


class Clock:
    def __init__(self, seconds):
        self.end, self.waited = time.time() + seconds, 0.0               # waited: seconds that did not count so far
        self._lock, self._jobs, self._since, self._ran = threading.Lock(), 0, 0.0, []

    def left(self):
        with self._lock:
            return self.end - (self._since if self._jobs else time.time())

    def skip(self, seconds):
        """These seconds did not count."""
        self.end += max(0.0, seconds)
        self.waited += max(0.0, seconds)

    @contextlib.contextmanager
    def still(self):
        """Stands still while a job is under way. The job's own running time, put into the list this yields, is then taken off;
        of jobs side by side the longest."""
        with self._lock:
            if not self._jobs:
                self._since, self._ran = time.time(), []
            self._jobs, ran = self._jobs + 1, self._ran
        try:
            yield ran
        finally:
            with self._lock:
                self._jobs -= 1
                if not self._jobs:
                    self.skip(time.time() - self._since - max(ran, default=0.0))
