/* Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later. */
#pragma once

namespace Respawn {
// Writes <map>.stbsp beside a finished BSP. False, with a warning, when it cannot.
bool WriteStreamingData(const char *filename);
}
