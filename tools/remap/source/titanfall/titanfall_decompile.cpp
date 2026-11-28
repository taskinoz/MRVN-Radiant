/* -------------------------------------------------------------------------------

   Copyright (C) 2022-2023 MRVN-Radiant and contributors.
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

#include "../remap.h"
#include "../bspfile_abstract.h"
#include "titanfall.h"


void Titanfall::LoadLumpsAndEntities( rbspHeader_t *header, const char *filename ) {
    
    // Load bsp lumps
    CopyLump((rbspHeader_t*)header, R1_LUMP_ENTITIES,                    Titanfall::Bsp::entities);
    CopyLump((rbspHeader_t*)header, R1_LUMP_PLANES,                      Titanfall::Bsp::planes);
    CopyLump((rbspHeader_t*)header, R1_LUMP_VERTEX_NORMALS,              Titanfall::Bsp::vertexNormals);
    CopyLump((rbspHeader_t*)header, R1_LUMP_VERTICES,                    Titanfall::Bsp::vertices);
    CopyLump((rbspHeader_t*)header, R1_LUMP_TEXTURE_DATA,                Titanfall::Bsp::textureData);
    CopyLump((rbspHeader_t*)header, R1_LUMP_ENTITY_PARTITIONS,           Titanfall::Bsp::entityPartitions);
    CopyLump((rbspHeader_t*)header, R1_LUMP_TEXTURE_DATA_STRING_DATA,    Titanfall::Bsp::textureDataData);
    CopyLump((rbspHeader_t*)header, R1_LUMP_TEXTURE_DATA_STRING_TABLE,   Titanfall::Bsp::textureDataTable);
    CopyLump((rbspHeader_t*)header, R1_LUMP_ENTITY_PARTITIONS,           Titanfall::Bsp::entityPartitions);
    CopyLump((rbspHeader_t*)header, R1_LUMP_TRICOLL_TRIS,                Titanfall::Bsp::tricollTriangles);
    CopyLump((rbspHeader_t*)header, R1_LUMP_TRICOLL_HEADERS,             Titanfall::Bsp::tricollHeaders);
    CopyLump((rbspHeader_t*)header, R1_LUMP_VERTEX_UNLIT,                Titanfall::Bsp::vertexUnlitVertices);
    CopyLump((rbspHeader_t*)header, R1_LUMP_VERTEX_LIT_FLAT,             Titanfall::Bsp::vertexLitFlatVertices);
    CopyLump((rbspHeader_t*)header, R1_LUMP_VERTEX_LIT_BUMP,             Titanfall::Bsp::vertexLitBumpVertices);
    CopyLump((rbspHeader_t*)header, R1_LUMP_VERTEX_UNLIT_TS,             Titanfall::Bsp::vertexUnlitTSVertices);
    CopyLump((rbspHeader_t*)header, R1_LUMP_CM_GRID,                     Titanfall::Bsp::cmGrid);
    CopyLump((rbspHeader_t*)header, R1_LUMP_CM_GRID_CELLS,               Titanfall::Bsp::cmGridCells);
    CopyLump((rbspHeader_t*)header, R1_LUMP_CM_GEO_SETS,                 Titanfall::Bsp::cmGeoSets);
    CopyLump((rbspHeader_t*)header, R1_LUMP_CM_PRIMITIVES,               Titanfall::Bsp::cmPrimitives);
    CopyLump((rbspHeader_t*)header, R1_LUMP_CM_BRUSHES,                  Titanfall::Bsp::cmBrushes);
    CopyLump((rbspHeader_t*)header, R1_LUMP_CM_BRUSH_SIDE_PLANE_OFFSETS, Titanfall::Bsp::cmBrushSidePlaneOffsets);
    CopyLump((rbspHeader_t*)header, R1_LUMP_CM_BRUSH_SIDE_PROPS,         Titanfall::Bsp::cmBrushSideProperties);

    // Load ent files
    {
        std::vector<std::string> partitions;

        {
            std::string partition;
            for( const char &c : Titanfall::Bsp::entityPartitions ) {
                if( c == ' ' || c == '\0' ) {
                    partition += ".ent\0";
                    partitions.emplace_back( partition );
                    partition.clear();
                    partition += "_";
                    continue;
                }

                partition += c;
            }
        }

        // Remove header
        partitions.erase(partitions.begin());
        
        for( std::string &partition : partitions ) {
            auto name = StringOutputStream(256)( PathExtensionless(filename), partition.c_str() );
            LoadEntFile( name.c_str(), Titanfall::Bsp::entities );
        }
    }

    Titanfall::LoadAndParseGameLump( header );

    Sys_FPrintf( SYS_VRB, "--- LoadMapFile ---\n" );
}


void Titanfall::ParseLoadedBSP() {
    ParseEntities();

    // Loop through entities
    for ( std::size_t i = 0; i < entities.size(); i++ ) {
        entity_t &e = entities.at(i);
        // worldspawn gets all the gridcells and the first model ( index 0 )
        if ( striEqual( e.classname(), "worldspawn" ) ) {
            Titanfall::ParseWorldspawn( e );
        } else {
            ParseExtraBrushes( e );
        }
    }


    entities.insert(entities.end(), Titanfall::Ent::entities.begin(), Titanfall::Ent::entities.end());
}

/*
    The game lump is a Source-style directory: a u32 entry count, then
    {id, u16 flags, u16 version, u32 absolute offset, u32 length} per entry.
    Only "sprp" (stored as "prps") is known: version 12 (TF1 v29, 84-byte
    placements after a u16 leaf table) and version 13 (TF2 v37, 64-byte
    placements). Every other entry or version is skipped with a warning rather
    than read with the wrong layout (TF2-25); retail TF1 and TF2 maps carry only
    these two. Offsets are bounds-checked against the BSP.
*/
void Titanfall::LoadAndParseGameLump(rbspHeader_t* header) {
    const byte *base = (const byte *)header;
    const uint32_t lumpOffset = header->lumps[R1_LUMP_GAME_LUMP].offset;
    const uint32_t lumpLength = header->lumps[R1_LUMP_GAME_LUMP].length;
    if (lumpLength < 4) return;
    const byte *lump = base + lumpOffset;
    auto u32 = [](const byte *p) { uint32_t v; memcpy(&v, p, 4); return v; };
    auto u16 = [](const byte *p) { uint16_t v; memcpy(&v, p, 2); return v; };

    const uint32_t count = u32(lump);
    if (4 + uint64_t(count) * 16 > lumpLength) {
        Sys_Warning("GAME_LUMP directory (%u entries) exceeds the lump; static props skipped\n", count);
        return;
    }
    for (uint32_t e = 0; e < count; ++e) {
        const byte *entry = lump + 4 + e * 16;
        const uint16_t version = u16(entry + 6);
        const uint32_t offset = u32(entry + 8), length = u32(entry + 12);
        if (memcmp(entry, "prps", 4) != 0) {
            Sys_Warning("Unknown GAME_LUMP entry '%.4s' v%u skipped\n", (const char *)entry, version);
            continue;
        }
        if (version != 12 && version != 13) {
            Sys_Warning("GAME_LUMP sprp version %u is not decoded (12: TF1, 13: TF2); static props skipped\n", version);
            continue;
        }
        if (offset < lumpOffset || uint64_t(offset) + length > uint64_t(lumpOffset) + lumpLength) {
            Sys_Warning("GAME_LUMP sprp v%u lies outside the lump; static props skipped\n", version);
            continue;
        }
        const byte *data = base + offset, *end = data + length;
        auto need = [&](const byte *p, uint64_t n) { return p + n <= end; };
        if (!need(data, 4)) continue;
        const uint32_t numPaths = u32(data);
        const byte *cursor = data + 4;
        if (!need(cursor, uint64_t(numPaths) * 128)) { Sys_Warning("sprp model names exceed the entry\n"); continue; }
        std::vector<std::string> paths;
        for (uint32_t i = 0; i < numPaths; ++i)
            paths.emplace_back((const char *)cursor + i * 128, strnlen((const char *)cursor + i * 128, 128));
        cursor += uint64_t(numPaths) * 128;
        if (version == 12) {
            if (!need(cursor, 4)) continue;
            const uint32_t leaves = u32(cursor);
            cursor += 4;
            if (!need(cursor, uint64_t(leaves) * 2)) { Sys_Warning("sprp leaf table exceeds the entry\n"); continue; }
            cursor += uint64_t(leaves) * 2;
        }
        if (!need(cursor, 12)) continue;
        const uint32_t numProps = u32(cursor);
        cursor += 12;
        const std::size_t stride = version == 12 ? 84 : 64;
        const std::size_t modelField = version == 12 ? 24 : 28;  // u16 model index
        if (!need(cursor, uint64_t(numProps) * stride)) {
            Sys_Warning("sprp v%u: %u placements exceed the entry; static props skipped\n", version, numProps);
            continue;
        }
        for (uint32_t i = 0; i < numProps; ++i) {
            const byte *p = cursor + i * stride;
            float origin[3], angles[3];
            memcpy(origin, p, 12);
            memcpy(angles, p + 12, 12);
            const uint16_t model = u16(p + modelField);
            if (model >= paths.size()) {
                Sys_Warning("sprp placement %u: model index %u outside the name table\n", i, model);
                continue;
            }
            entity_t &prop = Titanfall::Ent::entities.emplace_back();
            prop.setKeyValue("classname", "prop_static");
            prop.setKeyValue("model", paths[model].c_str());
            prop.setKeyValue("origin", StringOutputStream(64)(origin[0], " ", origin[1], " ", origin[2]).c_str());
            prop.setKeyValue("angles", StringOutputStream(64)(angles[0], " ", angles[1], " ", angles[2]).c_str());
        }
    }
}

void Titanfall::ParseExtraBrushes( entity_t &entity ) {
    const char *model = entity.valueForKey( "model" );
            
    if( striEqualPrefix( model, "*") && strcmp(model, "") != 0) {
        int index;
        sscanf( model, "*%i", &index );
        if( Titanfall::Bsp::cmGrid.at(0).xCount * Titanfall::Bsp::cmGrid.at(0).yCount + index < Titanfall::Bsp::cmGridCells.size() )
            ParseGridCells( entity, Titanfall::Bsp::cmGrid.at(0).xCount * Titanfall::Bsp::cmGrid.at(0).yCount + index, 1 );
        else
            Sys_FPrintf( SYS_ERR, "Tried to index out of grid cell bounds!\n" );
    }
    
    int brushNum, planeNum;
    brushNum = planeNum = 0;
    while( 1 ) {
        StringOutputStream key;
        key << "*trigger_brush_" << brushNum << "_plane_" << planeNum;

        const char *psPlane = entity.valueForKey( key.c_str() );
        if( strcmp( psPlane, "" ) == 0 )
            return;

        

        brush_t &brush = entity.brushes.emplace_back();
        
        while( 1 ) {
            Plane3 plane;
            float a, b, c, d;
            sscanf( psPlane, "%f %f %f %f", &a, &b, &c, &d );
            
            side_t &side = brush.sides.emplace_back();
            side.plane.a = a; side.plane.b = b; side.plane.c = c; side.plane.d = d;
            side.shaderInfo = ShaderInfoForShader( "tools/toolstrigger" );


            key.clear();
            planeNum++;
            key << "*trigger_brush_" << brushNum << "_plane_" << planeNum;
            
            psPlane = entity.valueForKey( key.c_str() );
            if( strcmp( psPlane, "" ) == 0 )
                break;
        }

        planeNum = 0;
        brushNum++;
    }
}

void Titanfall::ParseWorldspawn( entity_t &entity ) {
    // Create a list of all brush indicies belonging to worldspawn
    std::size_t cells = Titanfall::Bsp::cmGrid.at(0).xCount * Titanfall::Bsp::cmGrid.at(0).yCount + 1;
    ParseGridCells( entity, 0, cells );
}

void Titanfall::ParseGridCells( entity_t &entity, std::size_t index, std::size_t count ) {
    std::list<int> brushIndicies;
    std::list<int> tricollIndicies;

    for( std::size_t i = 0; i < count; i++ ) {
        Titanfall::CMGridCell_t &cell = Titanfall::Bsp::cmGridCells.at( i + index );

        // Loop through GeoSets
        for( uint16_t j = cell.start; j < cell.start + cell.count; j++ ) {
            Titanfall::CMGeoSet_t &set = Titanfall::Bsp::cmGeoSets.at(j);

            // If a geoset indexes more than 1 collision shape we need to go through Primitives
            if( set.primitiveCount > 1 ) {
                for( int k = 0; k < set.primitiveCount; k++ ) {
                    Titanfall::CMPrimitive_t &primitive = Titanfall::Bsp::cmPrimitives.at( set.collisionShapeIndex + k );
                    
                    if( primitive.collisionShapeType == 0 )
                        brushIndicies.push_back( primitive.collisionShapeIndex );
                    else if ( primitive.collisionShapeType == 64 )
                        tricollIndicies.push_back( primitive.collisionShapeIndex );
                }
            } else {
                if( set.collisionShapeType == 0 )
                    brushIndicies.push_back( set.collisionShapeIndex );
                else if ( set.collisionShapeType == 64 )
                    tricollIndicies.push_back( set.collisionShapeIndex );
            }
        }
    }
    
    brushIndicies.sort();
    brushIndicies.unique();

    tricollIndicies.sort();
    tricollIndicies.unique();
    
    for( int i : brushIndicies ) {
        ParseBrush( entity, i );
    }

    for( int i : tricollIndicies ) {
        ParsePatch( entity, i );
    }
}

void Titanfall::ParsePatch( entity_t &entity, std::size_t index ) {
    #define X 0
    #define Y 1
    #define Z 2

    Titanfall::TricollHeader_t &header = Titanfall::Bsp::tricollHeaders.at( index );

    int width, height;

    // Guess dimensions
    // We need to know the dimensions of the patch, but tricoll doesn't save them so we have to guess
    // This algorithm uses the surface area of the sides of the entire tricoll mesh to guess its
    // orientation ( patches are usually flat with bumps ). Once we know the orientation we try to match
    // vertices to corners. We can then use the indicies of these vertices to guess the dimensions.
    // If our dimensions dont match the totaly num of vertices we skip.
    MinMax minmax;
    for( int i = 0; i < header.numVerts; i++ ) {
        minmax.extend( Titanfall::Bsp::vertices.at( header.firstVert + i ) );
    }

    // Check surface area
    float surfaceAreaX, surfaceAreaY, surfaceAreaZ;
    surfaceAreaX = ( minmax.maxs[Y] - minmax.mins[Y] ) * ( minmax.maxs[Z] - minmax.mins[Z] );
    surfaceAreaY = ( minmax.maxs[X] - minmax.mins[X] ) * ( minmax.maxs[Z] - minmax.mins[Z] );
    surfaceAreaZ = ( minmax.maxs[Y] - minmax.mins[Y] ) * ( minmax.maxs[X] - minmax.mins[X] );

    // Since we want to only do math in 2D we need to ignore an axis
    int ignoreAxis = X;
    if( surfaceAreaY > surfaceAreaX && surfaceAreaY > surfaceAreaZ )
        ignoreAxis = Y;
    if( surfaceAreaZ > surfaceAreaX && surfaceAreaZ > surfaceAreaY )
        ignoreAxis = Z;
                
    Vector2 cornerLeft, cornerRight;
    if( ignoreAxis == X ) {
        cornerLeft =  Vector2( minmax.mins[Y], minmax.maxs[Z] );
        cornerRight = Vector2( minmax.maxs[Y], minmax.maxs[Z] );
    } else if( ignoreAxis == Y ) {
        cornerLeft =  Vector2( minmax.mins[X], minmax.maxs[Z] );
        cornerRight = Vector2( minmax.maxs[X], minmax.maxs[Z] );
    } else {
        cornerLeft =  Vector2( minmax.mins[Y], minmax.maxs[X] );
        cornerRight = Vector2( minmax.maxs[Y], minmax.maxs[X] );
    }

    int indexLeft, indexRight;
    float distanceLeft, distanceRight;
    distanceLeft = distanceRight = 1e30;
    for( int i = 0; i < header.numVerts; i++ ) {
        Vector3 vertex3 = Titanfall::Bsp::vertices.at( header.firstVert + i );
        Vector2 vertex2;
        if( ignoreAxis == X ) {
            vertex2 = Vector2( vertex3[Y], vertex3[Z] );
        } else if( ignoreAxis == Y ) {
            vertex2 = Vector2( vertex3[X], vertex3[Z] );
        } else {
            vertex2 = Vector2( vertex3[Y], vertex3[X] );
        }

        if( vector2_distance_squared( vertex2, cornerLeft ) < distanceLeft ) {
            indexLeft = i;
            distanceLeft = vector2_distance_squared( vertex2, cornerLeft );
        } else if( vector2_distance_squared( vertex2, cornerRight ) < distanceRight ) {
            indexRight = i;
            distanceRight = vector2_distance_squared( vertex2, cornerRight );
        }
    }


    height = indexRight - indexLeft;
    height = height < 0 ? height * -1 : height;
    height += 1;
    width = header.numVerts / height;


    if( width * height != header.numVerts || width < 2 || height < 2 ) {
        Sys_FPrintf( SYS_WRN, "Couldn't get patch dimensions from tricoll header( %i )!\n", index );
        return;
    }
                
    // Entity pointcloud ( dont run this on large maps )
    /*for (int v = 0; v < header.numVerts; v++) {
        entity_t& e = Titanfall::Ent::entities.emplace_back();
        StringOutputStream cs;
        cs << "tricoll_header_" << ignoreAxis << "__" << indexLeft << "_" << indexRight;
        e.setKeyValue("classname", cs.c_str());
        StringOutputStream ss;
        Vector3 &vec = Titanfall::Bsp::vertices.at(header.firstVert + v);
        ss << vec.x() << " " << vec.y() << " " << vec.z();
        e.setKeyValue("origin", ss.c_str());
        //drawVerts[v].xyz = Titanfall::Bsp::vertices.at( header.firstVert + v );
    }*/
        
    // Build mesh
    mesh_t mesh;
    mesh.width = width;  mesh.height = height;
    bspDrawVert_t *drawVerts = new bspDrawVert_t[header.numVerts];
    for( int v = 0; v < header.numVerts; v++ ) {
        Vector3 vec = Titanfall::Bsp::vertices.at( header.firstVert + v );

        // Try to find vertex in VERTEX_RESERVED to get it's st and normal
        // TODO: match the correct normal & textureUV, not just the first position that matches
        #define SEARCH_VERTICES(lump) \
            for (Titanfall::Vertex##lump##_t &vx : Titanfall::Bsp::vertex##lump##Vertices) { \
                if (vx.vertexIndex == header.firstVert + v) { \
                    drawVerts[v].normal = Titanfall::Bsp::vertexNormals.at(vx.normalIndex); \
                    drawVerts[v].st = vx.textureUV; \
                    break; \
                } \
            }
        SEARCH_VERTICES(LitBump)
        SEARCH_VERTICES(LitFlat)
        SEARCH_VERTICES(Unlit)
        SEARCH_VERTICES(UnlitTS)
        #undef SEARCH_VERTICES

        drawVerts[v].xyz = vec;
    }
    mesh.verts = drawVerts;

    // Create patch
    parseMesh_t* pm = safe_calloc(sizeof(*pm));


    Titanfall::TextureData_t &textureData = Titanfall::Bsp::textureData.at( header.texdata & MASK_TEXTURE_DATA );
    uint32_t nameStart = Titanfall::Bsp::textureDataTable.at( textureData.name_index );

    std::string table = std::string( Titanfall::Bsp::textureDataData.begin(), Titanfall::Bsp::textureDataData.end() );

    // p0358 <3, my first favourite polish femboy
    std::string name = std::string( table.begin() + nameStart, table.begin() + nameStart + strlen( table.c_str() + nameStart ) );
    std::transform(name.begin(), name.end(), name.begin(), [](unsigned char c) { return std::tolower(c); });

    std::replace(name.begin(), name.end(), '\\', '/');
    pm->shaderInfo = ShaderInfoForShader(name.c_str());

    pm->mesh = mesh;

    pm->next = entity.patches;
    entity.patches = pm;
    
    #undef X
    #undef Y
    #undef Z
}

void Titanfall::ParseBrush( entity_t &entity, std::size_t index ) {
    Titanfall::CMBrush_t &brush = Titanfall::Bsp::cmBrushes.at( index );
    MinMax minmax;
    minmax.maxs = brush.origin + brush.extents;
    minmax.mins = brush.origin - brush.extents;

    std::vector<Plane3> planes = Titanfall::BuildPlanesFromMinMax( minmax );

    // Cutting planes
    for( int p = 0; p < brush.planeCount; p++ ) {
        Plane3f &plane = Titanfall::Bsp::planes.at( Titanfall::Bsp::cmGrid.at(0).brushSidePlaneOffset + brush.sidePlaneIndex + p - Titanfall::Bsp::cmBrushSidePlaneOffsets.at( brush.sidePlaneIndex + p ) );
        planes.emplace_back( plane );
    }

    // Create compiler brush, add planes to it and assign shaderInfo if possible
    brush_t &b = entity.brushes.emplace_back();
    for (std::size_t p = 0; p < planes.size(); p++ ) {
        Plane3 &plane = planes.at(p);

        side_t &side = b.sides.emplace_back();
        side.plane = plane;
            
        // Shader
        uint16_t &property = Titanfall::Bsp::cmBrushSideProperties.at( p + brush.index * 6 + brush.sidePlaneIndex );
            
        Titanfall::TextureData_t &textureData = Titanfall::Bsp::textureData.at( property & MASK_TEXTURE_DATA );
        uint32_t nameStart = Titanfall::Bsp::textureDataTable.at( textureData.name_index );

        std::string table = std::string( Titanfall::Bsp::textureDataData.begin(), Titanfall::Bsp::textureDataData.end() );

        // p0358 <3, my first favourite polish femboy
        std::string name = std::string( table.begin() + nameStart, table.begin() + nameStart + strlen( table.c_str() + nameStart ) );
        std::transform( name.begin(), name.end(), name.begin(), [](unsigned char c) { return std::tolower(c); } );

        std::replace(name.begin(), name.end(), '\\', '/');
            
        side.shaderInfo = ShaderInfoForShader(name.c_str());
            
    }
}

std::vector<Plane3> Titanfall::BuildPlanesFromMinMax( MinMax &minmax ) {
    std::vector<Plane3> planes;
    
    Vector3 vertices[8];
    vertices[0] = minmax.maxs;
    vertices[1] = Vector3(minmax.maxs.x(), minmax.maxs.y(), minmax.mins.z());
    vertices[2] = Vector3(minmax.maxs.x(), minmax.mins.y(), minmax.maxs.z());
    vertices[3] = Vector3(minmax.mins.x(), minmax.maxs.y(), minmax.maxs.z());
    vertices[4] = minmax.mins;
    vertices[5] = Vector3(minmax.mins.x(), minmax.mins.y(), minmax.maxs.z());
    vertices[6] = Vector3(minmax.mins.x(), minmax.maxs.y(), minmax.mins.z());
    vertices[7] = Vector3(minmax.maxs.x(), minmax.mins.y(), minmax.mins.z());

    // Create planes from AABB
    Plane3& plane3 = planes.emplace_back();
    PlaneFromPoints(plane3, vertices[6], vertices[5], vertices[4]);
    Plane3& plane0 = planes.emplace_back();
    PlaneFromPoints(plane0, vertices[0], vertices[1], vertices[2]);
    Plane3& plane5 = planes.emplace_back();
    PlaneFromPoints(plane5, vertices[5], vertices[7], vertices[4]);
    Plane3& plane2 = planes.emplace_back();
    PlaneFromPoints(plane2, vertices[0], vertices[3], vertices[1]);
    Plane3& plane4 = planes.emplace_back();
    PlaneFromPoints(plane4, vertices[7], vertices[6], vertices[4]);
    Plane3& plane1 = planes.emplace_back();
    PlaneFromPoints(plane1, vertices[0], vertices[2], vertices[3]);

    
    return planes;
}
