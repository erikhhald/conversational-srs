"""The tutor layer: the review protocol and the seam to the scheduler.

`protocol.md` is the single source of truth for how the tutor behaves;
`protocol.py` loads it, renders the transport briefing and shapes each card as
the tutor receives it. `config` puts `scripts/` on sys.path. The tutor itself
is the MCP client's own Claude.

See `tests/test_protocol.py` for what "single source of truth" is enforced to
mean here, and why.
"""
