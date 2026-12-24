"""rocketstudio.net: the only module that touches the network (ADR-003, ADR-010; SET-06).

Nothing here runs unless Settings > Online data is ON and a "Download ..." button's route asked for
a grant. See core.py for the three locks and transport.py for the I/O.
"""

from .core import (  # noqa: F401
    BUTTONS,
    Client,
    Grant,
    NetError,
    OnlineSettings,
    default_user_agent,
    grant_for_button,
    read_log,
    require_online,
    utc_now,
)
