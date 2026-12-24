"""API-04: a server for AI agents (Model Context Protocol), on this computer only, off until the user switches it on (T25, ADR-025 decisions 7 and 8).

  protocol    the messages, both ways of speaking (2026-07-28 without a session, 2025-11-25 and older with `initialize`); no network code
  tools       what an agent can do, on its own copy of a project; what changes something outside that copy asks the user first
  filter      drops what describes the make-up of a propellant from every answer (PRP-07)
  server      the loopback listener, the only new file that may open a listening socket (verify_T25 K2)
"""
