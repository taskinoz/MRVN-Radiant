#pragma once

#include "../remap.h"

#include <string>
#include <string_view>
#include <unordered_map>

namespace Respawn {

// Look up recovered per-primitive contents without scanning the entity for
// each primitive. The entity owns the keys and values for the index lifetime.
class PrimitiveContents {
    std::unordered_map<std::string_view, const char *> overrides;

public:
    void add(const epair_t& epair) {
        constexpr char prefix[] = "_remap_contents_";
        const char *key = epair.key.c_str();
#if CASE_INSENSITIVE_EPAIRS
        const bool matches = striEqualPrefix(key, prefix);
#else
        const bool matches = strEqualPrefix(key, prefix);
#endif
        // The suffix is looked up by decimal primitive number. Keep the
        // first value for duplicate keys, as entity_t::valueForKey does.
        if (matches)
            overrides.try_emplace(key + sizeof(prefix) - 1, epair.value.c_str());
    }

    const char *find(int primitive) const {
        if (overrides.empty()) return "";
        const auto entry = overrides.find(std::to_string(primitive));
        return entry == overrides.end() ? "" : entry->second;
    }
};

} // namespace Respawn
