"""Provider-neutral commands shared by the simulator and future robot adapters."""
from dataclasses import asdict, dataclass
from typing import Literal

BehaviorState = Literal["IDLE", "THINKING", "RESPONDING", "WAITING_USER", "UNKNOWN", "ERROR"]


@dataclass(frozen=True)
class Motion:
    pan_degrees: int
    tilt_degrees: int
    move_ms: int
    repeat_ms: int


@dataclass(frozen=True)
class RobotCommand:
    expression: str
    motion: Motion


BEHAVIORS: dict[BehaviorState, RobotCommand] = {
    "IDLE": RobotCommand("neutral", Motion(4, 2, 1800, 12000)),
    "THINKING": RobotCommand("thoughtful", Motion(18, 11, 3200, 3200)),
    "RESPONDING": RobotCommand("speaking", Motion(3, 15, 1100, 1100)),
    "WAITING_USER": RobotCommand("attentive", Motion(6, 4, 2100, 6500)),
    "UNKNOWN": RobotCommand("uncertain", Motion(0, 0, 0, 0)),
    "ERROR": RobotCommand("startled", Motion(14, 5, 900, 0)),
}


def robot_command(state: BehaviorState) -> dict:
    return asdict(BEHAVIORS[state])
