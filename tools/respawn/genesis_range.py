"""Hand reconstruction from the supplied Genesis dev recording. East +X, north +Y, Z up."""
import math

# The south gateway is the origin of the yard. Sizes are in game units.
SPAWNS = [(2, 320, 416, 90), (2, 512, 416, 90), (2, 704, 416, 90),
          (3, 384, 2112, -90), (3, 576, 2112, -90), (3, 768, 2112, -90)]

WEAPONS = ("mp_weapon_rspn101", "mp_weapon_r97", "mp_weapon_alternator_smg", "mp_weapon_semipistol",
           "mp_weapon_vinson", "mp_weapon_hemlok", "mp_weapon_dmr", "mp_weapon_wingman",
           "mp_weapon_energy_shotgun", "mp_weapon_esaw", "mp_weapon_doubletake", "mp_weapon_lstar",
           "mp_weapon_shotgun", "mp_weapon_g2", "mp_weapon_shotgun_pistol", "mp_weapon_mastiff")
GEAR = ("armor", "helmet", "backpack", "incapshield")
SUPPLIES = ("health_pickup_combo_large", "health_pickup_health_small", "health_pickup_health_large",
            "health_pickup_combo_small", "health_pickup_combo_full", "health_pickup_combo_large",
            "mp_weapon_frag_grenade", "mp_weapon_thermite_grenade", "mp_weapon_grenade_emp")


def pickup(i, j):
    if j == 0:
        return WEAPONS[i]
    if j == 1:
        return "ammo:" + WEAPONS[i]
    if j == 2:
        return GEAR[i//4] + "_pickup_lv" + str(min(3, i%4+1))
    if j == 3:
        return SUPPLIES[i % len(SUPPLIES)]
    return ("optic_cq_hcog_classic", "optic_cq_holosight", "optic_ranged_hcog", "optic_ranged_aog_variable",
            "barrel_stabilizer_l3", "stock_tactical_l3", "bullets_mag_l3", "highcal_mag_l3")[i%8]


def course(scene):
    b = scene.box
    scene.zone = "01 Court and underpass"
    # 03:10 and 10:00. Interrupt the slab at BOTH ramp mouths.
    b(0, 0, -192, 2624, 1440, 0, "grid")
    b(0, 1568, -192, 2624, 2528, 0, "grid")
    b(0, 1440, -192, 2624, 1568, -128, "grid")
    for x0, x1 in ((0, 832), (2496, 2624)):
        b(x0, 1440, -128, x1, 1568, 0, "grid")
    for y in (1440, 1566):
        b(832, y, -128, 2496, y+2, -1, "tile")
        b(832, y, -1, 2496, y+2, 0, "grid")
    b(1088, 1442, -16, 2240, 1566, 0, "grid")
    scene.slope(832, 1442, -128, 1088, 1566, 0, -128, "tile", along_x=True)
    scene.slope(2240, 1442, -128, 2496, 1566, -128, 0, "tile", along_x=True)
    for x in (1200, 1552, 1904, 2176):
        b(x, 1488, -18, x+48, 1520, -16, "white")
        scene.light(x+24, 1504, -48)
    b(2624, -704, -192, 2656, 3296, 608, "tile")
    b(2622, -704, 288, 2624, 3296, 608, "charcoal")
    b(1024, -704, -192, 2624, 0, 0, "grid")
    scene.slope(1024, -704, 0, 2624, -256, 448, 96, "blue")
    b(1024, -736, -192, 2624, -704, 544, "tile")
    b(1024, 2528, -192, 2624, 3296, 0, "tile")
    scene.slope(1024, 3008, 0, 2624, 3296, 96, 448, "red")
    b(1024, 3296, -192, 2624, 3328, 544, "tile")
    doorway_wall(scene, 0, 1024, 2304, 2528, 0, 544, [(512, True)], "tile")
    for i in range(7):
        x = 112 + 112*i
        if i == 3:
            b(x-10, 2272, 116, x+118, 2304, 176, "charcoal")
            continue
        left, right = (x+18 if i==4 else x), (x+102 if i==2 else x+110)
        b(left, 2272, 0, right, 2304, 176, "charcoal")
        b(left+12, 2268, 24, right-12, 2272, 160, "steel")
    door(scene, 512, 2272, 0, double=True)
    # Broad, low wing walls, door tunnels through the piers and a clear central bay.
    for red in (True, False):
        scene.zone = "02 Red bay" if red else "03 Blue bay"
        mat = "red" if red else "blue"
        y = 1952 if red else 544
        for x in (1376, 2016):
            b(x, y, 0, x+256, y+80, 224, mat)
            b(x, y+144, 0, x+256, y+448, 224, mat)
            b(x, y+80, 112, x+256, y+144, 224, mat)
        b(1632, y, 224, 2016, y+448, 336, mat)
        b(1376, y, 224, 1632, y+448, 272, mat)
        b(2016, y, 224, 2272, y+448, 272, mat)
        b(1440, y+64, 272, 1632, y+384, 336, mat)
        b(2016, y+64, 272, 2208, y+384, 336, mat)
        wy = y-256 if red else y+448
        b(1504, wy, 0, 1600, wy+256, 128, mat)
        b(2048, wy, 0, 2144, wy+256, 128, mat)
        scene.light(1824, y+192, 164)
        for i in range(3):
            x = 1696 + i*112
            with scene.actor("tick", (x, y+236, 0), yaw=-90 if red else 90):
                b(x-14, y+222, 0, x+14, y+250, 14, "steel")
                scene.slope(x-14, y+222, 14, x+14, y+250, 34, 14, "purple" if i else "gold")
    scene.zone = "03 Bay crossings"
    # After auto-detach the player still moves at 600 units/s. Align the
    # terminal posts with the ropes to stop that slide on the destination roof.
    for x in (1520, 2136):
        for y in (680, 2200):
            b(x-8, y-8, 336, x+8, y+8, 424, "steel")
            b(x-12, y-8, 424, x+12, y+8, 444, "gold")
        with scene.actor("zip", (x, 688, 432), end=(x, 2192, 432)):
            b(x-3, 688, 430, x+3, 2192, 434, "gold")
    b(1184, 1888, 0, 1376, 2240, 112, "red")
    for i in range(5):
        x = 1190 + 36*i
        b(x, 1872, 0, x+32, 1888, 80, "steel")
        b(x+5, 1870, 59, x+27, 1872, 72, "gold")
    with scene.actor("pad", (1832, 1504, 0)):
        for x in (1784, 1856):
            b(x, 1464, 0, x+24, 1544, 12, "lime")
        b(1808, 1464, 0, 1856, 1544, 14, "charcoal")
        for y in range(1472, 1540, 20):
            b(1820, y, 14, 1844, y+6, 16, "gold")
    scene.zone = "04 Equipment lane"
    for x in (1056, 1696, 2336):
        b(x, 2528, 0, x+24, 3008, 1, "white")
    for i in range(16):
        for j, colour in enumerate(("steel", "cyan", "purple", "gold", "scarlet")):
            x, y = 1136+i*78, 2616+j*76
            h = 8 if j < 3 else 18
            with scene.actor("loot", (x+13, y+8, 4), ref=pickup(i, j)):
                b(x, y, 0, x+26, y+16, h, colour)
                b(x+4, y+3, h, x+22, y+13, h+3, "charcoal")
    with scene.actor("bin", (2328, 2452, 0)):
        b(2304, 2384, 0, 2352, 2520, 42, "white")
        for y in (2396, 2494):
            b(2302, y, 0, 2354, y+12, 44, "gold")
    west(scene)
    hall(scene)
    outer(scene)


def doorway_wall(scene, left, right, y, back, z, top, openings, material="steel"):
    for x, double in openings:
        w = 62 if double else 32
        scene.box(left, y, z, x-w, back, top, material)
        scene.box(x-w, y, z+112, x+w, back, top, material)
        left = x+w
    scene.box(left, y, z, right, back, top, material)


def door(scene, x, y, z, double=False, opened=False):
    b = scene.box
    w = 62 if double else 32
    for a in (x-w-6, x+w):
        b(a, y-8, z, a+6, y, z+120, "orange")
    b(x-w, y-8, z+112, x+w, y, z+120, "orange")
    with scene.actor("door", (x, y-4, z), double=double, opened=opened):
        for side in range(1+int(double)):
            scene.leaf = side
            a = x-60+side*60 if double else x-30
            b(a, y-8, z, a+60, y, z+108, "steel")
            b(a+6, y-9, z+6, a+54, y-8, z+102, "charcoal")
            b(a+11, y-10, z+34, a+49, y-9, z+96, "red")
            b(a+5, y-12, z+28, a+55, y-10, z+40, "red")
            b(a+12, y-10, z+10, a+48, y-9, z+19, "steel")


def west(scene):
    b = scene.box
    scene.zone = "05 Banner wall and door lab"
    b(-96, 0, 0, 0, 1344, 544, "tile")
    b(-96, 1856, 0, 0, 2304, 544, "tile")
    b(-96, 1344, 192, 0, 1856, 544, "tile")
    for y in (40, 196, 1920, 2076):
        b(0, y, 36, 16, y+144, 420, "steel")
        b(16, y, 36, 20, y+144, 420, "banner" if y < 400 else "green")
        b(0, y-8, 420, 28, y+152, 436, "charcoal")
    b(0, 432, 260, 40, 1200, 504, "steel")
    b(40, 448, 276, 44, 1184, 488, "screen")
    for i in range(3):
        y = 477+i*236
        b(0, y, 132, 28, y+184, 228, "steel")
        b(28, y+10, 142, 32, y+174, 218, "white" if i==2 else "charcoal")
    b(-64, 1304, 552, 0, 1936, 560, "steel")
    b(-48, 1304, 416, 0, 1320, 576, "steel")
    b(-48, 1920, 416, 0, 1936, 576, "steel")
    b(0, 1320, 392, 8, 1920, 552, "header")
    b(0, 1432, 206, 4, 1768, 258, "doors")
    b(-960, 1344, 0, 16, 1856, 12, "tile")
    b(16, 1344, 0, 36, 1856, 6, "tile")
    b(-960, 1344, 12, -96, 1408, 160, "steel")
    doorway_wall(scene, -960, -96, 1792, 1856, 12, 160, [(-704, True), (-224, False)])
    for x, label in ((-224, "single"), (-704, "double")):
        b(x-78, 1792, 160, x+78, 1800, 188, label)
    for x in (-224, -704):
        door(scene, x, 1792, 12, double=x < -500)
    samples = [(-812, False), (-492, False), (-320, True)]
    doorway_wall(scene, -960, -96, 1584, 1600, 12, 152, samples)
    for x, double in samples:
        door(scene, x, 1584, 12, double, opened=x == -492)


def hall(scene):
    b = scene.box
    scene.zone = "06 Hall of Metrics"
    b(-512, -2048, -192, 1024, 0, 0, "grid")
    b(-544, -2048, -192, -512, 0, 512, "tile")
    b(-512, -2080, -192, 1024, -2048, 512, "tile")
    b(1024, -2048, -192, 1056, -736, 512, "tile")
    b(992, -736, 0, 1024, 0, 512, "tile")
    b(-512, -64, 0, 64, 0, 448, "tile")
    b(576, -64, 0, 992, 0, 448, "tile")
    b(64, -64, 192, 576, 0, 448, "tile")
    b(128, 0, 212, 512, 4, 268, "metrics")
    # Facing south, east is on the left. Two mirrored clearance samples.
    for y in (-544, -1440):
        for x, h in ((672, 72), (352, 64), (256, 24), (-192, 40)):
            b(x, y-96, 0, x+96, y, h, "orange")
            b(x, y, 0, x+96, y+1, h, "height"+str(h))
            b(x, y-97, 0, x+96, y-96, h, "height"+str(h))
        b(576, y-96, 0, 672, y, 48, "orange")
        b(576, y-97, 0, 672, y-96, 48, "height48")
        b(576, y, 0, 672, y+1, 48, "height48")
        b(448, y-96, 48, 672, y-64, 64, "orange")
        for x in (-96, 160):
            b(x, y-96, 0, x+96, y, 80, "orange")
        b(0, y-96, 72, 160, y, 80, "orange")
        b(0, y-97, 72, 160, y-96, 80, "hazard")
        b(-96, y, 30, 0, y+1, 80, "cover")
    for x, mat in ((368, "gold"), (192, "scarlet")):
        scene.slope(x, -1096, 0, x+96, -840, 144, 0, mat)
        b(x, -1192, 0, x+96, -1096, 144, mat)
    for x, y, h in ((416, -1940, 272), (-112, -1940, 256), (-448, -416, 256)):
        # Open lower portal with upper level and a white-edged stair flight.
        for a in (x, x+256):
            b(a, y, 0, a+160, y+256, 96, "orange")
        b(x, y, 96, x+416, y+256, 120, "orange")
        b(x, y, 120, x+416, y+256, 128, "charcoal")
        if x == 416:
            b(x+160, y, 0, x+256, y+256, 24, "orange")
        b(x+320, y, 128, x+416, y+256, h-16, "orange")
        if x == -112:
            b(x, y+112, 128, x+96, y+256, h-16, "orange")
        elif x == -448:
            b(x, y+128, 128, x+96, y+256, h-16, "orange")
        else:
            b(x, y, 128, x+96, y+256, h-16, "orange")
        if x != -448:
            b(x+96, y+240, 128, x+320, y+256, h-16, "orange")
        b(x, y, h-16, x+416, y+256, h, "orange")
        stand = y+224 if y < -1000 else y+32
        b(x+160, stand-26, h, x+256, stand+26, h+24, "orange")
        b(x+160, stand+26, h, x+256, stand+27, h+24, "height24")
        b(x+12, y+256, 0, x+44, y+257, h, "arrow")
        for dx in (48, 208, 368):
            z = h + (24 if dx == 208 else 0)
            with scene.actor("target", (x+dx, stand, z+2), yaw=90 if y < -1000 else -90):
                b(x+dx-12, stand-8, z, x+dx+12, stand+8, z+6, "steel")
                b(x+dx-3, stand-4, z+6, x+dx+3, stand+4, z+36, "steel")
                b(x+dx-14, stand-6, z+32, x+dx+14, stand+6, z+60, "charcoal")
                for dy in (-8, 6):
                    b(x+dx-8, stand+dy, z+38, x+dx+8, stand+dy+2, z+54, "scarlet")
                b(x+dx-7, stand-6, z+60, x+dx+7, stand+6, z+74, "steel")
    for i in range(16):
        b(-440, -672+i*16, 0, -352, -656+i*16, 8+i*8, "steel")
        b(-208, -1940+i*16, 0, -112, -1924+i*16, 128-i*8, "steel")
    scene.slope(-448, -672, 0, -440, -416, 8, 136, "white")
    scene.slope(-352, -672, 0, -344, -416, 8, 136, "white")
    b(-448, -1376, 0, -32, -896, 144, "orange")
    # Stacked convex frusta approximate the red/yellow hemispherical gauge.
    for i in range(6):
        a, c = i*math.pi/12, (i+1)*math.pi/12
        scene.ring(-240, -1136, 144+192*math.sin(a), 192*math.cos(a),
                   144+192*math.sin(c), 192*math.cos(c), "scarlet" if i<3 else "gold")


def outer(scene):
    """Inferred from the HUD only. Separate groups so they can be omitted in a DCC."""
    b = scene.box
    scene.zone = "07 Inferred west yard"
    b(-3904, -1024, -192, -544, 2880, 0, "grid")
    b(-544, 0, -192, 0, 2880, 0, "grid")
    b(-3936, -1024, -192, -3904, 2880, 512, "tile")
    b(-3904, -1056, -192, -544, -1024, 512, "tile")
    b(-3904, 2880, -192, 0, 2912, 512, "tile")
    b(-32, 2304, 0, 0, 2880, 512, "tile")
    b(-3456, -704, 0, -2688, 288, 256, "tile")
    b(-3072, 288, 0, -2688, 1152, 256, "tile")
    for i in range(6):
        scene.ring(-2352+i*304, 1536-i*304, 0, 164, 128, 164, "steel", sides=4)
        for y in (-768, 2144, 2496):
            x = -2576 + i*352
            b(x, y, 0, x+160, y+128, 64+32*(i%3), "tile")
    scene.zone = "08 Inferred north link"
    b(0, 2528, -192, 1024, 3296, 0, "tile")
    b(-32, 2880, -192, 0, 3296, 512, "tile")
    for a, c in ((0, 320), (576, 1024)):
        b(a, 3296, -192, c, 3328, 512, "tile")
    b(320, 3296, -192, 576, 4192, 0, "grid")
    for x in (288, 576):
        b(x, 3296, -192, x+32, 4192, 160, "steel")
    b(-352, 4192, -192, 1440, 4864, 0, "grid")
    for x in (-384, 1440):
        b(x, 4192, -192, x+32, 4864, 448, "tile")
    b(-384, 4864, -192, 1472, 4896, 448, "tile")
    for a, c in ((-352, 320), (576, 1440)):
        b(a, 4160, -192, c, 4192, 448, "tile")
    for x in range(-160, 1400, 256):
        b(x, 4640, 0, x+96, 4736, 128, "steel")
