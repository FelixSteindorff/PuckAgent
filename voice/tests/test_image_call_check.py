"""What image_call_check.py reads from the container; the check itself needs Docker."""

from __future__ import annotations

from image_call_check import held

HEAD = "   sl  local_address rem_address   st tx_queue rx_queue\n"
REST = " 00000000:0000 07 00000000:00000000 00:00000000 00000000     0        0 1 2 0 0\n"


def test_the_name_server_of_docker_takes_no_port_from_a_call() -> None:
    """Not even when its port has the number of a call."""
    calls = f"   1: 020012AC:2265{REST}   2: 020012AC:226C{REST}"
    assert held(HEAD + calls) == [8805, 8812]
    assert held(HEAD + f"   0: 0B00007F:2265{REST}" + calls) == [8805, 8812]
    assert held(HEAD + f"   0: 0B00007F:2270{REST}" + calls) == [8805, 8812]
    six = f"   3: 0000000000000000FFFF00000B00007F:2270{REST}"
    assert held(HEAD + calls + HEAD + six) == [8805, 8812]
