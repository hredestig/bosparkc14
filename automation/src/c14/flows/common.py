"""What the flows share besides the library."""

import logging
from typing import Any

from prefect.utilities.urls import url_for

from c14.lib.services import load_mailer
from c14.lib.routing import OWNERS_ADDRESS

logger = logging.getLogger("c14")


def notify_failure(flow: Any, flow_run: Any, state: Any) -> None:
    """Prefect hook: a flow that breaks must not go unnoticed."""
    load_mailer().send(
        OWNERS_ADDRESS,
        f"C14: automation failed ({flow.name})",
        f"The {flow.name} automation stopped with an error, so an incoming e-mail was not "
        f"(fully) handled. Please check the inbox and handle it by hand.\n\n"
        f"Error: {state.message}\nRun: {flow_run.name} {url_for(flow_run) or ''}\n",
    )


FLOW_OPTIONS: dict[str, Any] = {
    "on_failure": [notify_failure],
    "on_crashed": [notify_failure],
}
