from datetime import timedelta

#: Hourly, so the ask always reaches the server's daily maintenance window.
ASK_EVERY_SECONDS = 60 * 60
#: How long a server has to finish one collection round.
ROUND_TIMEOUT_SECONDS = 15 * 60
#: Rounds kept per server.
RUNS_KEPT = 60
#: A newer name is kept: its environment may still be on its way to the server.
NAME_SETTLE = timedelta(hours=1)
#: Withdrawing more than this share of a server's names, three or more, is taken as a mistake.
HALT_SHARE = 0.5
#: Fewer orphans than this are always withdrawn, whatever their share.
HALT_MINIMUM = 3

#: Servers asked at once.
ROUND_CONCURRENCY = 10
