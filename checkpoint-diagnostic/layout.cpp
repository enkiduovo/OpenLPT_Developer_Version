#include "OTF.h"
#include <cstdint>
#include <cstring>
#include <iostream>

int main() {
    OTF instance;
    auto* base = reinterpret_cast<const unsigned char*>(&instance);
    auto offset = [base](const void* field) {
        return static_cast<std::size_t>(reinterpret_cast<const unsigned char*>(field) - base);
    };
    instance._param.grid_z = {-20.0, -10.0, 0.0, 10.0, 20.0};
    const double* storage;
    std::memcpy(&storage, &instance._param.grid_z, sizeof(storage));
    if (sizeof(void*) != 8 || sizeof(double) != 8 || storage != instance._param.grid_z.data()) return 9;
    std::cout << "{\"grid_z\":" << offset(&instance._param.grid_z)
              << ",\"nz\":" << offset(&instance._param.nz)
              << ",\"dz\":" << offset(&instance._param.dz) << "}\n";
}
