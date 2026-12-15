"""Seeds a finished drawing into a throwaway organisation. Usage: python seed.py <data dir> <source job dir> <out json>"""
import json, os, shutil, sys
from pathlib import Path
os.environ['PIPELINE_JOBS_DIR'] = sys.argv[1]
from hazop_agent.auth import create_tenant, list_tenants
from hazop_agent.pipeline import jobs
src = Path(sys.argv[2]); data = (src / 'source.pdf').read_bytes(); name = 'seed-d1.pdf'
suffix = os.urandom(3).hex(); org, admin = f'Seed Org {suffix}', f'seed-admin-{suffix}@example.com'
tid = create_tenant(org, 'op1@test.local', admin, 'long-enough-password')
tid = tid if isinstance(tid, str) else next(t['id'] for t in list_tenants() if t['name'] == org)
job_id = jobs.job_id_for(name, data)
dest = jobs.tenant_root(tid) / job_id
dest.mkdir(parents=True)
for f in src.iterdir():
    if f.is_file(): shutil.copy2(f, dest / f.name)
m = json.loads((dest / 'job.json').read_text()); m.update(jobId=job_id, fileName=name)
(dest / 'job.json').write_text(json.dumps(m, indent=2))
Path(sys.argv[3]).write_text(json.dumps({'org': org, 'admin': admin, 'tenantId': tid, 'jobId': job_id, 'pdf': str(dest / 'source.pdf')}))
print(open(sys.argv[3]).read())
