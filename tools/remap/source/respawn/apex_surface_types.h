/* -------------------------------------------------------------------------------

   Copyright (C) 2022-2024 MRVN-Radiant and contributors.
   For a list of contributors, see the accompanying CONTRIBUTORS file.

   This file is part of MRVN-Radiant.

   MRVN-Radiant is free software; you can redistribute it and/or modify
   it under the terms of the GNU General Public License as published by
   the Free Software Foundation; either version 2 of the License, or
   (at your option) any later version.

   MRVN-Radiant is distributed in the hope that it will be useful,
   but WITHOUT ANY WARRANTY; without even the implied warranty of
   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
   GNU General Public License for more details.

   You should have received a copy of the GNU General Public License
   along with GtkRadiant; if not, write to the Free Software
   Foundation, Inc., 51 Franklin St, Fifth Floor, Boston, MA  02110-1301  USA

   ------------------------------------------------------------------------------- */

#pragma once

#include <cstdlib>
#include <cstring>

/* Collision surface types of Apex Season 3 (lump 0x11, byte 2): the "id" of an entry in the
   game's scripts/surfaceproperties.rson. They pick footstep and impact effects. These are the
   ones retail maps use on world surfaces; "$surfaceprop 97" takes any other id directly. */
struct ApexSurfaceType_t { const char *name; int id; };

inline constexpr ApexSurfaceType_t apexSurfaceTypes[] = {
    {"default", 0}, {"metalgrate", 7}, {"metalvent", 8}, {"dirt", 9}, {"tile", 10}, {"wood", 12},
    {"wood_solid", 13}, {"water", 14}, {"concrete", 15}, {"glass", 16}, {"sand", 20}, {"mud", 21},
    {"metal", 22}, {"grass", 23}, {"brokenglass", 24}, {"gravel", 25}, {"metalpanel", 41},
    {"wood_plank", 46}, {"wood_panel", 48}, {"rock", 51}, {"boulder", 53}, {"asphalt", 54},
    {"brick", 55}, {"chainlink", 57}, {"snow", 61}, {"ice", 62}, {"carpet", 63}, {"plaster", 65},
    {"cardboard", 66}, {"plastic", 69}, {"rubber", 72}, {"paper", 84}, {"default_silent", 87},
    {"foliage", 90}, {"upholstery", 95}, {"lava_rock", 116}, {"lava_flow", 118},
};

constexpr int APEX_SURFACE_DEFAULT        = 0;
constexpr int APEX_SURFACE_DEFAULT_SILENT = 87;  // retail clip and sky surfaces

/* -1 when the name is not known. Names are lower case. */
inline int apexSurfaceType(const char *name) {
    char *end = nullptr;
    const long id = std::strtol(name, &end, 10);
    if (end != name && *end == 0) return id >= 0 && id < 255 ? static_cast<int>(id) : -1;
    for (const ApexSurfaceType_t &type : apexSurfaceTypes) {
        if (std::strcmp(type.name, name) == 0) return type.id;
    }
    return -1;
}
