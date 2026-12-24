"""The HTTP calls to Grasim. ref = (hazop_id, revision_id); kind is node, deviation, cause or recommendation."""
from datetime import datetime, timezone

import httpx

from . import base_url
from .assumptions import REFUSED

SIGN_IN = 'Sign in again to reach Grasim.'
RENEW_FAILED = 'Grasim could not renew the sign-in. Try again.'

_PATHS = {'node': 'nodes', 'deviation': 'nodes/{parent}/deviations', 'cause': 'deviations/{parent}/causes',
          'recommendation': 'causes/{parent}/recommendations'}


class GrasimError(Exception):
    """str() is safe to show. status None: no answer, so the change may or may not have happened; unsent: no connection was made."""
    def __init__(self, message, status=None, unsent=False):
        super().__init__(message)
        self.status, self.unsent = status, unsent

    @property
    def refused(self):
        return self.status in REFUSED

    @property
    def not_made(self):
        """The change certainly did not happen."""
        return self.unsent or (self.status is not None and self.status < 500)


class SignInNeeded(GrasimError):
    def __init__(self, message=SIGN_IN):
        super().__init__(message, 401)


def _problem(response):
    try:
        body = response.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    errors = body.get('errors')
    if isinstance(errors, dict):
        text = '; '.join(str(m) for v in errors.values() for m in (v if isinstance(v, list) else [v]))
    else:
        text = str(body.get('detail') or body.get('title') or '')
    return f'Grasim answered {response.status_code}' + (f': {text[:300]}' if text else '')


class Client:
    """token: a function returning a valid access token, asked before every call. timeout: seconds, when the default is too long.
    rejected: told of a token Grasim answered 401 to, when token() can then give another; the call is sent once more."""
    def __init__(self, token=None, transport=None, rejected=None, timeout=None):
        self._token, self._rejected = token, rejected
        self._http = httpx.Client(base_url=base_url(), timeout=timeout or httpx.Timeout(30.0, read=120.0), transport=transport)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._http.close()

    def _call(self, method, path, headers=None, **kw):
        headers = dict(headers or {})
        for again in (bool(self._rejected), False):
            if self._token:
                token = self._token()
                headers['Authorization'] = f'Bearer {token}'
            try:
                response = self._http.request(method, path, headers=headers, **kw)
            except httpx.HTTPError as err:
                unsent = isinstance(err, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))
                raise GrasimError('Grasim could not be reached. Try again.', unsent=unsent) from None
            if response.status_code != 401 or not again:
                break
            self._rejected(token)
        if response.status_code == 401:
            raise SignInNeeded()
        if response.status_code >= 300:
            raise GrasimError(_problem(response), response.status_code)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise GrasimError('Grasim sent an answer we could not read.') from None

    def refresh(self, refresh_token):
        """-> (access token, when it ends, the refresh token replacing this one or None). SignInNeeded when Grasim refuses.
        Any failure here means the call that wanted the token was never made (unsent)."""
        try:
            body = self._call('POST', '/auth/refresh', params={'useCookies': 'false'}, json={'refreshToken': refresh_token})
        except GrasimError as err:
            if err.status in (400, 401, 403, 422):
                raise SignInNeeded() from None
            raise GrasimError(RENEW_FAILED, unsent=True) from None  # a fixed text: an answer about a token may quote it
        body = body if isinstance(body, dict) else {}
        access, replaced = body.get('accessToken') or body, body.get('refreshToken')  # the Swagger shows a bare access token
        if not access.get('token'):
            raise GrasimError(RENEW_FAILED, unsent=True)
        try:
            ends = datetime.fromisoformat(access['expiresAt'])
        except (KeyError, TypeError, ValueError):
            ends = datetime.now(timezone.utc)  # unknown: use it now and ask again next time
        ends = ends if ends.tzinfo else ends.replace(tzinfo=timezone.utc)
        return access['token'], ends, replaced.get('token') if isinstance(replaced, dict) else replaced

    def profile(self):
        return self._call('GET', '/profile')

    def owners(self, hazop_id):
        """The Grasim user ids assigned as Owner of this Hazop."""
        body = self._call('GET', f'/resources/{hazop_id}/assignments', params={'resourceType': 'Hazop', 'Filter': 'workflowRole=Owner'})
        rows = body.get('data') if isinstance(body, dict) else body
        return {r['appUser']['id'] for r in rows or [] if r.get('workflowRole') == 'Owner' and r.get('appUser')}

    def hazops(self, page, page_size):
        return self._call('GET', '/hazops', params={'Page': page, 'PageSize': page_size})

    def detail(self, hazop_id):
        return self._call('GET', f'/hazops/{hazop_id}/detail')

    def parameters(self):
        return self._call('GET', '/hazop/parameters', params={'Page': 1, 'PageSize': 1000})['data'] or []

    def _path(self, ref, kind, parent, item=None):
        path = f'/hazops/{ref[0]}/revisions/{ref[1]}/' + _PATHS[kind].format(parent=parent)
        return path if item is None else f'{path}/{item}'

    def create(self, ref, kind, parent, body):
        return self._call('POST', self._path(ref, kind, parent), json=body)

    def update(self, ref, kind, parent, item, body):
        self._call('PATCH', self._path(ref, kind, parent, item), json=body,
                   headers={'Content-Type': 'application/merge-patch+json'})

    def delete(self, ref, kind, parent, item):
        self._call('DELETE', self._path(ref, kind, parent, item))

    def attach(self, hazop_id, name, data, mime, category):
        """Uploads a file and attaches it; returns the attachment."""
        file = self._call('POST', '/files', files={'file': (name, data, mime)})
        return self._call('POST', f'/hazops/{hazop_id}/attachments', json=[{'fileId': file['id'], 'category': category}])[0]

    def detach(self, hazop_id, attachment_id):
        self._call('DELETE', f'/hazops/{hazop_id}/attachments', json=[attachment_id])
