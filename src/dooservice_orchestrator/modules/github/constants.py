from __future__ import annotations

#: Base of GitHub's REST API.
GITHUB_API_URL = "https://api.github.com"
#: Base of GitHub's OAuth authorize and token endpoints, for sign-in and for connecting an account.
GITHUB_OAUTH_URL = "https://github.com/login/oauth"

#: How long a commit GitHub failed to describe is not asked about again.
UNANSWERED_SECONDS = 3600

#: GitHub lists at most this many commits in a push event; a push that reaches it may have more.
PUSH_COMMITS_LIMIT = 20
#: The `before` of a push that created the branch.
NO_COMMIT = "0" * 40

#: Reading repositories and organizations, adding deploy keys and push webhooks.
GITHUB_CONNECT_SCOPES = "read:user user:email repo read:org write:repo_hook"
#: A GitHub App's own token is good for at most ten minutes; asked for less, with clocks in mind.
APP_JWT_SECONDS = 540
APP_JWT_BACKDATED_SECONDS = 60
#: What a token for reading a project's repositories may do, and how long GitHub is waited for.
APP_READ_PERMISSIONS = {"contents": "read"}
APP_TIMEOUT_SECONDS = 10
#: Shown in the repository's settings so nobody deletes the key the server reads it with.
PROJECT_DEPLOY_KEY_TITLE = "DO NOT REMOVE - REQUIRED FOR DOOSERVICE.SH"

#: Where a connect's anti-forgery state waits in the session until the callback.
OAUTH_STATE_SESSION_KEY = "github_oauth_state"
#: PKCE verifier of a connect, kept beside the state until the callback.
OAUTH_VERIFIER_SESSION_KEY = "github_oauth_verifier"

#: Comparison statuses meaning the head already contains the base.
CONTAINED_STATUSES = frozenset({"ahead", "identical"})
#: Must stay under GitHub's ten-second webhook delivery timeout.
LISTED_TIMEOUT_SECONDS = 5
#: What GitHub allows in an owner or repository name.
REPO_NAME_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
#: Refused by git in a branch name, besides control characters and spaces.
BRANCH_FORBIDDEN_CHARACTERS = frozenset("~^:?*[\\")
