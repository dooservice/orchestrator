# Main flows

## A server joins
1. An organization admin creates an enrolment token (24 h, single use, kept as SHA-256).
2. The installer enrols with it, sending the agent's public NATS key; the orchestrator
   answers with a JWT for that key. No seed crosses the wire.
3. The agent connects to the platform's NATS over TLS (e.g. `tls://nats.example.com:4443`, TLS-first) and starts beating.

## Heartbeat
The agent publishes on `agents.<id>.heartbeat`; NATS only lets it publish there, so the
subject names the speaker. The orchestrator updates the row and usage in one
transaction, settles jobs the agent no longer runs, and, off that path, republishes DNS
and pushes update settings.

## A job
`JobDispatcher` writes the job, publishes it on the agent's JetStream subject and returns
`JobDispatched` with a short-lived browser credential, so the panel follows the progress
over the NATS websocket. Results arrive on `results.<agent>.<job>.<state>` and act only on
the job in the subject.

## Console
Opening a console checks the role (production needs `environment:console:production` and
the organization's policy), records a session and asks the agent to start it. Renewing
checks the production gate again. `dooservice publish` inside the console reaches gitd,
which pushes the session's branch and opens or updates the pull requests.

## Connect
The link is signed for the name this orchestrator published for the environment, valid
once and for a minute; production needs a project admin.

## Backups
See [backups.md](backups.md).
