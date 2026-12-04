"""Atomic candidate preparation, bounded history and save-point tracking."""


class Editor:
    def __init__(self, document):
        self.document = document
        self._undo = []
        self._redo = []
        self._state = 0
        self._serial = 0
        self._saved = 0

    @property
    def dirty(self):
        return self._state != self._saved

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)

    def mark_saved(self):
        self._saved = self._state

    def execute(self, command, prepare=None):
        candidate = command.apply(self.document)
        if (
            candidate.placements == self.document.placements
            and candidate.routes == self.document.routes
            and candidate.shapes == self.document.shapes
            and candidate.overrides == self.document.overrides
            and candidate.vias == self.document.vias
        ):
            return None
        prepared = prepare(candidate) if prepare else None
        self._undo.append((self.document, self._state, command.label))
        self._undo = self._undo[-100:]
        self._redo.clear()
        self._serial += 1
        self._state = self._serial
        self.document = candidate
        return prepared

    def _travel(self, source, destination, prepare):
        if not source:
            return None
        document, state, label = source[-1]
        candidate = document.with_changes()
        candidate.revision = self.document.revision + 1
        prepared = prepare(candidate) if prepare else None
        source.pop()
        destination.append((self.document, self._state, label))
        self.document, self._state = candidate, state
        return prepared

    def undo(self, prepare=None):
        return self._travel(self._undo, self._redo, prepare)

    def redo(self, prepare=None):
        return self._travel(self._redo, self._undo, prepare)
