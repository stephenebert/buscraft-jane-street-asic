"""Read the stock signoff profile from the audited implementation export."""

import hashlib

# This is the effective SDC produced by the pinned stock clock and I/O settings.
SIGNOFF_SHA = "96106f03c7aa8ebed87a873e68db5609449d28b601fea4e2bfd1cb834be034b0"
STOCK_DELAY = "set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {uio_out[1]}]"
ROUTE_DELAYS = (STOCK_DELAY.replace("-add_delay", "-min -add_delay") + "\n"
                + STOCK_DELAY.replace("10.0000", "22.0000").replace("-add_delay", "-max -add_delay"))


def signoff_from_route(text):
    if text.count(ROUTE_DELAYS) != 1:
        raise ValueError("Wrong routed sensor output constraints")
    signoff = text.replace(ROUTE_DELAYS, STOCK_DELAY)
    if hashlib.sha256(signoff.encode()).hexdigest() != SIGNOFF_SHA:
        raise ValueError("Remaining constraints differ from the qualified stock signoff")
    return signoff
