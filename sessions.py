from asyncio import Lock
from collections import OrderedDict, deque
from time import monotonic

TURN_LIMIT = 6
SESSION_TTL = 60 * 60
EVENT_TTL = 24 * 60 * 60
EVENT_LIMIT = 4096


class Sessions:
    def __init__(self):
        self.history = {}
        self.active = set()
        # TODO: Keep the delivery ledger across restarts before moving beyond the sandbox.
        self.completed = OrderedDict()
        self.locks = {}

    def lock(self, sender):
        return self.locks.setdefault(sender, Lock())

    def recent(self, sender):
        entry = self.history.get(sender)
        if entry and monotonic() - entry[0] < SESSION_TTL:
            return tuple(entry[1])
        self.clear(sender)
        return ()

    def save(self, sender, user, reply):
        turns = deque(self.recent(sender), maxlen=TURN_LIMIT)
        turns.append((user, reply))
        self.history[sender] = (monotonic(), turns)

    def clear(self, sender):
        self.history.pop(sender, None)

    def reserve(self, event):
        now = monotonic()
        for sender, (updated, _turns) in list(self.history.items()):
            if now - updated >= SESSION_TTL:
                self.clear(sender)
        while self.completed and now - next(iter(self.completed.values())) >= EVENT_TTL:
            self.completed.popitem(last=False)
        if event in self.active or event in self.completed:
            return False
        if len(self.active) + len(self.completed) >= EVENT_LIMIT:
            raise OverflowError("The delivery cache is full.")
        self.active.add(event)
        return True

    def finish(self, event, delivered):
        self.active.remove(event)
        if delivered:
            self.completed[event] = monotonic()
