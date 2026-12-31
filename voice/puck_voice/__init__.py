"""The voice service: the sound of a call with Puck, and nothing else (docs/voice.md)."""

import os

# before anything else is loaded. The library that runs the two small models reports its use to
# its maker, and Pipecat's model for the end of a turn can write what it hears to files. Neither
# happens here, whatever the environment says.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
os.environ.pop("PIPECAT_SMART_TURN_LOG_DATA", None)
