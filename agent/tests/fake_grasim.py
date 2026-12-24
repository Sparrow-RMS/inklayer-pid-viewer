"""An in-memory Grasim with the methods of grasim.client.Client. Hazop 7, working revision 70."""
from hazop_agent.grasim.assumptions import CHILDREN
from hazop_agent.grasim.client import GrasimError
from hazop_agent.grasim.sync import CHILD_OF, KINDS

LOST = 'lost'  # fail[...] = LOST: the change happens, the answer does not arrive
# As the Swagger has them: create answers and /detail give these ids as objects, and PATCH takes no null for them.
REFS = {'hazopParameterId': 'hazopParameter', 'hazopGuidewordId': 'hazopGuideword', 'responsibleUserId': 'responsibleUser'}
NOT_NULL = ('hazopParameterId', 'responsibleUserId', 'residualSeverity', 'residualProbability', 'targetDate')
# A deviation's text is built on create, and again when one of these changes and no text is sent.
BUILT_FROM = ('hazopParameterId', 'hazopGuidewordId', 'description')


def built(row):
    return 'built by Grasim from ' + ', '.join(str(row.get(k)) for k in BUILT_FROM)


def _dto(row):
    return {REFS.get(k, k): ({'id': v} if k in REFS and v is not None else v) for k, v in row.items() if k != '_parent'}


class FakeGrasim:
    def __init__(self):
        self.rows = {k: {} for k in KINDS}
        self.files, self.calls, self.fail, self.last_id = {}, [], {}, 1000
        self.patches = []
        self.revision = {'id': 70, 'name': 'Rev-01', 'status': 'Draft'}
        self.owned = set()  # Grasim user ids assigned as Owner of Hazop 7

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
        return _dto(self._do('create', kind, lambda: self.add(kind, parent, **body, **({'deviation': built(body)} if kind == 'deviation' else {}))))

    def update(self, ref, kind, parent, item, body):
        assert self.rows[kind][item]['_parent'] == parent
        if any(k in body and body[k] is None for k in NOT_NULL):
            raise GrasimError('Grasim answered 400: null', 400)
        self.patches.append((kind, dict(body)))
        def change():
            row = self.rows[kind][item]
            rebuild = kind == 'deviation' and 'deviation' not in body and any(k in body and body[k] != row.get(k) for k in BUILT_FROM)
            row.update(body)
            if rebuild:
                row['deviation'] = built(row)
        self._do('update', kind, change)

    def delete(self, ref, kind, parent, item):
        if item not in self.rows[kind]:  # as Grasim does
            raise GrasimError('Grasim answered 404', 404)
        assert self.rows[kind][item]['_parent'] == parent
        self._do('delete', kind, lambda: self._remove(kind, item))

    def _remove(self, kind, item):
        del self.rows[kind][item]
        if child := CHILD_OF.get(kind):
            for gid in [g for g, r in self.rows[child].items() if r['_parent'] == item]:
                self._remove(child, gid)

    def _nested(self, kind, parent):
        return [{**_dto(r), **({CHILDREN[kind]: self._nested(CHILD_OF[kind], r['id'])} if kind in CHILDREN else {})}
                for r in self.rows[kind].values() if r['_parent'] == parent]

    def detail(self, hazop_id):
        return self._do('get', 'detail', lambda: {'id': hazop_id, 'name': 'HAZOP-7', 'currentRevisionDetail': {**self.revision, 'hazopNodes': self._nested('node', 0)}})

    def owners(self, hazop_id):
        return self._do('get', 'owners', lambda: set(self.owned) if hazop_id == 7 else set())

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
