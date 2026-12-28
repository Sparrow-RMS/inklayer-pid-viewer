"""Maps between the harness agent's ids and the pipeline's ids."""
from dataclasses import dataclass, field


@dataclass
class IdMap:
    _e2a: dict = field(default_factory=dict)
    _a2e: dict = field(default_factory=dict)
    _n2l: dict = field(default_factory=dict)
    _l2n: dict = field(default_factory=dict)

    @classmethod
    def from_step1(cls, step1, step3):
        m = cls()
        for page in step1.get('pages', []):
            for e in page.get('entities', []):
                if e.get('agentId'):
                    m._e2a[e['id']] = e['agentId']
                    m._a2e[e['agentId']] = e['id']
        for page in step3.get('pages', []):
            for n in page.get('nodes', []):
                local = (n.get('hazop') or {}).get('localId')
                if local:
                    m._n2l[n['id']] = local
                    m._l2n[local] = n['id']
        return m

    def entity_to_agent(self, pid):
        return self._e2a.get(pid)

    def entity_to_pipeline(self, aid):
        return self._a2e.get(aid)

    def node_to_local(self, node_id):
        return self._n2l.get(node_id)

    def node_to_pipeline(self, local_id):
        return self._l2n.get(local_id)
