"""Сборка CLEO-скрипта телепорта. Рядом лежит исходник для Sanny Builder."""

from __future__ import annotations

import struct

PLAYER_ACTOR = 3


class Script:
    def __init__(self) -> None:
        self.parts: list = []

    def raw(self, data: bytes) -> None:
        self.parts.append(data)

    def label(self, name: str) -> None:
        self.parts.append(("label", name))

    def jump(self, opcode: int, name: str) -> None:
        self.parts.append(("jump", opcode, name))

    def compile(self) -> bytes:
        position = 0
        labels: dict[str, int] = {}
        for part in self.parts:
            if isinstance(part, tuple) and part[0] == "label":
                labels[part[1]] = position
            elif isinstance(part, tuple):
                position += 7
            else:
                position += len(part)
        output = bytearray()
        for part in self.parts:
            if isinstance(part, tuple) and part[0] == "label":
                continue
            if isinstance(part, tuple):
                output += struct.pack("<H", part[1])
                output += _i32(labels[part[2]])
                continue
            output += part
        return bytes(output)


def _op(opcode: int, *params: bytes) -> bytes:
    return struct.pack("<H", opcode) + b"".join(params)


def _i32(value: int) -> bytes:
    return bytes([0x01]) + struct.pack("<i", value)


def _f32(value: float) -> bytes:
    return bytes([0x06]) + struct.pack("<f", float(value))


def _global(index: int) -> bytes:
    return bytes([0x02]) + struct.pack("<H", index * 4)


def _local(index: int) -> bytes:
    return bytes([0x03]) + struct.pack("<H", index * 4)


def build_script(spawn: dict, anchor_z: float) -> bytes:
    town_z = anchor_z + 1.2
    car_z = anchor_z + 0.8
    vehicles = spawn["vehicles"]
    script = Script()
    script.raw(_op(0x0000))
    script.raw(_op(0x0006, _local(1), _i32(0)))
    script.label("loop")
    script.raw(_op(0x0001, _i32(0)))
    script.raw(_op(0x00D6, _i32(0)))
    script.raw(_op(0x0039, _local(1), _i32(0)))
    script.jump(0x004D, "keys")
    script.jump(0x0050, "cars")
    script.raw(_op(0x0006, _local(1), _i32(1)))
    script.label("keys")
    script.raw(_op(0x00D6, _i32(0)))
    script.raw(_op(0x0736, _i32(116)))
    script.jump(0x004D, "check_back")
    script.jump(0x0050, "town")
    script.label("check_back")
    script.raw(_op(0x00D6, _i32(0)))
    script.raw(_op(0x0736, _i32(117)))
    script.jump(0x004D, "loop")
    script.jump(0x0050, "grove")
    script.jump(0x0002, "loop")
    script.label("town")
    _teleport(script, spawn["x"], spawn["y"], town_z, spawn["angle"], "town")
    script.raw(_op(0x0051))
    script.label("grove")
    _teleport(script, 2495.0, -1668.0, 13.5, 90.0, "grove")
    script.raw(_op(0x0051))
    script.label("cars")
    for model in (462, 404):
        script.raw(_op(0x0247, _i32(model)))
    script.label("wait_models")
    for model in (462, 404):
        script.raw(_op(0x00D6, _i32(0)))
        script.raw(_op(0x0248, _i32(model)))
        script.jump(0x004D, "wait_models")
    script.raw(_op(0x038B))
    for index, vehicle in enumerate(vehicles):
        script.raw(
            _op(
                0x00A5,
                _i32(vehicle["model"]),
                _f32(vehicle["x"]),
                _f32(vehicle["y"]),
                _f32(car_z),
                _local(2 + index),
            )
        )
        script.raw(_op(0x0175, _local(2 + index), _f32(vehicle["angle"])))
    for model in (462, 404):
        script.raw(_op(0x0249, _i32(model)))
    script.raw(_op(0x0051))
    return script.compile()


def _teleport(script: Script, x: float, y: float, z: float, angle: float, tag: str) -> None:
    script.raw(_op(0x00D6, _i32(0)))
    script.raw(_op(0x00DF, _global(PLAYER_ACTOR)))
    script.jump(0x004D, f"{tag}_foot")
    script.raw(_op(0x03C0, _global(PLAYER_ACTOR), _local(0)))
    script.raw(_op(0x00AB, _local(0), _f32(x), _f32(y), _f32(z)))
    script.raw(_op(0x0175, _local(0), _f32(angle)))
    script.jump(0x0002, f"{tag}_done")
    script.label(f"{tag}_foot")
    script.raw(_op(0x00A1, _global(PLAYER_ACTOR), _f32(x), _f32(y), _f32(z)))
    script.raw(_op(0x0173, _global(PLAYER_ACTOR), _f32(angle)))
    script.label(f"{tag}_done")


def sanny_source(spawn: dict, anchor_z: float, name: str = "Морозовка") -> str:
    town_z = anchor_z + 1.2
    car_z = anchor_z + 0.8
    lines = [
        "{$CLEO .cs}",
        f"// {name}. F5 — в посёлок, F6 — обратно на Grove Street.",
        "0000:",
        "1@ = 0",
        "",
        ":LOOP",
        "wait 0",
        "if",
        "    1@ == 0",
        "then",
        "    gosub @CARS",
        "    1@ = 1",
        "end",
        "if",
        "    0736: is_keyboard_key_just_pressed 116",
        "then",
        "    gosub @TOWN",
        "end",
        "if",
        "    0736: is_keyboard_key_just_pressed 117",
        "then",
        "    gosub @GROVE",
        "end",
        "jump @LOOP",
        "",
        ":TOWN",
        _sanny_move(spawn["x"], spawn["y"], town_z, spawn["angle"]),
        "return",
        "",
        ":GROVE",
        _sanny_move(2495.0, -1668.0, 13.5, 90.0),
        "return",
        "",
        ":CARS",
        "0247: request_model 462",
        "0247: request_model 404",
        ":WAIT_MODELS",
        "if",
        "    0248: model 462 available",
        "then",
        "    if",
        "        0248: model 404 available",
        "    then",
        "        jump @SPAWN_CARS",
        "    end",
        "end",
        "jump @WAIT_MODELS",
        ":SPAWN_CARS",
        "038B: load_requested_models",
    ]
    for index, vehicle in enumerate(spawn["vehicles"]):
        lines.append(
            f"{2 + index}@ = create_car {vehicle['model']} at {vehicle['x']:.2f} {vehicle['y']:.2f} {car_z:.2f}"
        )
        lines.append(f"set_car {2 + index}@ z_angle_to {vehicle['angle']:.1f}")
    lines.extend(
        [
            "0249: release_model 462",
            "0249: release_model 404",
            "return",
        ]
    )
    return "\n".join(lines) + "\n"


def _sanny_move(x: float, y: float, z: float, angle: float) -> str:
    return "\n".join(
        [
            "if",
            "    actor $PLAYER_ACTOR driving",
            "then",
            "    0@ = actor $PLAYER_ACTOR car",
            f"    put_car 0@ at {x:.2f} {y:.2f} {z:.2f}",
            f"    set_car 0@ z_angle_to {angle:.1f}",
            "else",
            f"    put_actor $PLAYER_ACTOR at {x:.2f} {y:.2f} {z:.2f}",
            f"    set_actor $PLAYER_ACTOR z_angle_to {angle:.1f}",
            "end",
        ]
    )
