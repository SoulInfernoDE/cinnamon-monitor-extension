"""Background thread for slow i2c transfers, results go to the GLib main loop."""

import atexit
import collections
import logging
import threading

from gi.repository import GLib

log = logging.getLogger(__name__)


class Worker:
    """Runs jobs one after another.

    A job with a key replaces a still waiting job with the same key, so a moving
    slider never queues up more than its newest value.
    """

    def __init__(self):
        self._jobs = collections.OrderedDict()
        self._count = 0
        self._busy = False
        self._cond = threading.Condition()
        threading.Thread(target=self._run, name="monitor-ddc", daemon=True).start()
        # Closing the window right after moving a slider must not lose the value
        atexit.register(self.flush, 3.0)

    def submit(self, job, done=None, key=None):
        """Run job() in the thread, then done(result, error) in the main loop."""
        with self._cond:
            if key is None:
                self._count += 1
                key = self._count
            self._jobs[key] = (job, done)
            self._cond.notify_all()

    def pending(self, key):
        with self._cond:
            return key in self._jobs

    def flush(self, timeout):
        """Wait until everything submitted has been done."""
        with self._cond:
            self._cond.wait_for(lambda: not self._jobs and not self._busy, timeout)

    def _run(self):
        while True:
            with self._cond:
                self._busy = False
                self._cond.notify_all()
                while not self._jobs:
                    self._cond.wait()
                _key, (job, done) = self._jobs.popitem(last=False)
                self._busy = True
            result = error = None
            try:
                result = job()
            except Exception as e:
                log.warning("%s", e)
                error = e
            if done:
                GLib.idle_add(self._finish, done, result, error)

    @staticmethod
    def _finish(done, result, error):
        done(result, error)
        return False
