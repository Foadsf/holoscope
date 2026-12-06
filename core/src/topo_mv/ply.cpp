// SPDX-License-Identifier: Apache-2.0
// Ported from holoscan-core (https://github.com/Foadsf/holoscan-core) core/src/ply.cpp at 0dda201, Apache-2.0: namespace and include paths changed, code unchanged.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

#include "holoscope/topo_mv/dense.hpp"

namespace holoscope_mv {
namespace {

// Vertex records: float x, y, z then, with colour, uchar red, green, blue (15 bytes, packed).
bool write_vertices(FILE* f, const float* xyz, const uint8_t* rgb, size_t n) {
    if (!rgb) return std::fwrite(xyz, sizeof(float), 3 * n, f) == 3 * n;
    std::vector<unsigned char> buf;
    const size_t chunk = 65536;
    for (size_t s = 0; s < n; s += chunk) {
        const size_t e = s + chunk < n ? s + chunk : n;
        buf.resize((e - s) * 15);
        for (size_t i = s; i < e; ++i) {
            unsigned char* o = &buf[(i - s) * 15];
            std::memcpy(o, xyz + 3 * i, 12);
            std::memcpy(o + 12, rgb + 3 * i, 3);
        }
        if (std::fwrite(buf.data(), 1, buf.size(), f) != buf.size()) return false;
    }
    return true;
}

const char* kColourProps = "property uchar red\nproperty uchar green\nproperty uchar blue\n";

}  // namespace

bool read_ply_mesh(const char* path, Mesh* m, std::string* error) {
    auto fail = [&](const std::string& e) {
        if (error) *error = e;
        return false;
    };
    FILE* f = std::fopen(path, "rb");
    if (!f) return fail("cannot open");
    std::string head;
    char line[512];
    bool ended = false;
    while (std::fgets(line, sizeof line, f)) {
        head += line;
        std::string t(line);
        while (!t.empty() && (t.back() == '\n' || t.back() == '\r')) t.pop_back();
        if (t == "end_header") {  // the whole line, not a prefix (issue #94)
            ended = true;
            break;
        }
        if (head.size() > 65536) break;
    }
    if (!ended) {
        std::fclose(f);
        return fail("no end_header line");
    }
    std::istringstream hs(head);
    std::string ln, element;
    size_t nv = 0, nf = 0;
    std::vector<std::string> vtypes, vnames;
    bool fmt_ok = false, face_ok = false;
    int face_props = 0;
    while (std::getline(hs, ln)) {
        std::istringstream ls(ln);
        std::string w;
        ls >> w;
        if (w == "format") {
            std::string kind;
            ls >> kind;
            fmt_ok = kind == "binary_little_endian";
        } else if (w == "element") {
            ls >> element;
            if (element == "vertex") ls >> nv;
            else if (element == "face") ls >> nf;
        } else if (w == "property" && element == "vertex") {
            std::string type, name;
            ls >> type >> name;
            vtypes.push_back(type);
            vnames.push_back(name);
        } else if (w == "property" && element == "face") {
            std::string list, ct, it;
            ls >> list >> ct >> it;
            ++face_props;  // the reader takes exactly one list property per face
            face_ok = face_props == 1 && list == "list" && (ct == "uchar" || ct == "uint8") &&
                      (it == "int" || it == "uint" || it == "int32");
        }
    }
    // float x y z, optionally followed by uchar red green blue (write_vertices)
    bool xyz = vtypes.size() >= 3, rgb = vtypes.size() == 6;
    for (size_t i = 0; i < 3 && xyz; ++i) xyz = vtypes[i] == "float";
    for (size_t i = 3; i < 6 && rgb; ++i) rgb = (vtypes[i] == "uchar" || vtypes[i] == "uint8");
    if (rgb) rgb = vnames[3] == "red" && vnames[4] == "green" && vnames[5] == "blue";
    if (!fmt_ok || !xyz || !(vtypes.size() == 3 || rgb) || (nf && !face_ok)) {
        std::fclose(f);
        return fail("not a binary little-endian PLY with float x y z (optionally uchar red green blue) and uchar/int "
                    "faces");
    }
    const size_t rec = rgb ? 15 : 12;
    // The counts come from the file, so the arrays grow only as their records are read: a count beyond the file fails
    // at the first short read instead of allocating 3 * n up front, and 3 * e cannot wrap because e records were
    // read (issue #94).
    m->vertices.clear();
    m->colors.clear();
    m->faces.clear();
    std::vector<unsigned char> buf;
    bool ok = true;
    const size_t chunk = 65536;
    for (size_t s = 0; s < nv && ok; s += chunk) {
        const size_t e = nv - s > chunk ? s + chunk : nv;
        buf.resize((e - s) * rec);
        ok = std::fread(buf.data(), 1, buf.size(), f) == buf.size();
        if (!ok) break;
        m->vertices.resize(3 * e);
        if (rgb) m->colors.resize(3 * e);
        for (size_t i = s; i < e; ++i) {
            const unsigned char* q = &buf[(i - s) * rec];
            std::memcpy(&m->vertices[3 * i], q, 12);
            if (rgb) std::memcpy(&m->colors[3 * i], q + 12, 3);
        }
    }
    for (size_t s = 0; s < nf && ok; s += chunk) {  // faces: uchar 3, then three int32
        const size_t e = nf - s > chunk ? s + chunk : nf;
        buf.resize((e - s) * 13);
        ok = std::fread(buf.data(), 1, buf.size(), f) == buf.size();
        if (!ok) break;
        m->faces.resize(3 * e);
        for (size_t i = s; i < e && ok; ++i) {
            const unsigned char* q = &buf[(i - s) * 13];
            int32_t idx[3];
            std::memcpy(idx, q + 1, 12);
            ok = q[0] == 3;
            for (int d = 0; d < 3 && ok; ++d) {
                ok = idx[d] >= 0 && static_cast<size_t>(idx[d]) < nv;
                m->faces[3 * i + d] = idx[d];
            }
        }
    }
    std::fclose(f);
    return ok ? true : fail("truncated or not triangles");
}
bool write_ply_mesh(const char* path, const Mesh& m) {
    FILE* f = std::fopen(path, "wb");
    if (!f) return false;
    const size_t nv = m.vertices.size() / 3, nf = m.faces.size() / 3;
    const uint8_t* rgb = m.colors.size() == 3 * nv && nv ? m.colors.data() : nullptr;
    std::fprintf(f,
                 "ply\nformat binary_little_endian 1.0\ncomment holoscan-core\nelement vertex %zu\n"
                 "property float x\nproperty float y\nproperty float z\n%selement face %zu\n"
                 "property list uchar int vertex_indices\nend_header\n",
                 nv, rgb ? kColourProps : "", nf);
    bool ok = write_vertices(f, m.vertices.data(), rgb, nv);
    for (size_t i = 0; i < nf && ok; ++i) {
        const unsigned char three = 3;
        ok = std::fwrite(&three, 1, 1, f) == 1 && std::fwrite(&m.faces[3 * i], sizeof(int32_t), 3, f) == 3;
    }
    return std::fclose(f) == 0 && ok;
}

bool write_ply_points(const char* path, const float* xyz, size_t n, const uint8_t* rgb) {
    FILE* f = std::fopen(path, "wb");
    if (!f) return false;
    std::fprintf(f,
                 "ply\nformat binary_little_endian 1.0\ncomment holoscan-core\nelement vertex %zu\n"
                 "property float x\nproperty float y\nproperty float z\n%send_header\n",
                 n, rgb ? kColourProps : "");
    const bool ok = write_vertices(f, xyz, rgb, n);
    return std::fclose(f) == 0 && ok;
}

}  // namespace holoscope_mv
