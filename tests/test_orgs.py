"""Organization functions (ghx/orgs.py) with a recording fake GitHub: the right requests are sent.

Run: python tests/test_orgs.py
"""
import sys

from helpers import check

from ghx import orgs
from ghx.githubApi import ApiError


class FakeApi:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def request(self, method, path, body=None, params=None, **k):
        self.calls.append((method, path, body))
        if self.fail:
            raise ApiError("refused", self.fail)
        if path == "/users/pal":
            return {"id": 77, "login": "pal"}, {}
        if path.startswith("/orgs/acme/public_members/"):
            if path.endswith("/hidden"):
                raise ApiError("not found", 404)
            return None, {}
        return {"ok": True}, {}

    def getAll(self, path, params=None, limit=500):
        self.calls.append(("GETALL", path, params))
        if path == "/orgs/acme/members":
            return [{"login": "boss"}] if (params or {}).get("role") == "admin" else [{"login": "boss"}, {"login": "pal"}]
        if path == "/orgs/acme/teams/core/members":
            return [{"login": "lead"}] if (params or {}).get("role") == "maintainer" else [{"login": "lead"}, {"login": "x"}]
        return []


api = FakeApi()
roles = orgs.membersWithRoles(api, "acme")
check([(m["login"], m["orgRole"]) for m in roles] == [("boss", "owner"), ("pal", "member")], "owners and members")

orgs.setRole(api, "acme", "@pal", owner=True)
check(api.calls[-1] == ("PUT", "/orgs/acme/memberships/pal", {"role": "admin"}), "make owner")
orgs.removeMember(api, "acme", "pal")
check(api.calls[-1] == ("DELETE", "/orgs/acme/memberships/pal", None), "remove member")

orgs.invite(api, "acme", "pal", owner=False, teamIds=[3])
check(api.calls[-1] == ("POST", "/orgs/acme/invitations", {"role": "direct_member", "team_ids": [3], "invitee_id": 77}),
      "invite by user name looks up the id")
orgs.invite(api, "acme", "friend@example.org", owner=True)
check(api.calls[-1] == ("POST", "/orgs/acme/invitations", {"role": "admin", "email": "friend@example.org"}),
      "invite by email")
orgs.cancelInvitation(api, "acme", "21")
check(api.calls[-1] == ("DELETE", "/orgs/acme/invitations/21", None), "cancel invitation")

orgs.createTeam(api, "acme", " Core ", "Main people", secret=True)
check(api.calls[-1] == ("POST", "/orgs/acme/teams", {"name": "Core", "description": "Main people", "privacy": "secret"}),
      "create team")
orgs.setTeamMember(api, "acme", "core", "pal", maintainer=True)
check(api.calls[-1] == ("PUT", "/orgs/acme/teams/core/memberships/pal", {"role": "maintainer"}), "team maintainer")
orgs.setTeamRepo(api, "acme", "core", "acme/tool", "maintain")
check(api.calls[-1] == ("PUT", "/orgs/acme/teams/core/repos/acme/tool", {"permission": "maintain"}), "team repo access")
orgs.removeTeamRepo(api, "acme", "core", "acme/tool")
check(api.calls[-1][0:2] == ("DELETE", "/orgs/acme/teams/core/repos/acme/tool"), "remove team repo access")
team = orgs.teamMembers(api, "acme", "core")
check([(m["login"], m["teamRole"]) for m in team] == [("lead", "maintainer"), ("x", "member")], "team roles")

orgs.updateOrg(api, "acme", name="Acme", default_repository_permission="write", junk="no")
check(api.calls[-1] == ("PATCH", "/orgs/acme", {"name": "Acme", "default_repository_permission": "write"}),
      "update only known fields")
orgs.acceptInvitation(api, "acme")
check(api.calls[-1] == ("PATCH", "/user/memberships/orgs/acme", {"state": "active"}), "accept invitation")
check(orgs.isPublicMember(api, "acme", "pal") is True and orgs.isPublicMember(api, "acme", "hidden") is False,
      "public membership check")

check(orgs.repoPermission({"permissions": {"pull": True, "push": True}}) == "push", "highest permission")

for bad in ("", "bad name", "-x" * 30):
    try:
        orgs.setRole(api, "acme", bad, False)
        check(False, f"rejects user name {bad!r}")
    except ApiError:
        pass
try:
    orgs.setTeamRepo(api, "acme", "core", "acme/tool", "owner")
    check(False, "rejects an unknown permission")
except ApiError:
    pass

refused = FakeApi(fail=403)
try:
    orgs.removeMember(refused, "acme", "pal")
    check(False, "403 is reported")
except ApiError as error:
    check("owner of the organization" in str(error), "403 explains the owner role and permission")
signedOut = FakeApi(fail=401)
try:
    orgs.removeMember(signedOut, "acme", "pal")
except ApiError as error:
    check(str(error) == "refused" and error.status == 401, "401 keeps GitHub's sign-in message")

check(len(orgs.WEB_PAGES) == 6 and all("{org}" in u or u == orgs.MY_ORGS_URL for _n, u in orgs.WEB_PAGES),
      "web pages")
print("ORGANIZATION TESTS PASSED")
sys.exit(0)
