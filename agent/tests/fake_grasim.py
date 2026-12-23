"""An in-memory Grasim with the methods of grasim.client.Client. Hazop 7, working revision 70."""
from hazop_agent.grasim.assumptions import CHILDREN
from hazop_agent.grasim.client import GrasimError
from hazop_agent.grasim.sync import CHILD_OF, KINDS

LOST = 'lost'  # fail[...] = LOST: the change happens, the answer does not arrive


class FakeGrasim:
    def __init__(self):
        self.rows = {k: {} for k in KINDS}
        self.files, self.calls, self.fail, self.last_id = {}, [], {}, 1000
        self.revision = {'id': 70, 'name': 'Rev-01', 'status': 'Draft'}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def _do(self, verb, kind, change):
        self.calls.append((verb, kind))
        fail = self.fail.get((verb, kind))
        if fail is not None and fail != LOST:
            raise fail
        out = change()
        if fail == LOST:
            del self.fail[verb, kind]
            raise GrasimError('Grasim could not be reached. Try again.')
        return out

    def add(self, kind, parent=0, **body):
        self.last_id += 1
        self.rows[kind][self.last_id] = {'id': self.last_id, '_parent': parent, **body}
        return self.rows[kind][self.last_id]

    def create(self, ref, kind, parent, body):
        assert ref == (7, 70) and (kind == 'node' or parent in self.rows[KINDS[KINDS.index(kind) - 1]])
        assert None not in body.values() and 'deviation' not in body
        return dict(self._do('create', kind, lambda: self.add(kind, parent, **body, **({'deviation': 'built by Grasim'} if kind == 'deviation' else {}))))

    def update(self, ref, kind, parent, item, body):
        assert self.rows[kind][item]['_parent'] == parent
        self._do('update', kind, lambda: self.rows[kind][item].update(body))

    def delete(self, ref, kind, parent, item):
        assert self.rows[kind][item]['_parent'] == parent
        self._do('delete', kind, lambda: self._remove(kind, item))

    def _remove(self, kind, item):
        del self.rows[kind][item]
        if child := CHILD_OF.get(kind):
            for gid in [g for g, r in self.rows[child].items() if r['_parent'] == item]:
                self._remove(child, gid)

    def _nested(self, kind, parent):
        return [{**{k: v for k, v in r.items() if k != '_parent'}, **({CHILDREN[kind]: self._nested(CHILD_OF[kind], r['id'])} if kind in CHILDREN else {})}
                for r in self.rows[kind].values() if r['_parent'] == parent]

    def detail(self, hazop_id):
        return self._do('get', 'detail', lambda: {'id': hazop_id, 'name': 'HAZOP-7', 'currentRevisionDetail': {**self.revision, 'hazopNodes': self._nested('node', 0)}})

    def parameters(self):
        return [{'id': 1, 'name': 'Flow', 'hazopGuidewords': [{'id': 11, 'name': 'No'}, {'id': 12, 'name': 'More'}]},
                {'id': 2, 'name': 'Pressure', 'hazopGuidewords': [{'id': 21, 'name': 'More'}]}]

    def hazops(self, page, page_size):
        return {'count': 1, 'data': [{'resource': {'id': 7, 'name': 'HAZOP-7', 'hazopPid': {'number': 'PID-1'}, 'site': {'name': 'Nagda'},
                                                    'department': None, 'workflowState': 'InProgress', 'currentRevision': {'id': 70, 'name': 'Rev-01'}}}]}

    def attach(self, hazop_id, name, data, mime, category):
        def change():
            self.last_id += 1
            self.files[self.last_id] = (name, data, category)
            return {'id': self.last_id}
        return self._do('create', 'file', change)

    def detach(self, hazop_id, attachment_id):
        self._do('delete', 'file', lambda: self.files.pop(attachment_id))

    def texts(self, kind):
        return sorted(r['description'] for r in self.rows[kind].values())

    def writes(self):
        """The writes since the last call."""
        out, self.calls = [c for c in self.calls if c[0] != 'get'], []
        return out
