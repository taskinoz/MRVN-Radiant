# tf1coll: the collision traces of build_tf1_ain.py in C++ (a shared library loaded with
# ctypes). Results must equal the Python code's bit for bit, so no fast-math and no FMA
# contraction: the arithmetic has to stay in the order Python does it.
cmake_minimum_required(VERSION 3.16)
project(tf1coll CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
add_library(tf1coll SHARED tf1coll.cpp)
if(MSVC)
    # /fp:precise does not contract into FMA (Visual Studio 2022), and plain x64 has none.
    target_compile_options(tf1coll PRIVATE /O2 /fp:precise /W3)
else()
    target_compile_options(tf1coll PRIVATE -O2 -ffp-contract=off -fno-fast-math -Wall)
    set_target_properties(tf1coll PROPERTIES PREFIX "")
endif()
install(TARGETS tf1coll RUNTIME DESTINATION . LIBRARY DESTINATION .)
