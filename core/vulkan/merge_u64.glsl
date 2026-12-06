// SPDX-License-Identifier: Apache-2.0
// Unsigned 64-bit arithmetic on uvec2 (x = low word, y = high word) for the merge kernels: Vulkan 1.0 without the
// int64 feature (the Mali-G71 has none). Exact; callers keep every 64-bit value below 2^64 (raw_merge_plan.hpp) and
// compare products that may pass it in 128 bits (uvec4).
uvec2 u64(uint lo) { return uvec2(lo, 0u); }
uvec2 add64(uvec2 a, uvec2 b) {
    uint c;
    uint lo = uaddCarry(a.x, b.x, c);
    return uvec2(lo, a.y + b.y + c);
}
uvec2 sub64(uvec2 a, uvec2 b) {
    uint br;
    uint lo = usubBorrow(a.x, b.x, br);
    return uvec2(lo, a.y - b.y - br);
}
uvec2 mul32(uint a, uint b) {
    uint hi, lo;
    umulExtended(a, b, hi, lo);
    return uvec2(lo, hi);
}
// a * b where the product fits 64 bits
uvec2 mul64_32(uvec2 a, uint b) {
    uvec2 p = mul32(a.x, b);
    p.y += a.y * b;
    return p;
}
uvec2 shl64(uvec2 a, uint s) {
    if (s == 0u) return a;
    if (s >= 32u) return uvec2(0u, a.x << (s - 32u));
    return uvec2(a.x << s, (a.y << s) | (a.x >> (32u - s)));
}
uvec2 shr64(uvec2 a, uint s) {
    if (s == 0u) return a;
    if (s >= 32u) return uvec2(a.y >> (s - 32u), 0u);
    return uvec2((a.x >> s) | (a.y << (32u - s)), a.y >> s);
}
bool lt64(uvec2 a, uvec2 b) { return a.y < b.y || (a.y == b.y && a.x < b.x); }
bool le64(uvec2 a, uvec2 b) { return !lt64(b, a); }
// a * b, 128 bits (x lowest word .. w highest): products that may pass 2^64 (issue #80), as raw_merge.cpp mul128
uvec4 mul64x64(uvec2 a, uvec2 b) {
    uvec2 p00 = mul32(a.x, b.x), p01 = mul32(a.x, b.y), p10 = mul32(a.y, b.x), p11 = mul32(a.y, b.y);
    uint c, c1 = 0u, c2 = 0u;
    uint w1 = uaddCarry(p00.y, p01.x, c);
    c1 += c;
    w1 = uaddCarry(w1, p10.x, c);
    c1 += c;
    uint w2 = uaddCarry(p01.y, p10.y, c);
    c2 += c;
    w2 = uaddCarry(w2, p11.x, c);
    c2 += c;
    w2 = uaddCarry(w2, c1, c);
    c2 += c;
    return uvec4(p00.x, w1, w2, p11.y + c2);
}
uvec4 add128(uvec4 a, uvec4 b) {
    uint c0, c1, c2, c;
    uint x = uaddCarry(a.x, b.x, c0);
    uint y = uaddCarry(a.y, b.y, c1);
    y = uaddCarry(y, c0, c);
    c1 += c;
    uint z = uaddCarry(a.z, b.z, c2);
    z = uaddCarry(z, c1, c);
    c2 += c;
    return uvec4(x, y, z, a.w + b.w + c2);
}
bool lt128(uvec4 a, uvec4 b) {
    if (a.w != b.w) return a.w < b.w;
    if (a.z != b.z) return a.z < b.z;
    if (a.y != b.y) return a.y < b.y;
    return a.x < b.x;
}
// a / b rounded half away from zero, b > 0, |a| * 1 fits 32 bits unsigned with b / 2 added
int rdiv32(int a, uint b) {
    uint m = uint(abs(a));
    uint q = (m + b / 2u) / b;
    return a >= 0 ? int(q) : -int(q);
}
