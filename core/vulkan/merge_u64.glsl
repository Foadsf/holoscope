// SPDX-License-Identifier: Apache-2.0
// Unsigned 64-bit arithmetic on uvec2 (x = low word, y = high word) for the merge kernels: Vulkan 1.0 without the
// int64 feature (the Mali-G71 has none). Exact; callers keep every value below 2^64 (raw_merge_plan.hpp).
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
// a / b rounded half away from zero, b > 0, |a| * 1 fits 32 bits unsigned with b / 2 added
int rdiv32(int a, uint b) {
    uint m = uint(abs(a));
    uint q = (m + b / 2u) / b;
    return a >= 0 ? int(q) : -int(q);
}
