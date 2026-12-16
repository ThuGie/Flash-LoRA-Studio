# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Which layers of a model can do without gradient checkpointing, chosen again before every step from the memory that is free.

Under checkpointing a layer's intermediate results are thrown away and computed a second time on the way back: little
memory, more time. Here every layer is checkpointed until it is known how much memory a step takes; from then on as many
layers as fit keep their results and are computed once. The numbers the training sees are the same either way.

Nothing is assumed about the card or the model: what a layer holds is measured while it is computed, what the rest of a
step needs is read after the steps in which every layer was checkpointed.
"""
import os, subprocess, time

import torch
from torch.utils.checkpoint import checkpoint

MARGIN = int(2.5 * 2**30)          # left free for what the estimate misses and for what other programs may ask meanwhile
UNSEEN = int(1.5 * 2**30)          # what a step may take more when fewer layers are kept than when it was measured
LOOK_EVERY = 10.0                  # seconds between two looks at what the other programs are using
SLOW, REST = 2.0, 60.0             # a step this many times slower than usual: all layers checkpointed for this many seconds
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def taken_by_others():
    """Bytes of the card in use outside this process's own store, or None if it cannot be told.

    On Windows PyTorch's own figure leaves out the memory the other programs hold, so nvidia-smi is asked there.
    """
    own = torch.cuda.memory_reserved()
    if os.name != 'nt':
        free, total = torch.cuda.mem_get_info()
        return max(0, total - free - own)
    try:
        uuid = str(torch.cuda.get_device_properties(0).uuid)
        out = subprocess.run(['nvidia-smi', '-i', uuid if uuid.startswith('GPU-') else f'GPU-{uuid}', '--query-gpu=memory.used',
                              '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW)
        return max(0, int(float(out.stdout.strip().splitlines()[0]) * 2**20) - own)
    except Exception:
        return None


class Checkpointing:
    """The choice for one model. Around every step: plan(rows), the step itself, done(). rows: the sequence's length."""

    def __init__(self, layers, mode='auto'):
        self.layers, self.auto = layers, mode != 'full'
        self.keep = 0              # how many layers, counted from the last, are computed once
        self.held = {}             # layer -> bytes it holds for the way back, for every row
        self.floor = {}            # rows -> bytes a step with every layer checkpointed took beyond the model
        self.extra = 0             # more room to leave, learned when a step took more than expected
        self.peak = self.reserved = 0
        self.rows = self.base = 0
        self._others, self._looked, self._judged = None, None, False
        self._began, self._usual, self._rest, self._until = None, None, REST, 0.0

    # ---- inside the model
    def run(self, index, step, hidden):
        """One layer, with or without checkpointing. step(hidden) computes it."""
        if index >= self.layers - self.keep:
            return self._measured(index, step, hidden)
        again = False

        def layer(x):
            nonlocal again
            if again:              # the second time, on the way back: its results are held now
                return self._measured(index, step, x)
            again = True
            return step(x)
        return checkpoint(layer, hidden, use_reentrant=False)

    def _measured(self, index, step, hidden):
        before = torch.cuda.memory_allocated()
        try:
            return step(hidden)
        finally:                   # PyTorch leaves a recomputed layer with an exception as soon as it has what it needs
            held = (torch.cuda.memory_allocated() - before) / hidden.shape[1]
            self.held[index] = max(self.held.get(index, 0), held)

    # ---- around a step
    def room(self):
        """Bytes this process may hold in all, or None if it cannot be told."""
        if self._looked is None or time.time() - self._looked > LOOK_EVERY:
            self._others, self._looked = taken_by_others(), time.time()
        if self._others is None:
            return None
        return torch.cuda.get_device_properties(0).total_memory - self._others - MARGIN - self.extra

    def needed(self, rows):
        """Bytes beyond the model a step takes with every layer checkpointed: it grows in a straight line with the length."""
        below, above = [r for r in self.floor if r <= rows], [r for r in self.floor if r >= rows]
        if not below:
            return self.floor[min(above)]
        low = max(below)
        if not above:
            return self.floor[low] * rows / low            # longer than any seen: more than it will take
        high = min(above)
        part = (rows - low) / (high - low) if high > low else 0
        return self.floor[low] + (self.floor[high] - self.floor[low]) * part

    def plan(self, rows, full=False):
        """Choose for a step of this length. Call it with PyTorch's store emptied. full: checkpoint every layer."""
        torch.cuda.reset_peak_memory_stats()
        self.rows, self.base, self.keep, self._judged = rows, torch.cuda.memory_reserved(), 0, False
        self._began = time.time()
        if full or not self.auto or not self.floor or self._began < self._until:
            return 0
        room = self.room()
        if room is None:
            return 0
        room -= self.base + self.needed(rows)
        for index in reversed(range(self.layers)):          # the last layers give their memory back first
            if index not in self.held:                      # nothing before it is being trained: it holds nothing back
                break
            room -= self.held[index] * rows
            if room < 0:
                break
            self.keep += 1
        return self.keep

    def done(self):
        """After a step that went well: what it really took."""
        reserved = torch.cuda.max_memory_reserved()
        self.peak, self.reserved = max(self.peak, torch.cuda.max_memory_allocated()), max(self.reserved, reserved)
        if not self.auto:
            return
        self._pace()
        if not self.keep:
            self.floor[self.rows] = max(self.floor.get(self.rows, 0), reserved - self.base)
            return
        # With some layers kept the rest of the step takes at most this much, which may be less than was thought
        rest = reserved - self.base - sum(self.held[i] for i in range(self.layers - self.keep, self.layers)) * self.rows
        self.floor[self.rows] = min(self.needed(self.rows), max(0, rest) + UNSEEN)
        if not self._judged:
            room = self.room()
            over = reserved - (room + MARGIN + self.extra) if room is not None else 0
            if over > 0:           # past the card's memory, which on Windows is not an error but very slow
                self.extra += over
                self._judged = True

    def _pace(self):
        """Notice a step that took far longer than usual. On Windows that is what it looks like when another program has
        asked for memory meanwhile and the two no longer fit: some of it goes to the much slower main memory, and the card's
        figures no longer tell how much is missing. The next steps then take as little as they can, longer each time."""
        if self._began is None:
            return
        torch.cuda.synchronize()
        took, self._began = (time.time() - self._began) / self.rows, None
        if self._usual is None or took < self._usual:
            self._usual = took
        elif took > SLOW * self._usual and self.keep:
            self._until, self._looked = time.time() + self._rest, None
            self._rest *= 2

    @property
    def slowed(self):
        """Whether a slow step has just asked for less memory than the layers kept now take."""
        return self.keep > 0 and time.time() < self._until

    def failed(self):
        """After a step that ran out of memory: leave more room from now on."""
        self.extra += MARGIN
        self._looked = None
