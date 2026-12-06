// read_ply_mesh on files it must reject (issue #94): element counts that wrap 3 * n or exceed the file, an end_header
// that is only a prefix or missing, and a face element with more than the one list property; plus a round trip.
// SPDX-License-Identifier: Apache-2.0
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

#include "check.hpp"
#include "holoscope/topo_mv/dense.hpp"

using namespace holoscope_mv;

namespace {

std::string g_dir;

std::string write_file(const char* name, const std::string& header, const std::vector<unsigned char>& body) {
    const std::string path = g_dir + "/" + name;
    FILE* f = std::fopen(path.c_str(), "wb");
    if (!f) return path;
    std::fwrite(header.data(), 1, header.size(), f);
    if (!body.empty()) std::fwrite(body.data(), 1, body.size(), f);
    std::fclose(f);
    return path;
}

bool read(const std::string& path, Mesh* m, std::string* err) {
    *m = Mesh{};
    err->clear();
    return read_ply_mesh(path.c_str(), m, err);
}

const char* kVertexHead = "ply\nformat binary_little_endian 1.0\n";
const char* kXyz = "property float x\nproperty float y\nproperty float z\n";

// One triangle record: count byte 3, then three little-endian int32.
void put_face(std::vector<unsigned char>* b, int a, int c, int d) {
    b->push_back(3);
    for (int v : {a, c, d})
        for (int k = 0; k < 4; ++k) b->push_back(static_cast<unsigned char>(static_cast<uint32_t>(v) >> (8 * k)));
}

void test_round_trip() {
    for (bool colour : {false, true}) {
        Mesh m;
        m.vertices = {0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1};
        m.faces = {0, 1, 2, 0, 2, 3};
        if (colour) m.colors = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12};
        const std::string path = g_dir + (colour ? "/ply_rt_rgb.ply" : "/ply_rt.ply");
        CHECK(write_ply_mesh(path.c_str(), m));
        Mesh r;
        std::string err;
        CHECK(read(path, &r, &err));
        CHECK(r.vertices == m.vertices && r.faces == m.faces && r.colors == m.colors);
    }
}

// 3 * nv wraps to 2 on a 64-bit size_t: main sized the vertex array to 2 floats and then copied 65536 vertices into
// it (a heap overflow). The file holds one full read chunk so the copy is reached.
void test_wrapping_count() {
    const std::string head = std::string(kVertexHead) + "element vertex 6148914691236517206\n" + kXyz + "end_header\n";
    const std::vector<unsigned char> body(65536 * 12, 0);
    Mesh m;
    std::string err;
    CHECK(!read(write_file("ply_wrap.ply", head, body), &m, &err));
    std::printf("  wrapping count: %s\n", err.c_str());
}

// A count far beyond the file: main allocated 3 * nv floats (12 TB here) before reading a byte.
void test_count_exceeds_file() {
    for (const char* counts : {"element vertex 1099511627776\nelement face 0\n", "element vertex 4\nelement face 1000\n"}) {
        std::string head = std::string(kVertexHead) + counts;
        head.insert(head.find("element face"), kXyz);
        head += "property list uchar int vertex_indices\nend_header\n";
        std::vector<unsigned char> body(4 * 12, 0);
        put_face(&body, 0, 1, 2);
        Mesh m;
        std::string err;
        CHECK(!read(write_file("ply_big.ply", head, body), &m, &err));
        std::printf("  count beyond the file: %s\n", err.c_str());
    }
}

// "end_header_foo" is not end_header, and a header without end_header is not a PLY: main accepted both.
void test_end_header() {
    const std::vector<unsigned char> body(4 * 12, 0);
    const std::string base = std::string(kVertexHead) + "element vertex 4\n" + kXyz;
    Mesh m;
    std::string err;
    CHECK(!read(write_file("ply_prefix.ply", base + "end_header_foo\n", body), &m, &err));
    std::printf("  end_header prefix: %s\n", err.c_str());
    CHECK(!read(write_file("ply_noend.ply", std::string(kVertexHead) + "element vertex 0\n" + kXyz, {}), &m, &err));
    std::printf("  no end_header: %s\n", err.c_str());
    CHECK(read(write_file("ply_crlf.ply", base + "end_header\r\n", body), &m, &err));  // CRLF headers still read
    CHECK(m.vertices.size() == 12);
}

// A face element with a flags byte before the list is 14 bytes per face; main read 13 and accepted faces shifted by
// one byte (here 3 0 0 instead of 0 0 0).
void test_extra_face_property() {
    const std::string head = std::string(kVertexHead) + "element vertex 4\n" + kXyz +
                             "element face 1\nproperty uchar flags\nproperty list uchar int vertex_indices\nend_header\n";
    std::vector<unsigned char> body(4 * 12, 0);
    body.push_back(3);  // flags
    put_face(&body, 0, 0, 0);
    Mesh m;
    std::string err;
    CHECK(!read(write_file("ply_flags.ply", head, body), &m, &err));
    std::printf("  extra face property: %s\n", err.c_str());
}

}  // namespace

int main(int argc, char** argv) {
    g_dir = argc > 1 ? argv[1] : ".";
    test_round_trip();
    test_wrapping_count();
    test_count_exceeds_file();
    test_end_header();
    test_extra_face_property();
    return check::finish("test_mv_ply");
}
