"""Текст игрового режима open.mp. Имя места берётся из профиля."""

from __future__ import annotations


def _pawn_string(value: str, limit: int) -> str:
    cleaned = value.replace("\\", " ").replace('"', "'").replace("%", " ").replace("\n", " ")
    return cleaned[:limit]


def _rows(values: list[str], per_line: int = 8) -> str:
    lines = []
    for start in range(0, len(values), per_line):
        lines.append("        " + ", ".join(values[start : start + per_line]))
    return ",\n".join(lines)


def render_gamemode(site: dict, layout: dict, pieces: dict | None = None) -> str:
    anchor = site["anchor"]
    ground = float(anchor[2])
    player_z = ground + 1.2
    car_z = ground + 0.8
    base_object = int(site["server_base_object"])
    prefix = site["model_prefix"]
    spawn = layout["spawn"]
    place = _pawn_string(site["place"], 48)
    name = _pawn_string(site["name"], 24)
    buildings = layout["buildings"]
    labels = []
    for building in buildings:
        if building["label"] not in labels:
            labels.append(building["label"])
    label_index = {label: index for index, label in enumerate(labels)}
    widest_street = 8
    streets = []
    kinds = []
    xs = []
    ys = []
    min_x = []
    min_y = []
    max_x = []
    max_y = []
    for building in buildings:
        street = _pawn_string(building.get("street") or "", 31)
        widest_street = max(widest_street, len(street.encode("utf-8")))
        streets.append(f'"{street}"')
        kinds.append(str(label_index[building["label"]]))
        xs.append(f'{building["x"]:.2f}')
        ys.append(f'{building["y"]:.2f}')
        ring_x = [point[0] for point in building["ring"]]
        ring_y = [point[1] for point in building["ring"]]
        min_x.append(f"{min(ring_x):.2f}")
        min_y.append(f"{min(ring_y):.2f}")
        max_x.append(f"{max(ring_x):.2f}")
        max_y.append(f"{max(ring_y):.2f}")
    street_width = min(64, widest_street + 1)
    label_width = max(len(label.encode("utf-8")) for label in labels) + 1
    label_rows = ", ".join(f'"{label}"' for label in labels)
    if pieces is None:
        raise RuntimeError("нужен список кусков карты")
    cells_n = int(pieces["cells_n"])
    cell_m = float(pieces["cell_m"])
    half = float(pieces["half"])
    grass_model = int(pieces["grass_model"])
    model_lines = []
    for model in pieces["models"]:
        model_lines.append(
            f'    if (!AddSimpleModel(-1, {base_object}, {model["id"]}, "{model["file"]}", "{prefix}tex.txd"))'
        )
        model_lines.append(f'        printf("{name}: model {model["file"]} failed");')
    tile_x = [f'{tile["cx"]:.2f}' for tile in layout["tiles"]]
    tile_y = [f'{tile["cy"]:.2f}' for tile in layout["tiles"]]
    unique_x = [f'{item["x"]:.2f}' for item in pieces["uniques"]]
    unique_y = [f'{item["y"]:.2f}' for item in pieces["uniques"]]
    unique_model = [str(item["model"]) for item in pieces["uniques"]]
    if unique_x:
        unique_decl = f"""new Float:gUX[] = {{
{_rows(unique_x)}
}};
new Float:gUY[] = {{
{_rows(unique_y)}
}};
new gUM[] = {{
{_rows(unique_model, 12)}
}};"""
        unique_loop = """    for (new i = 0; i < sizeof gUX; i++)
        Consider(100000 + i, px, py, bestk, bestd, n);"""
    else:
        unique_decl = ""
        unique_loop = ""
    floor_lines = []
    if layout["tiles"]:
        tile_half = float(site["tile_m"]) * 0.5
        pad = 248.7
        step = 248.7
        pad_x = [tile["cx"] for tile in layout["tiles"]]
        pad_y = [tile["cy"] for tile in layout["tiles"]]
        x = min(pad_x) - tile_half + pad * 0.5
        x_stop = max(pad_x) + tile_half
        y_start = min(pad_y) - tile_half + pad * 0.5
        y_stop = max(tile_y) + tile_half
        while x < x_stop + 1.0:
            y = y_start
            while y < y_stop + 1.0:
                floor_lines.append(
                    f"    CreateObject(18754, {x:.2f}, {y:.2f}, {ground - 0.55:.2f}, 0.0, 0.0, 0.0, 900.0);"
                )
                y += step
            x += step
    vehicle_lines = []
    for vehicle in spawn["vehicles"]:
        vehicle_lines.append(
            "    CreateVehicle({model}, {x:.2f}, {y:.2f}, {z:.2f}, {angle:.1f}, 1, 1, 60);".format(
                model=vehicle["model"],
                x=vehicle["x"],
                y=vehicle["y"],
                z=car_z,
                angle=vehicle["angle"],
            )
        )
    grove = site["grove"]
    return f"""#define MIXED_SPELLINGS
#include <open.mp>

new bool:gAway[MAX_PLAYERS];
new gRescue[MAX_PLAYERS];
new gSolid[420];
new gOwner[420];
new gSolidTick;

new Float:gX[] = {{
{_rows(xs)}
}};
new Float:gY[] = {{
{_rows(ys)}
}};
new gKind[] = {{
{_rows(kinds, 16)}
}};
new gStreet[][{street_width}] = {{
{_rows(streets, 4)}
}};
new gLabel[][{label_width}] = {{ {label_rows} }};
new Float:gMinX[] = {{
{_rows(min_x)}
}};
new Float:gMinY[] = {{
{_rows(min_y)}
}};
new Float:gMaxX[] = {{
{_rows(max_x)}
}};
new Float:gMaxY[] = {{
{_rows(max_y)}
}};
new bool:gOn[sizeof gMinX];
new Float:gTX[] = {{
{_rows(tile_x)}
}};
new Float:gTY[] = {{
{_rows(tile_y)}
}};
{unique_decl}
#define PIECES 400
#define PIECE_NEAR 150.0
#define CN {cells_n}
#define CM {cell_m:.1f}
#define TH {half:.1f}
#define GRASS_MODEL {grass_model}
new gPObj[PIECES];
new gPKey[PIECES];
new gPTick;

stock bool:SameCommand(const cmdtext[], const name[])
{{
    new i;
    if (cmdtext[0] != '/')
        return false;
    for (i = 0; name[i]; i++)
    {{
        new a = cmdtext[i + 1];
        new b = name[i];
        if (a >= 'A' && a <= 'Z')
            a += 'a' - 'A';
        if (b >= 'A' && b <= 'Z')
            b += 'a' - 'A';
        if (a != b)
            return false;
    }}
    return cmdtext[i + 1] == '\\0' || cmdtext[i + 1] == ' ';
}}

stock Go(playerid, Float:x, Float:y, Float:z, Float:angle)
{{
    if (GetPlayerState(playerid) == PLAYER_STATE_DRIVER)
    {{
        new vehicleid = GetPlayerVehicleID(playerid);
        SetVehiclePos(vehicleid, x, y, z);
        SetVehicleZAngle(vehicleid, angle);
    }}
    else
    {{
        SetPlayerPos(playerid, x, y, z);
        SetPlayerFacingAngle(playerid, angle);
    }}
    SetCameraBehindPlayer(playerid);
}}

stock Home(playerid)
{{
    gAway[playerid] = false;
    Go(playerid, {spawn["x"]:.2f}, {spawn["y"]:.2f}, {player_z:.2f}, {spawn["angle"]:.1f});
    RefreshPieces({spawn["x"]:.2f}, {spawn["y"]:.2f});
}}

stock ClearSolids()
{{
    for (new i = 0; i < sizeof gSolid; i++)
    {{
        if (gOwner[i] == -1)
            continue;
        DestroyObject(gSolid[i]);
        gOwner[i] = -1;
    }}
    for (new i = 0; i < sizeof gOn; i++)
        gOn[i] = false;
}}

stock Float:BoxDist(building, Float:px, Float:py)
{{
    new Float:x = px, Float:y = py;
    if (x < gMinX[building])
        x = gMinX[building];
    else if (x > gMaxX[building])
        x = gMaxX[building];
    if (y < gMinY[building])
        y = gMinY[building];
    else if (y > gMaxY[building])
        y = gMaxY[building];
    return floatsqroot((x - px) * (x - px) + (y - py) * (y - py));
}}

stock FreeSlots()
{{
    new n = 0;
    for (new i = 0; i < sizeof gOwner; i++)
        if (gOwner[i] == -1)
            n++;
    return n;
}}

stock TakeSlot()
{{
    for (new i = 0; i < sizeof gOwner; i++)
        if (gOwner[i] == -1)
            return i;
    return -1;
}}

stock DropOwned(building)
{{
    for (new slot = 0; slot < sizeof gOwner; slot++)
    {{
        if (gOwner[slot] != building)
            continue;
        DestroyObject(gSolid[slot]);
        gOwner[slot] = -1;
    }}
    gOn[building] = false;
}}

stock bool:Put(building, model, Float:x, Float:y, Float:z, Float:rz)
{{
    new slot = TakeSlot();
    if (slot == -1)
        return false;
    new id = CreateObject(model, x, y, z, 0.0, 0.0, rz, 700.0);
    if (id == INVALID_OBJECT_ID)
        return false;
    gSolid[slot] = id;
    gOwner[slot] = building;
    SetObjectPos(id, x, y, z);
    return true;
}}

stock CountCells(Float:span, Float:cell)
{{
    new n = floatround(span / cell, floatround_ceil);
    if (n < 1)
        n = 1;
    return n;
}}

stock NeedBlocks(Float:w, Float:d)
{{
    if (w >= 16.0 && d >= 16.0)
    {{
        new nx = floatround(w / 10.0, floatround_floor);
        new ny = floatround(d / 10.0, floatround_floor);
        if (nx < 1)
            nx = 1;
        if (ny < 1)
            ny = 1;
        new n = nx * ny;
        if (w - nx * 10.0 > 0.4)
            n += CountCells(w - nx * 10.0 + 0.3, 5.0) * CountCells(ny * 10.0, 5.0);
        if (d - ny * 10.0 > 0.4)
            n += CountCells(w, 5.0) * CountCells(d - ny * 10.0 + 0.3, 5.0);
        return n;
    }}
    new Float:cell = 5.0;
    if (w < 6.0 && d < 6.0)
        cell = 3.0;
    return CountCells(w, cell) * CountCells(d, cell);
}}

stock bool:Fill(building, Float:x0, Float:y0, Float:w, Float:d, Float:cz, Float:cell, model)
{{
    new nx = CountCells(w, cell);
    new ny = CountCells(d, cell);
    new Float:ox = x0 + (w - nx * cell) * 0.5;
    new Float:oy = y0 + (d - ny * cell) * 0.5;
    for (new ix = 0; ix < nx; ix++)
    {{
        for (new iy = 0; iy < ny; iy++)
        {{
            if (!Put(building, model, ox + ix * cell + cell * 0.5, oy + iy * cell + cell * 0.5, cz, 0.0))
                return false;
        }}
    }}
    return true;
}}

stock bool:Cover(building, Float:x0, Float:y0, Float:w, Float:d, Float:cz)
{{
    if (w >= 16.0 && d >= 16.0)
    {{
        new nx = floatround(w / 10.0, floatround_floor);
        new ny = floatround(d / 10.0, floatround_floor);
        if (nx < 1)
            nx = 1;
        if (ny < 1)
            ny = 1;
        if (!Fill(building, x0, y0, nx * 10.0, ny * 10.0, cz, 10.0, 18765))
            return false;
        new Float:remw = w - nx * 10.0;
        new Float:remd = d - ny * 10.0;
        if (remw > 0.4 && !Fill(building, x0 + nx * 10.0 - 0.3, y0, remw + 0.3, ny * 10.0, cz, 5.0, 18764))
            return false;
        if (remd > 0.4 && !Fill(building, x0, y0 + ny * 10.0 - 0.3, w, remd + 0.3, cz, 5.0, 18764))
            return false;
        return true;
    }}
    new Float:cell = 5.0;
    new model = 18764;
    if (w < 6.0 && d < 6.0)
    {{
        cell = 3.0;
        model = 18763;
    }}
    return Fill(building, x0, y0, w, d, cz, cell, model);
}}

stock Solidify(building)
{{
    if (gOn[building])
        return;
    new Float:w = gMaxX[building] - gMinX[building];
    new Float:d = gMaxY[building] - gMinY[building];
    if (w < 0.5)
        w = 0.5;
    if (d < 0.5)
        d = 0.5;
    if (NeedBlocks(w, d) > FreeSlots())
        return;
    // Кубы 18763/64/65 высотой 5 м, центр на 2.5 ниже верха.
    // Верх на 0.25 м над полом: короткая кромка вровень с площадкой, не стена в 5 м.
    new Float:rise = 0.25;
    new Float:floorz = {ground:.2f} - 0.05;
    new Float:cz = floorz + rise - 2.5;
    new Float:x0 = gMinX[building];
    new Float:y0 = gMinY[building];
    new Float:inset = 0.6;
    if (w < 10.0 || d < 10.0)
        inset = 0.3;
    if (w > inset * 2.0 + 2.0 && d > inset * 2.0 + 2.0)
    {{
        x0 += inset;
        y0 += inset;
        w -= inset * 2.0;
        d -= inset * 2.0;
    }}
    if (!Cover(building, x0, y0, w, d, cz))
    {{
        DropOwned(building);
        return;
    }}
    gOn[building] = true;
}}

stock BuildNear(Float:px, Float:py)
{{
    for (new pass = 0; pass < 2; pass++)
    {{
        for (new i = 0; i < sizeof gOn; i++)
        {{
            if (gOn[i])
                continue;
            new Float:dist = BoxDist(i, px, py);
            if (pass == 0 && dist > 40.0)
                continue;
            if (pass == 1 && (dist <= 40.0 || dist > 90.0))
                continue;
            Solidify(i);
        }}
    }}
}}

stock RefreshSolids(playerid)
{{
    if (gAway[playerid])
        return;
    new tick = GetTickCount();
    if (tick - gSolidTick < 1000)
        return;
    gSolidTick = tick;
    new Float:px, Float:py, Float:pz;
    GetPlayerPos(playerid, px, py, pz);
    if (pz < {ground - 30:.1f})
        return;
    new dropped = 0;
    for (new i = 0; i < sizeof gOn; i++)
    {{
        if (!gOn[i])
            continue;
        if (BoxDist(i, px, py) <= 180.0)
            continue;
        for (new slot = 0; slot < sizeof gOwner; slot++)
        {{
            if (gOwner[slot] != i)
                continue;
            DestroyObject(gSolid[slot]);
            gOwner[slot] = -1;
        }}
        gOn[i] = false;
        dropped++;
    }}
    new before = sizeof gOwner - FreeSlots();
    BuildNear(px, py);
    new live = sizeof gOwner - FreeSlots();
    if (dropped || live != before)
        printf("Морозовка: walls %d", live);
}}

stock bool:PiecePos(key, &Float:x, &Float:y)
{{
    if (key >= 100000)
    {{
        new i = key - 100000;
        if (i < 0 || i >= sizeof gUX)
            return false;
        x = gUX[i];
        y = gUY[i];
        return true;
    }}
    if (key < 1)
        return false;
    new index = key - 1;
    new per = CN * CN;
    new tile = index / per;
    new cell = index % per;
    if (tile < 0 || tile >= sizeof gTX)
        return false;
    new col = cell % CN;
    new row = cell / CN;
    x = gTX[tile] - TH + col * CM + CM * 0.5;
    y = gTY[tile] - TH + row * CM + CM * 0.5;
    return true;
}}

stock PieceModel(key)
{{
    if (key >= 100000)
        return gUM[key - 100000];
    return GRASS_MODEL;
}}

stock PieceSlot(key)
{{
    for (new i = 0; i < PIECES; i++)
        if (gPKey[i] == key)
            return i;
    return -1;
}}

stock FreePiece()
{{
    for (new i = 0; i < PIECES; i++)
        if (gPKey[i] == -1)
            return i;
    return -1;
}}

stock DropPiece(slot)
{{
    if (slot < 0 || gPKey[slot] == -1)
        return;
    DestroyObject(gPObj[slot]);
    gPKey[slot] = -1;
}}

stock Consider(key, Float:px, Float:py, bestk[], Float:bestd[], &n)
{{
    new Float:x, Float:y;
    if (!PiecePos(key, x, y))
        return;
    new Float:dx = x - px;
    new Float:dy = y - py;
    new Float:d = dx * dx + dy * dy;
    if (d > PIECE_NEAR * PIECE_NEAR)
        return;
    if (n < PIECES)
    {{
        bestk[n] = key;
        bestd[n] = d;
        n++;
        return;
    }}
    new far = 0;
    for (new i = 1; i < n; i++)
        if (bestd[i] > bestd[far])
            far = i;
    if (d < bestd[far])
    {{
        bestd[far] = d;
        bestk[far] = key;
    }}
}}

stock LivePieces()
{{
    new n = 0;
    for (new i = 0; i < PIECES; i++)
        if (gPKey[i] != -1)
            n++;
    return n;
}}

stock RefreshPieces(Float:px, Float:py)
{{
    new bestk[PIECES];
    new Float:bestd[PIECES];
    new n = 0;
    new per = CN * CN;
    new Float:reach = PIECE_NEAR + 120.0;
    for (new t = 0; t < sizeof gTX; t++)
    {{
        new Float:dx = gTX[t] - px;
        new Float:dy = gTY[t] - py;
        if (dx * dx + dy * dy > reach * reach)
            continue;
        for (new c = 0; c < per; c++)
            Consider(t * per + c + 1, px, py, bestk, bestd, n);
    }}
{unique_loop}
    for (new s = 0; s < PIECES; s++)
    {{
        if (gPKey[s] == -1)
            continue;
        new keep = 0;
        for (new i = 0; i < n; i++)
            if (bestk[i] == gPKey[s])
                keep = 1;
        if (!keep)
            DropPiece(s);
    }}
    for (new i = 0; i < n; i++)
    {{
        if (PieceSlot(bestk[i]) != -1)
            continue;
        new slot = FreePiece();
        if (slot == -1)
            break;
        new Float:x, Float:y;
        if (!PiecePos(bestk[i], x, y))
            continue;
        new id = CreateObject(PieceModel(bestk[i]), x, y, {ground:.2f}, 0.0, 0.0, 0.0, 400.0);
        if (id == INVALID_OBJECT_ID)
            break;
        gPObj[slot] = id;
        gPKey[slot] = bestk[i];
    }}
}}

main()
{{
    print("{name}");
}}

public OnGameModeInit()
{{
    for (new i = 0; i < sizeof gOwner; i++)
        gOwner[i] = -1;
    for (new i = 0; i < PIECES; i++)
        gPKey[i] = -1;
    SetGameModeText("{name}");
    SetWeather(1);
    SetWorldTime(10);
    UsePlayerPedAnims();
    AddPlayerClass(0, {spawn["x"]:.2f}, {spawn["y"]:.2f}, {player_z:.2f}, {spawn["angle"]:.1f}, WEAPON_FIST, 0, WEAPON_FIST, 0, WEAPON_FIST, 0);
    AddPlayerClass(7, {spawn["x"]:.2f}, {spawn["y"]:.2f}, {player_z:.2f}, {spawn["angle"]:.1f}, WEAPON_FIST, 0, WEAPON_FIST, 0, WEAPON_FIST, 0);
    AddPlayerClass(23, {spawn["x"]:.2f}, {spawn["y"]:.2f}, {player_z:.2f}, {spawn["angle"]:.1f}, WEAPON_FIST, 0, WEAPON_FIST, 0, WEAPON_FIST, 0);
{chr(10).join(model_lines)}
{chr(10).join(floor_lines)}
{chr(10).join(vehicle_lines)}
    RefreshPieces({spawn["x"]:.2f}, {spawn["y"]:.2f});
    BuildNear({spawn["x"]:.2f}, {spawn["y"]:.2f});
    printf("{name}: walls %d", sizeof gOwner - FreeSlots());
    printf("{name}: pieces %d", LivePieces());
    printf("{name}: tiles %d, buildings %d", {len(layout["tiles"])}, {len(buildings)});
    return 1;
}}

public OnPlayerConnect(playerid)
{{
    gAway[playerid] = false;
    gRescue[playerid] = 0;
    SendClientMessage(playerid, 0xE8DCC8FF, "{place}. /here /pos /home /ls");
    return 1;
}}

public OnPlayerDisconnect(playerid, reason)
{{
    gAway[playerid] = false;
    return 1;
}}

public OnPlayerRequestClass(playerid, classid)
{{
    SetPlayerPos(playerid, {spawn["x"]:.2f}, {spawn["y"]:.2f}, {player_z:.2f});
    SetPlayerCameraPos(playerid, {spawn["x"] - 40:.2f}, {spawn["y"] - 40:.2f}, {ground + 30:.2f});
    SetPlayerCameraLookAt(playerid, {spawn["x"]:.2f}, {spawn["y"]:.2f}, {player_z:.2f});
    SetPlayerWeather(playerid, 1);
    SetPlayerTime(playerid, 10, 0);
    return 1;
}}

public OnPlayerSpawn(playerid)
{{
    Home(playerid);
    SetPlayerWeather(playerid, 1);
    SetPlayerTime(playerid, 10, 0);
    SendClientMessage(playerid, 0xE8DCC8FF, "{place}. /here номер дома, /pos координаты, /ls Лос-Сантос");
    return 1;
}}

public OnPlayerUpdate(playerid)
{{
    if (gAway[playerid])
        return 1;
    new Float:x, Float:y, Float:z;
    new tick = GetTickCount();
    GetPlayerPos(playerid, x, y, z);
    if (z < {ground - 30:.1f})
    {{
        if (tick - gRescue[playerid] > 2000)
        {{
            gRescue[playerid] = tick;
            Home(playerid);
            SendClientMessage(playerid, 0xF0C060FF, "Снова в посёлке. В город: /ls");
        }}
    }}
    GetPlayerPos(playerid, x, y, z);
    if (tick - gPTick >= 1000)
    {{
        gPTick = tick;
        RefreshPieces(x, y);
    }}
    RefreshSolids(playerid);
    return 1;
}}

public OnPlayerCommandText(playerid, cmdtext[])
{{
    if (SameCommand(cmdtext, "home"))
    {{
        Home(playerid);
        return 1;
    }}
    if (SameCommand(cmdtext, "ls"))
    {{
        gAway[playerid] = true;
        ClearSolids();
        Go(playerid, {grove[0]:.1f}, {grove[1]:.1f}, {grove[2]:.1f}, 90.0);
        SendClientMessage(playerid, 0xE8DCC8FF, "Grove Street. Обратно: /home");
        return 1;
    }}
    if (SameCommand(cmdtext, "pos"))
    {{
        new Float:x, Float:y, Float:z, Float:lat, Float:lon;
        GetPlayerPos(playerid, x, y, z);
        lat = {site["lat0"]:.7f} + (y - {anchor[1]:.1f}) / 110540.0;
        lon = {site["lon0"]:.7f} + (x - {anchor[0]:.1f}) / (111320.0 * floatcos({site["lat0"]:.4f}, degrees));
        SendClientMessage(playerid, 0xE8DCC8FF, "%.1f %.1f %.1f  %.6f %.6f", x, y, z, lat, lon);
        return 1;
    }}
    if (SameCommand(cmdtext, "here"))
    {{
        new Float:x, Float:y, Float:z, Float:best = 1000000.0, Float:dist;
        new i, pick = -1;
        GetPlayerPos(playerid, x, y, z);
        for (i = 0; i < sizeof gX; i++)
        {{
            dist = floatsqroot((gX[i] - x) * (gX[i] - x) + (gY[i] - y) * (gY[i] - y));
            if (dist < best)
            {{
                best = dist;
                pick = i;
            }}
        }}
        if (pick == -1)
            SendClientMessage(playerid, 0xF0C060FF, "Зданий нет");
        else if (gStreet[pick][0])
            SendClientMessage(playerid, 0xE8DCC8FF, "b%d  %s  %s  %.0f м", pick + 1, gLabel[gKind[pick]], gStreet[pick], best);
        else
            SendClientMessage(playerid, 0xE8DCC8FF, "b%d  %s  %.0f м", pick + 1, gLabel[gKind[pick]], best);
        return 1;
    }}
    return 0;
}}
"""
