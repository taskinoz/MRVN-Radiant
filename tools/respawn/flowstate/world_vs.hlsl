// World vertex shader for Season 30 (compressed, lightmapped vertices, "wldc").
// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
//
// Written for the interface of the game's own sticker pixel shader, which the always
// loaded common.rpak holds. The sticker vertex shader cannot be used: it wants a third
// texture coordinate that world vertices do not have.
//
//   dxc -T vs_6_0 -E vs_main -O3 -Qstrip_debug -Qstrip_reflect -Fo world_vs.dxil world_vs.hlsl
//   Repeat with -DLAYERS for world_layers_vs.dxil.
cbuffer CBufCommonPerCamera : register(b3)
{
    float3 c_cameraOrigin;
    float c_gameTime;
    row_major float4x4 c_cameraRelativeToClip;
    float3 c_cameraOriginPrevFrame;
    int c_frameNum;
    row_major float4x4 c_cameraRelativeToClipPrevFrame;
};

cbuffer CBufModelInstance : register(b2)
{
    row_major float3x4 objectToCameraRelative;
    row_major float3x4 objectToCameraRelativePrevFrame;
};

struct Input
{
    float3 position : POSITION;
    uint normal : NORMAL;
#ifdef LAYERS
    float4 colour : COLOR0;
#endif
    uint2 uv : TEXCOORD0;
    uint2 lightmap : TEXCOORD1;
};

struct Output
{
    centroid float2 uv : TEXCOORD0;
    centroid float2 uvDetail : TEXCOORD1;
    centroid float3 position : TEXCOORD4;
    centroid float3 normal : NORMAL;
    centroid float3 tangent : TANGENT;
    centroid float3 binormal : BINORMAL;
    centroid float2 lightmap : TEXCOORD5;
    centroid float4 clipPrevFrame : TEXCOORD6;
    nointerpolation uint cubemap : CUBEMAP_ID;
    noperspective float4 clip : SV_Position;
};

// Bits 0-9: tangent angle; 10-18 and 19-27: the smaller components; 28: sign and
// 29-30: axis of the largest one; 31: binormal sign.
void UnpackFrame(uint packed, out float3 n, out float3 t, out float binormalSign)
{
    const float2 minor = float2(packed >> 19 & 511, packed >> 10 & 511) - 256;
    const float scale = rsqrt(dot(minor, minor) + 65025);
    const float a = scale * (packed & 1u << 28 ? -255.0 : 255.0), b = scale * minor.x, c = scale * minor.y;
    const uint axis = packed >> 29 & 3;
    n = axis == 1 ? float3(c, a, b) : axis == 2 ? float3(b, c, a) : float3(a, b, c);
    float3 u = float3(0, -1, 0), v = float3(-1, 0, 0);
    const float d = max((n.x * n.x + n.y * n.y) * 0.5, n.z + 1);
    if (d >= 1.17549435e-38)
    {
        u = float3(1 - n.x * n.x / d, -n.x * n.y / d, -n.x);
        v = float3(-n.x * n.y / d, 1 - n.y * n.y / d, -n.y);
    }
    const float angle = (packed & 1023) * 0.0061419215;
    t = cos(angle) * u + sin(angle) * v;
    binormalSign = packed >> 31 ? -1 : 1;
}

Output vs_main(Input i)
{
    Output o;
    float3 n, t;
    float s;
    UnpackFrame(i.normal, n, t, s);
    precise const float3 relative = mul(objectToCameraRelative, float4(i.position, 1));
    precise const float4 clip = mul(c_cameraRelativeToClip, float4(relative, 1));
    o.clip = clip;
    o.clipPrevFrame = mul(c_cameraRelativeToClipPrevFrame, float4(mul(objectToCameraRelativePrevFrame, float4(i.position, 1)), 1));
    o.position = relative;
    o.normal = normalize(mul((float3x3)objectToCameraRelative, n));
    o.tangent = normalize(mul((float3x3)objectToCameraRelative, t));
    o.binormal = normalize(cross(o.normal, o.tangent) * s);
    // 29-bit fixed point with 14 fractional bits; the low three bits of each are the cubemap.
    o.uv = o.uvDetail = (float2)((int2)(i.uv >> 3) - 268435456) / 16384.0;
#ifdef LAYERS
    o.uvDetail.x = i.colour.a;
#endif
    o.cubemap = (i.uv.y & 7) << 3 | (i.uv.x & 7);
    o.lightmap = i.lightmap / 64.0;
    return o;
}
