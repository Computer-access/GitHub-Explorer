"""Issues, comments, pull requests, checks, notifications, search, assets, repository upload and
management, against a fake GitHub server; and the newer git helpers on real temporary repositories.

Run: python tests/test_issues_pulls_assets_git.py
"""
import base64
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from helpers import GIT, check, git, makeRepos

from ghx import gitcli as gc
from ghx import githubApi as pkg
from ghx import githubData as gd
from ghx import repos as rp

PORT = 8788
seen = {"blobs": [], "contents": []}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, obj, h=None):
        b = json.dumps(obj).encode() if obj is not None else b''
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        for k, v in (h or {}).items():
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        return self.rfile.read(int(self.headers.get('Content-Length') or 0))

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        q = parse_qs(u.query)
        if p == '/user':
            return self._send(200, {"login": "me"})
        if p == '/repos/o/r/issues':
            seen['issue_q'] = q
            return self._send(200, [{"number": 1, "title": "bug", "state": "open", "user": {"login": "a"}},
                                    {"number": 2, "title": "PR-ish", "pull_request": {}}])
        if p == '/search/issues':
            seen['search_q'] = q['q'][0]
            return self._send(200, {"items": [{"number": 3, "title": "found"}]})
        if p == '/repos/o/r/labels':
            return self._send(200, [{"name": "bug"}, {"name": "help wanted"}])
        if p == '/repos/o/r/assignees':
            return self._send(200, [{"login": "me"}])
        if p == '/repos/o/r/pulls/4':
            return self._send(200, {"number": 4, "state": "open", "mergeable": seen.get('mergeable', True),
                                    "mergeable_state": seen.get('mstate', 'clean'), "head": {"sha": "abc"}})
        if p == '/repos/o/r/pulls':
            seen['pull_state'] = q['state'][0]
            return self._send(200, [])
        if p == '/repos/o/r/pulls/4/reviews':
            return self._send(200, [{"user": {"login": "rev"}, "state": "APPROVED"}])
        if p == '/repos/o/r/commits/abc/check-runs':
            return self._send(200, {"check_runs": [{"name": "build", "status": "completed",
                                                    "conclusion": "success", "html_url": "u"}]})
        if p == '/repos/o/r/commits/abc/status':
            return self._send(200, {"statuses": [{"context": "ci/old", "state": "failure"}]})
        if p == '/notifications':
            return self._send(200, [{"id": "7", "reason": "mention", "updated_at": "x",
                                     "subject": {"title": "T", "type": "Issue"},
                                     "repository": {"full_name": "o/r"}}])
        if p == '/search/repositories':
            seen['q'] = q
            return self._send(200, {"total_count": 77, "items": [{"full_name": "o/x", "html_url": "h"}]})
        if p == '/repos/o/r/releases/assets/5':
            seen['accept'] = self.headers.get('Accept')
            payload = b'FILEBYTES' * 1000
            self.send_response(200)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if p == '/repos/o/r':
            return self._send(200, {"full_name": "o/r", "name": "r", "default_branch": "main", "topics": ["a"]})
        if p == '/repos/o/r/readme':
            return self._send(200, {"name": "README.md", "content": base64.b64encode(b"# Hi\n").decode()})
        if p == '/repos/o/none/readme':
            return self._send(404, {"message": "Not Found"})
        if p == '/repos/o/r/branches':
            return self._send(200, [{"name": "main"}, {"name": "dev"}])
        if p == '/user/orgs':
            return self._send(200, [{"login": "myorg"}])
        if p == '/repos/o/r/git/ref/heads/main':
            return self._send(200, {"object": {"sha": "head1"}})
        if p == '/repos/o/empty/git/ref/heads/main':
            return self._send(409, {"message": "Git Repository is empty."})
        if p == '/repos/o/r/git/commits/head1':
            return self._send(200, {"tree": {"sha": "tree1"}})
        if p.startswith('/repos/o/empty/contents/'):
            return self._send(404, {"message": "Not Found"})
        self._send(404, {"message": "nope " + p})

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        body = self._body()
        if p == '/repos/o/r/releases/3/assets':
            seen['upload'] = (parse_qs(u.query)['name'][0], body, self.headers.get('Content-Type'),
                              self.headers.get('Content-Length'), self.headers.get('Transfer-Encoding'))
            return self._send(201, {"id": 5, "name": "a.zip"})
        if p == '/repos/o/r/pulls':
            seen['pr'] = json.loads(body)
            return self._send(201, {"number": 4})
        if p == '/repos/o/r/issues':
            seen['new_issue'] = json.loads(body)
            return self._send(201, {"number": 9})
        if p == '/repos/o/r/issues/1/comments':
            return self._send(201, {"id": 1, "body": json.loads(body)['body']})
        if p == '/repos/o/r/git/blobs':
            seen['blobs'].append(json.loads(body))
            return self._send(201, {"sha": f"blob{len(seen['blobs'])}"})
        if p == '/repos/o/r/git/trees':
            seen['tree'] = json.loads(body)
            return self._send(201, {"sha": "tree2"})
        if p == '/repos/o/r/git/commits':
            seen['commit'] = json.loads(body)
            return self._send(201, {"sha": "commit2"})
        if p in ('/user/repos', '/orgs/myorg/repos'):
            seen['create'] = (p, json.loads(body))
            return self._send(201, {"full_name": "me/new", "clone_url": "https://github.com/me/new.git"})
        self._send(404, {"message": "nope"})

    def do_PATCH(self):
        p = urlparse(self.path).path
        if p == '/notifications/threads/7':
            return self._send(205, None)
        body = json.loads(self._body())
        if p == '/repos/o/r/issues/1':
            seen['state'] = body
            return self._send(200, {"number": 1, **body})
        if p == '/repos/o/r/issues/comments/11':
            seen['edit'] = body
            return self._send(200, {"id": 11, **body})
        if p == '/repos/o/r/pulls/4':
            seen['pull_patch'] = body
            return self._send(200, {"number": 4, **body})
        if p == '/repos/o/r/git/refs/heads/main':
            seen['ref'] = body
            return self._send(200, {"object": {"sha": body['sha']}})
        if p == '/repos/o/r':
            seen['settings'] = body
            return self._send(200, {"name": body.get('name', 'r')})
        self._send(404, {"message": "nope"})

    def do_PUT(self):
        p = urlparse(self.path).path
        body = json.loads(self._body() or b'{}')
        if p == '/notifications':
            seen['all_read'] = body
            return self._send(205, None)
        if p == '/repos/o/r/topics':
            return self._send(200, {"names": body['names']})
        if p.startswith('/repos/o/empty/contents/'):
            seen['contents'].append((p, body))
            return self._send(201, {"content": {}})
        seen['merge'] = body
        self._send(200, {"merged": True})

    def do_DELETE(self):
        p = urlparse(self.path).path
        if p in ('/repos/o/r/releases/assets/5', '/repos/o/r/issues/comments/11'):
            return self._send(204, None)
        if p == '/repos/o/r':
            seen['deleted'] = True
            return self._send(204, None)
        if p == '/repos/o/locked':
            return self._send(403, {"message": "Must have admin rights"})
        self._send(404, {"message": "nope"})


srv = HTTPServer(('127.0.0.1', PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
A = pkg.GitHubApi('tok', apiBase=f'http://127.0.0.1:{PORT}')

# issues and comments
check([i['number'] for i in gd.listIssues(A, 'o', 'r')] == [1], 'issues without pull requests')
gd.listIssues(A, 'o', 'r', state='all', labels='bug', assignee='me')
check(seen['issue_q']['labels'] == ['bug'] and seen['issue_q']['assignee'] == ['me'], 'issue label/assignee filter')
gd.searchIssues(A, 'o', 'r', 'crash', state='closed')
check(seen['search_q'] == 'repo:o/r is:issue is:closed crash', 'issue word search')
check(gd.listLabels(A, 'o', 'r') == ['bug', 'help wanted'] and gd.listAssignees(A, 'o', 'r') == ['me'],
      'labels and assignees')
gd.createIssue(A, 'o', 'r', 'T', 'B', labels=['bug'], assignees=['me'])
check(seen['new_issue'] == {"title": "T", "body": "B", "labels": ["bug"], "assignees": ["me"]}, 'new issue fields')
gd.setIssueState(A, 'o', 'r', 1, 'closed')
check(seen['state'] == {'state': 'closed'}, 'close issue')
check(gd.addComment(A, 'o', 'r', 1, 'hi')['body'] == 'hi', 'add comment')
gd.editComment(A, 'o', 'r', 11, 'changed')
check(seen['edit'] == {'body': 'changed'}, 'edit comment')
gd.deleteComment(A, 'o', 'r', 11)
for bad in (lambda: gd.addComment(A, 'o', 'r', 1, '  '), lambda: gd.editComment(A, 'o', 'r', 11, '')):
    try:
        bad()
        raise AssertionError('empty comment accepted')
    except pkg.ApiError:
        pass
print('ok: empty comments refused')

# pull requests
gd.listPulls(A, 'o', 'r', state='closed')
check(seen['pull_state'] == 'closed', 'closed pull requests')
gd.createPull(A, 'o', 'r', 'T', 'feat', 'main', draft=True)
check(seen['pr']['draft'] is True and seen['pr']['base'] == 'main', 'draft pull request')
check(gd.mergeability(A, 'o', 'r', 4) == (True, 'clean'), 'mergeable')
seen['mergeable'] = None
check(gd.mergeability(A, 'o', 'r', 4)[0] is None, 'still checking')
seen['mergeable'], seen['mstate'] = False, 'dirty'
check(gd.mergeability(A, 'o', 'r', 4) == (False, 'conflicts'), 'conflicts')
seen['mergeable'], seen['mstate'] = True, 'blocked'
check(gd.mergeability(A, 'o', 'r', 4) == (False, 'blocked'), 'blocked by rules')
gd.mergePull(A, 'o', 'r', 4, 'squash')
check(seen['merge'] == {'merge_method': 'squash'}, 'merge method')
gd.setPullState(A, 'o', 'r', 4, 'closed')
check(seen['pull_patch'] == {'state': 'closed'}, 'close pull request')
check(gd.pullReviews(A, 'o', 'r', 4)[0]['state'] == 'APPROVED', 'reviews')
runs = gd.checkRuns(A, 'o', 'r', 'abc')
check([(r['name'], r['conclusion']) for r in runs] == [('build', 'success'), ('ci/old', 'failure')],
      'check runs and statuses')

# notifications and search
check([n['subject']['title'] for n in gd.listNotifications(A)] == ['T'], 'notifications')
gd.markNotificationRead(A, '7')
gd.markAllNotificationsRead(A)
check(seen['all_read'] == {'read': True}, 'mark all as read')
items, total = gd.searchRepositoriesPage(A, 'hello', language='Python', sort='stars', order='asc', page=2)
check(total == 77 and seen['q']['q'] == ['hello language:Python'] and seen['q']['sort'] == ['stars']
      and seen['q']['order'] == ['asc'] and seen['q']['page'] == ['2'], 'search filters and paging')
check(gd.htmlUrlFromApi('https://api.github.com/repos/o/r/pulls/5') == 'https://github.com/o/r/pull/5',
      'notification address')

# assets with progress
d = tempfile.mkdtemp()
progress = []
dest = os.path.join(d, 'a.bin')
gd.downloadAsset(A, 'o', 'r', 5, dest, progress=lambda done, total: progress.append(done * 100 // total))
check(Path(dest).read_bytes() == b'FILEBYTES' * 1000 and seen['accept'] == 'application/octet-stream',
      'download')
check(progress and progress[-1] == 100 and not Path(dest + '.part').exists(), 'download progress')
src = os.path.join(d, 'a.zip')
Path(src).write_bytes(os.urandom(300_000))
progress.clear()
gd.uploadAsset(A, 'o', 'r', 3, src, progress=lambda done, total: progress.append(done * 100 // total))
name, body, ctype, length, chunked = seen['upload']
check(name == 'a.zip' and body == Path(src).read_bytes() and ctype == 'application/octet-stream', 'upload body')
check(length == '300000' and chunked is None, 'upload streams with Content-Length')
check(progress[-1] == 100 and len(progress) <= 12, 'upload progress in 10 percent steps')
gd.deleteAsset(A, 'o', 'r', 5)

# upload files to a repository
folder = Path(d) / 'site'
(folder / 'sub').mkdir(parents=True)
(folder / 'index.html').write_text('<p>x</p>', encoding='utf-8')
(folder / 'sub' / 'a.css').write_text('a{}', encoding='utf-8')
pairs = gd.collectUploads([str(folder), src], 'docs')
check(sorted(p for _l, p in pairs) == ['docs/a.zip', 'docs/site/index.html', 'docs/site/sub/a.css'],
      'upload paths')
count = gd.uploadFilesToRepository(A, 'o', 'r', pairs, 'Upload', 'main')
check(count == 3 and len(seen['blobs']) == 3 and seen['tree']['base_tree'] == 'tree1', 'one tree for all files')
check(seen['commit']['parents'] == ['head1'] and seen['ref'] == {'sha': 'commit2', 'force': False},
      'fast-forward ref update, never forced')
gd.uploadFilesToRepository(A, 'o', 'empty', pairs[:1], 'First', 'main')
check(len(seen['contents']) == 1 and seen['contents'][0][1]['message'] == 'First', 'empty repo uses contents API')
for bad in (['..'], ['.git/x']):
    try:
        gd._checkRepoPath(bad[0])
        raise AssertionError('bad path accepted')
    except pkg.ApiError:
        pass
print('ok: bad repository paths refused')

# repository management
check(rp.getRepository(A, 'o', 'r')['default_branch'] == 'main', 'repository details')
check(rp.getReadme(A, 'o', 'r') == ('README.md', '# Hi\n'), 'readme')
check(rp.getReadme(A, 'o', 'none') == (None, ''), 'no readme')
check(rp.listRemoteBranches(A, 'o', 'r') == ['main', 'dev'], 'branches on GitHub')
check(rp.listMyOrganizations(A) == ['myorg'], 'organizations')
rp.createRepository(A, 'new', 'desc', private=True, autoInit=True, licenseKey='MIT')
check(seen['create'] == ('/user/repos', {"name": "new", "description": "desc", "private": True,
                                        "auto_init": True, "license_template": "mit"}), 'create repository')
rp.createRepository(A, 'new', org='myorg')
check(seen['create'][0] == '/orgs/myorg/repos', 'create in organization')
for bad in ('bad name', '', '..'):
    try:
        rp.checkRepoName(bad)
        raise AssertionError('bad repo name accepted')
    except pkg.ApiError:
        pass
print('ok: bad repository names refused')
rp.updateRepositorySettings(A, 'o', 'r', description='d', private=False, junk=1)
check(seen['settings'] == {'description': 'd', 'private': False}, 'settings only send allowed fields')
check(rp.setTopics(A, 'o', 'r', ['NVDA', ' screen-reader ']) == ['nvda', 'screen-reader'], 'topics')
try:
    rp.deleteRepository(A, 'o', 'r', 'o/wrong')
    raise AssertionError('delete without matching name')
except pkg.ApiError:
    check('deleted' not in seen, 'delete refused when typed name differs')
rp.deleteRepository(A, 'o', 'r', 'o/r')
check(seen.get('deleted') is True, 'delete with typed name')
try:
    rp.deleteRepository(A, 'o', 'locked', 'o/locked')
except pkg.ApiError as e:
    check(e.status == 403 and 'sign in again' in str(e).lower(), '403 explains the missing permission')
srv.shutdown()

# ----- git helpers -----
t = Path(tempfile.mkdtemp())
git(t, 'init', '-q', '-b', 'main')
(t / 'f').write_text('x\n', encoding='utf-8')
git(t, 'add', '.')
git(t, 'commit', '-qm', 'init')
git(t, 'remote', 'add', 'origin', 'https://github.com/Octo-Cat/hello-world.git')
check(gc.remoteRepo(GIT, t) == ('Octo-Cat', 'hello-world'), 'https remote')
git(t, 'remote', 'set-url', 'origin', 'git@github.com:Octo/x.git')
check(gc.remoteRepo(GIT, t) == ('Octo', 'x'), 'ssh remote')
gc.createBranch(GIT, t, 'feature/one')
check(('feature/one', True) in gc.listBranches(GIT, t), 'create branch')
gc.switchBranch(GIT, t, 'main')
(t / 'g').write_text('new\n', encoding='utf-8')
(t / 'f').write_text('changed\n', encoding='utf-8')
try:
    gc.switchBranch(GIT, t, 'feature/one')
    raise AssertionError('switch with changes')
except gc.GitError:
    print('ok: switch blocked by local changes')
changes = {c['path']: c['status'] for c in gc.localChanges(GIT, t)}
check(changes == {'f': 'modified', 'g': 'new file'}, 'local changes list')
check('changed' in gc.workingDiff(GIT, t, 'f') and 'New file' in gc.workingDiff(GIT, t, 'g'), 'working diff')
gc.addAndCommit(GIT, t, 'only g', paths=['g'])
check({c['path'] for c in gc.localChanges(GIT, t)} == {'f'}, 'commit only the selected file')
gc.addAndCommit(GIT, t, 'the rest')
check(not gc.getStatus(GIT, t).hasChanges, 'commit all')
log = gc.commitLog(GIT, t)
check([c['subject'] for c in log] == ['the rest', 'only g', 'init'], 'log order')
check([c['subject'] for c in gc.commitLog(GIT, t, limit=1, skip=1)] == ['only g'], 'log paging')
check([c['subject'] for c in gc.commitLog(GIT, t, filePath='g')] == ['only g'], 'log path filter')
check(gc.commitLog(GIT, t, author='nobody-here') == [], 'log author filter')
files = gc.commitFiles(GIT, t, log[0]['sha'])
check(files == [{'status': 'modified', 'oldPath': '', 'path': 'f'}], 'files of a commit')
check(gc.commitFiles(GIT, t, log[2]['sha'])[0]['status'] == 'added', 'files of the root commit')
check('+changed' in gc.fileDiff(GIT, t, log[0]['sha'], 'f'), 'diff of one file')
check('Author' in gc.commitMessage(GIT, t, log[0]['sha']), 'commit header')
git(t, 'mv', 'g', 'h.txt')
git(t, 'commit', '-qm', 'rename')
renamed = gc.commitFiles(GIT, t, 'HEAD')
check(renamed[0]['status'] == 'renamed' and renamed[0]['oldPath'] == 'g', 'rename detected')
gc.createBranch(GIT, t, 'from-old', log[2]['sha'])
check(not (t / 'g').exists() and (t / 'f').read_text(encoding='utf-8').strip() == 'x', 'branch from a commit')
for bad in ('bad..name', 'x.lock', '-x'):
    try:
        gc.createBranch(GIT, t, bad)
        raise AssertionError('bad branch accepted: ' + bad)
    except gc.GitError:
        pass
print('ok: bad branch names refused')
try:
    gc.createBranch(GIT, t, 'ok', '--force')
    raise AssertionError('option as start point')
except gc.GitError:
    print('ok: option-like start point refused')
try:
    gc.cloneRepository(GIT, 'https://example.com/x.git', t)
    raise AssertionError('non-github clone')
except gc.GitError:
    print('ok: clone only from github.com')
try:
    gc.addAndCommit(GIT, t, '   ')
    raise AssertionError('empty message')
except gc.GitError:
    print('ok: empty commit message refused')
check(gc.authEnv(None) is None and gc.authEnv('T')['GIT_CONFIG_VALUE_0'].startswith('Authorization: Basic '),
      'token environment')

# update with a token, merged behaviour, remote branches
root = makeRepos()
work, local = root / 'work', root / 'local'
(work / 'b.txt').write_text('b\n', encoding='utf-8')
git(work, 'add', '.')
git(work, 'commit', '-qm', 'second')
git(work, 'push', '-q', 'origin', 'HEAD:main')
git(work, 'push', '-q', 'origin', 'HEAD:refs/heads/dev')
check(gc.updateRepository(GIT, local, token='dummy') == 'Updated. 1 new commit(s) received.', 'update with token')
check(gc.updateRepository(GIT, local) == 'Already up to date.', 'already up to date')
check('origin/dev' in gc.listRemoteBranches(GIT, local), 'remote branches listed')
gc.switchBranch(GIT, local, 'dev')
check(gc.getStatus(GIT, local).branch == 'dev' and gc.getStatus(GIT, local).hasUpstream,
      'switch to a remote branch creates a tracking branch')
(local / 'b.txt').write_text('local edit\n', encoding='utf-8')
try:
    gc.updateRepository(GIT, local)
    raise AssertionError('update with changes')
except gc.GitError:
    print('ok: update refused with local changes')

# finding git
check(gc.findGit(str(GIT)) == Path(GIT), 'git path from settings')
try:
    gc.findGit(r'C:\nowhere\git.exe')
    raise AssertionError('missing custom git accepted')
except gc.GitError:
    print('ok: missing custom git path reported')
empty = tempfile.mkdtemp()
check(gc.findGit('', localAppData=empty, which=lambda name: r'C:\x\git.exe') == Path(r'C:\x\git.exe'),
      'falls back to git on PATH without GitHub Desktop')
print('ALL DATA TESTS RAN')
