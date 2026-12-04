"""Device flow, credential store, API paging and errors, releases, and local git browsing.

Uses a fake GitHub server on localhost and real temporary git repositories. Run: python tests/test_auth_api_releases_git.py
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from helpers import GIT, check, git, makeRepos

from ghx import auth, gitcli
from ghx import githubApi as api
from ghx import releases as rel

state = {'polls': 0, 'created': []}
PORT = 8765


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, obj, headers=None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        return self.rfile.read(int(self.headers.get('Content-Length') or 0))

    def do_POST(self):
        p = urlparse(self.path).path
        if p == '/login/device/code':
            self._body()
            return self._send(200, {"device_code": "dc", "user_code": "ABCD-1234",
                                    "verification_uri": "https://github.com/login/device", "interval": 0,
                                    "expires_in": 60})
        if p == '/login/oauth/access_token':
            body = parse_qs(self._body().decode())
            assert body['grant_type'][0].startswith('urn:ietf')
            state['polls'] += 1
            if state['polls'] < 2:
                return self._send(200, {"error": "authorization_pending"})
            return self._send(200, {"access_token": "gho_test"})
        if p == '/repos/o/r/releases':
            data = json.loads(self._body())
            if not data.get('tag_name'):
                return self._send(422, {"message": "tag_name missing"})
            state['created'].append(data)
            return self._send(201, {"id": 9, **data, "published_at": "2026-11-27T00:00:00Z"})
        if p == '/repos/o/r/releases/generate-notes':
            return self._send(200, {"name": "v3", "body": "* change"})
        self._send(404, {"message": "nope"})

    def do_PATCH(self):
        data = json.loads(self._body())
        return self._send(200, {"id": 1, **data})

    def do_DELETE(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == '/user':
            return self._send(200, {"login": "tester"}, {"X-OAuth-Scopes": "repo, delete_repo"})
        if p == '/repos/o/r/releases':
            q = parse_qs(u.query)
            page = int(q.get('page', ['1'])[0])
            base = f'http://127.0.0.1:{PORT}/repos/o/r/releases'
            if page == 1:
                return self._send(200, [{"id": 1, "name": "v1", "tag_name": "v1"}],
                                  {"Link": f'<{base}?page=2&per_page=100>; rel="next"'})
            return self._send(200, [{"id": 2, "name": "v2", "tag_name": "v2", "draft": True},
                                    {"id": 3, "name": "v3", "tag_name": "v3", "prerelease": True}])
        if p == '/repos/o/r/tags':
            return self._send(200, [{"name": "v2"}, {"name": "v1"}])
        if p == '/repos/o/r/releases/1':
            return self._send(200, {"id": 1, "name": "v1"})
        if p == '/repos/o/x/releases':
            return self._send(404, {"message": "Not Found"})
        if p == '/repos/o/bad/releases':
            return self._send(401, {"message": "Bad credentials"})
        self._send(404, {"message": "nope"})


srv = HTTPServer(('127.0.0.1', PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{PORT}'

# device flow
uc, uri, dc, interval, exp = auth.startDeviceFlow('cid', deviceUrl=base + '/login/device/code')
check(uc == 'ABCD-1234' and dc == 'dc', 'device code received')
tok = auth.pollForToken('cid', dc, interval, exp, tokenUrl=base + '/login/oauth/access_token', sleep=lambda s: None)
check(tok == 'gho_test' and state['polls'] == 2, 'token after pending')
try:
    auth.startDeviceFlow('', deviceUrl=base)
    raise AssertionError('missing client id accepted')
except auth.AuthError as e:
    print('missing client id ->', e)
check("delete_repo" in auth.SCOPE and "repo" in auth.SCOPE.split(), 'scope asks for repo and delete_repo')


# credential store fake backend
class Mem:
    def __init__(self): self.d = {}
    def write(self, t, v): self.d[t] = v
    def read(self, t): return self.d.get(t)
    def delete(self, t): self.d.pop(t, None)


cs = auth.CredentialStore(backend=Mem())
cs.saveToken('abc')
check(cs.loadToken() == 'abc', 'fake credential store saves')
cs.deleteToken()
check(cs.loadToken() is None, 'fake credential store deletes')

# API + pagination + errors
A = api.GitHubApi('gho_test', apiBase=base)
check(A.currentUser() == 'tester', 'current user')
check(A.tokenScopes() == {"repo", "delete_repo"}, 'token scopes read from header')
rels = rel.listReleases(A, 'o', 'r')
check([r['tag_name'] for r in rels] == ['v1', 'v2', 'v3'], 'releases follow Link paging')
check([r['tag_name'] for r in rel.listReleases(A, 'o', 'r', kind='draft')] == ['v2'], 'draft filter')
check([r['tag_name'] for r in rel.listReleases(A, 'o', 'r', kind='prerelease')] == ['v3'], 'pre-release filter')
check([r['tag_name'] for r in rel.listReleases(A, 'o', 'r', kind='published')] == ['v1'], 'published filter')
print('described:', [rel.describeRelease(r) for r in rels])
check(rel.getRelease(A, 'o', 'r', 1)['name'] == 'v1', 'get release')
created = rel.createRelease(A, 'o', 'r', tag='v3', name='Three', body='notes', draft=True)
check(state['created'][-1]['draft'] is True and created['id'] == 9, 'created draft')
check(rel.updateRelease(A, 'o', 'r', 1, name='renamed')['name'] == 'renamed', 'updated release')
rel.deleteRelease(A, 'o', 'r', 1)
check(rel.listRepoTags(A, 'o', 'r') == ['v2', 'v1'], 'tag list from GitHub')
check(rel.generateNotes(A, 'o', 'r', 'v3') == ('v3', '* change'), 'generated notes')
check(rel.formatSize(500) == '500 bytes' and rel.formatSize(2048) == '2.0 KB'
      and rel.formatSize(5 * 1024 * 1024) == '5.0 MB', 'size formatting')
for args, status in [(('o', 'x'), 404), (('o', 'bad'), 401)]:
    try:
        rel.listReleases(A, *args)
        raise AssertionError('error not raised')
    except api.ApiError as e:
        check(e.status == status, f'error {status} -> {e}')
try:
    rel.createRelease(A, 'o', 'r', tag='')
    raise AssertionError('422 not raised')
except api.ApiError as e:
    print('422 ->', e)
A2 = api.GitHubApi('t', apiBase='http://127.0.0.1:1')
try:
    A2.currentUser()
    raise AssertionError('offline not detected')
except api.ApiError as e:
    print('offline ->', e)
srv.shutdown()

# git local tests
root = makeRepos()
local = root / 'local'
print('git:', GIT)
check([e[1] for e in gitcli.listTree(GIT, local)] == ['a.txt'], 'tree at HEAD')
os.makedirs(local / 'docs', exist_ok=True)
(local / 'docs' / 'x.md').write_text('hello\n', encoding='utf-8')
git(local, 'add', 'docs')
git(local, 'commit', '-qm', 'add docs')
git(local, 'push', '-q', 'origin', 'HEAD:main')
git(local, 'tag', 'v0.1')
check(gitcli.listTree(GIT, local)[0] == ('folder', 'docs', 'docs'), 'folders first')
check(gitcli.listTree(GIT, local, subdir='docs') == [('file', 'x.md', 'docs/x.md')], 'sub folder')
check(gitcli.showFile(GIT, local, 'docs/x.md').replace('\r\n', '\n') == 'hello\n', 'show file')
log = gitcli.commitLog(GIT, local, limit=3)
check([c['subject'] for c in log] == ['add docs', 'init'], 'commit log')
check(gitcli.listBranches(GIT, local) == [('main', True)], 'branches')
check(gitcli.listTags(GIT, local) == ['v0.1'], 'tags')
check(len(gitcli.commitDiff(GIT, local, log[0]['sha'])) > 0, 'commit diff')
try:
    gitcli.showFile(GIT, local, 'nope.txt')
    raise AssertionError('missing file read')
except gitcli.GitError as e:
    print('missing file ->', e)
print('ALL OK')
