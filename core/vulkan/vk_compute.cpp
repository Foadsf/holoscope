// SPDX-License-Identifier: Apache-2.0
// Loader, instance and device selection derived from holoscan-core (https://github.com/Foadsf/holoscan-core),
// Apache-2.0 (vk_census.cpp); the generic pipeline cache and dispatch are new.
#include "vk_compute.hpp"

#include <cstring>
#include <map>

#include "vk_dynlib.hpp"
#include "vk_fns.hpp"

namespace holoscope {
namespace {

bool fail(std::string* err, const std::string& msg, VkResult r = VK_SUCCESS) {
    if (err) *err = r == VK_SUCCESS ? msg : msg + " (VkResult " + std::to_string(static_cast<int>(r)) + ")";
    return false;
}

int type_rank(VkPhysicalDeviceType t) {
    switch (t) {
        case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU: return 4;
        case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU: return 3;
        case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU: return 2;
        case VK_PHYSICAL_DEVICE_TYPE_CPU: return 0;
        default: return 1;
    }
}

bool has_ext(const std::vector<VkExtensionProperties>& v, const char* name) {
    for (const auto& e : v)
        if (std::strcmp(e.extensionName, name) == 0) return true;
    return false;
}

struct Pipe {
    VkShaderModule shader = VK_NULL_HANDLE;
    VkDescriptorSetLayout dsl = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipe = VK_NULL_HANDLE;
    uint32_t bindings = 0;
};

struct DevBuf {
    VkBuffer buf = VK_NULL_HANDLE;
    VkDeviceMemory mem = VK_NULL_HANDLE;
    VkDeviceSize size = 0;
    bool cached = false;
    bool coherent = true;
};

}  // namespace

struct VkCompute::Impl {
    VkDynLib lib;
    PFN_vkGetInstanceProcAddr gipa = nullptr;
    VkFns f;
    VkInstance inst = VK_NULL_HANDLE;
    VkPhysicalDevice phys = VK_NULL_HANDLE;
    VkPhysicalDeviceProperties props{};
    VkPhysicalDeviceMemoryProperties memprops{};
    uint32_t qfam = 0;
    VkDevice dev = VK_NULL_HANDLE;
    VkQueue queue = VK_NULL_HANDLE;
    VkCommandPool cpool = VK_NULL_HANDLE;
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    std::map<std::pair<const uint32_t*, uint32_t>, Pipe> pipes;
    std::map<int, DevBuf> slots;  // buffers kept between run_sequence calls (VkBufferArg::slot)

    ~Impl() { destroy(); }

    bool init(std::string* err) {
        std::string tried;
        if (!lib.open({
#if defined(_WIN32)
                "vulkan-1.dll"
#else
                "libvulkan.so.1", "libvulkan.so"
#endif
            },
                      &tried))
            return fail(err, "Vulkan loader not found (tried: " + tried + ")");
        gipa = reinterpret_cast<PFN_vkGetInstanceProcAddr>(lib.sym("vkGetInstanceProcAddr"));
        if (!gipa) return fail(err, "vkGetInstanceProcAddr missing");
        return make_instance(err) && pick_device(err) && make_device(err) && make_cmd(err);
    }

    bool make_instance(std::string* err) {
        auto create = reinterpret_cast<PFN_vkCreateInstance>(gipa(nullptr, "vkCreateInstance"));
        if (!create) return fail(err, "vkCreateInstance missing");
        VkApplicationInfo app{};
        app.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
        app.pApplicationName = "holoscope";
        app.apiVersion = VK_API_VERSION_1_0;
        VkInstanceCreateInfo ci{};
        ci.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
        ci.pApplicationInfo = &app;
        VkResult r = create(&ci, nullptr, &inst);
        if (r != VK_SUCCESS || !inst) return fail(err, "vkCreateInstance failed", r);
#define X(name)                                                    \
    f.name = reinterpret_cast<PFN_##name>(gipa(inst, #name));      \
    if (!f.name) return fail(err, std::string("missing Vulkan entry point ") + #name);
        HOLOSCOPE_VK_FNS(X)
#undef X
        return true;
    }

    bool pick_device(std::string* err) {
        uint32_t n = 0;
        VkResult r = f.vkEnumeratePhysicalDevices(inst, &n, nullptr);
        if (r != VK_SUCCESS || n == 0) return fail(err, "no Vulkan physical devices", r);
        std::vector<VkPhysicalDevice> devs(n);
        r = f.vkEnumeratePhysicalDevices(inst, &n, devs.data());
        if (r < VK_SUCCESS) return fail(err, "vkEnumeratePhysicalDevices failed", r);
        int best = -1;
        for (uint32_t i = 0; i < n; ++i) {
            uint32_t qn = 0;
            f.vkGetPhysicalDeviceQueueFamilyProperties(devs[i], &qn, nullptr);
            std::vector<VkQueueFamilyProperties> qs(qn);
            f.vkGetPhysicalDeviceQueueFamilyProperties(devs[i], &qn, qs.data());
            uint32_t fam = qn;
            for (uint32_t q = 0; q < qn; ++q)
                if ((qs[q].queueFlags & VK_QUEUE_COMPUTE_BIT) && qs[q].queueCount > 0) {
                    fam = q;
                    break;
                }
            if (fam == qn) continue;
            VkPhysicalDeviceProperties p;
            f.vkGetPhysicalDeviceProperties(devs[i], &p);
            if (best < 0 || type_rank(p.deviceType) > best) {
                best = type_rank(p.deviceType);
                phys = devs[i];
                props = p;
                qfam = fam;
            }
        }
        if (!phys) return fail(err, "no Vulkan device with a compute queue");
        f.vkGetPhysicalDeviceMemoryProperties(phys, &memprops);
        return true;
    }

    bool make_device(std::string* err) {
        uint32_t n = 0;
        f.vkEnumerateDeviceExtensionProperties(phys, nullptr, &n, nullptr);
        std::vector<VkExtensionProperties> av(n);
        if (n) f.vkEnumerateDeviceExtensionProperties(phys, nullptr, &n, av.data());
        std::vector<const char*> exts;
        if (has_ext(av, "VK_KHR_portability_subset")) exts.push_back("VK_KHR_portability_subset");
        float prio = 1.0f;
        VkDeviceQueueCreateInfo qi{};
        qi.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;
        qi.queueFamilyIndex = qfam;
        qi.queueCount = 1;
        qi.pQueuePriorities = &prio;
        VkDeviceCreateInfo di{};
        di.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
        di.queueCreateInfoCount = 1;
        di.pQueueCreateInfos = &qi;
        di.enabledExtensionCount = static_cast<uint32_t>(exts.size());
        di.ppEnabledExtensionNames = exts.empty() ? nullptr : exts.data();
        VkResult r = f.vkCreateDevice(phys, &di, nullptr, &dev);
        if (r != VK_SUCCESS) return fail(err, "vkCreateDevice failed", r);
        f.vkGetDeviceQueue(dev, qfam, 0, &queue);
        return queue != VK_NULL_HANDLE || fail(err, "vkGetDeviceQueue returned null");
    }

    bool make_cmd(std::string* err) {
        VkCommandPoolCreateInfo ci{};
        ci.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
        ci.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        ci.queueFamilyIndex = qfam;
        VkResult r = f.vkCreateCommandPool(dev, &ci, nullptr, &cpool);
        if (r != VK_SUCCESS) return fail(err, "vkCreateCommandPool failed", r);
        VkCommandBufferAllocateInfo ai{};
        ai.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
        ai.commandPool = cpool;
        ai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
        ai.commandBufferCount = 1;
        r = f.vkAllocateCommandBuffers(dev, &ai, &cmd);
        return r == VK_SUCCESS || fail(err, "vkAllocateCommandBuffers failed", r);
    }

    bool pipeline(const uint32_t* spv, size_t words, uint32_t nbind, Pipe** out, std::string* err) {
        auto key = std::make_pair(spv, nbind);
        auto it = pipes.find(key);
        if (it != pipes.end()) {
            *out = &it->second;
            return true;
        }
        Pipe p;
        p.bindings = nbind;
        VkShaderModuleCreateInfo si{};
        si.sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;
        si.codeSize = words * sizeof(uint32_t);
        si.pCode = spv;
        VkResult r = f.vkCreateShaderModule(dev, &si, nullptr, &p.shader);
        if (r != VK_SUCCESS) return fail(err, "vkCreateShaderModule failed", r);
        std::vector<VkDescriptorSetLayoutBinding> b(nbind);
        for (uint32_t i = 0; i < nbind; ++i) {
            b[i] = VkDescriptorSetLayoutBinding{};
            b[i].binding = i;
            b[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
            b[i].descriptorCount = 1;
            b[i].stageFlags = VK_SHADER_STAGE_COMPUTE_BIT;
        }
        VkDescriptorSetLayoutCreateInfo li{};
        li.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;
        li.bindingCount = nbind;
        li.pBindings = b.data();
        r = f.vkCreateDescriptorSetLayout(dev, &li, nullptr, &p.dsl);
        if (r != VK_SUCCESS) return destroy_pipe(p), fail(err, "vkCreateDescriptorSetLayout failed", r);
        VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, 128};
        VkPipelineLayoutCreateInfo pli{};
        pli.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;
        pli.setLayoutCount = 1;
        pli.pSetLayouts = &p.dsl;
        pli.pushConstantRangeCount = 1;
        pli.pPushConstantRanges = &pr;
        r = f.vkCreatePipelineLayout(dev, &pli, nullptr, &p.layout);
        if (r != VK_SUCCESS) return destroy_pipe(p), fail(err, "vkCreatePipelineLayout failed", r);
        VkComputePipelineCreateInfo pi{};
        pi.sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO;
        pi.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
        pi.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
        pi.stage.module = p.shader;
        pi.stage.pName = "main";
        pi.layout = p.layout;
        r = f.vkCreateComputePipelines(dev, VK_NULL_HANDLE, 1, &pi, nullptr, &p.pipe);
        if (r != VK_SUCCESS) return destroy_pipe(p), fail(err, "vkCreateComputePipelines failed", r);
        *out = &pipes.emplace(key, p).first->second;
        return true;
    }

    void destroy_pipe(Pipe& p) {
        if (p.pipe) f.vkDestroyPipeline(dev, p.pipe, nullptr);
        if (p.layout) f.vkDestroyPipelineLayout(dev, p.layout, nullptr);
        if (p.dsl) f.vkDestroyDescriptorSetLayout(dev, p.dsl, nullptr);
        if (p.shader) f.vkDestroyShaderModule(dev, p.shader, nullptr);
        p = Pipe();
    }

    // cached: prefer host-cached memory (read back by the host; uncached reads are slow), else any coherent type
    bool make_buf(VkDeviceSize size, DevBuf* b, std::string* err, bool cached = false) {
        VkBufferCreateInfo bi{};
        bi.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        bi.size = size;
        bi.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;
        bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        VkResult r = f.vkCreateBuffer(dev, &bi, nullptr, &b->buf);
        if (r != VK_SUCCESS) return fail(err, "vkCreateBuffer failed", r);
        VkMemoryRequirements mr;
        f.vkGetBufferMemoryRequirements(dev, b->buf, &mr);
        const VkMemoryPropertyFlags vis = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,
                                    coh = VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,
                                    cac = VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
        // cached: host-cached and coherent, else host-cached (flushed and invalidated around host access, as on
        // Mali), else coherent; otherwise coherent
        const VkMemoryPropertyFlags order_cached[3] = {vis | cac | coh, vis | cac, vis | coh};
        const VkMemoryPropertyFlags order_plain[1] = {vis | coh};
        const VkMemoryPropertyFlags* order = cached ? order_cached : order_plain;
        const int norder = cached ? 3 : 1;
        uint32_t type = memprops.memoryTypeCount;
        for (int o = 0; o < norder && type == memprops.memoryTypeCount; ++o)
            for (uint32_t i = 0; i < memprops.memoryTypeCount; ++i)
                if ((mr.memoryTypeBits & (1u << i)) && (memprops.memoryTypes[i].propertyFlags & order[o]) == order[o]) {
                    type = i;
                    break;
                }
        // every failure below frees what was made, so a slot is never left holding a half-made buffer (issue #93)
        if (type == memprops.memoryTypeCount) {
            free_buf(b);
            return fail(err, "no host-visible coherent memory type");
        }
        b->coherent = (memprops.memoryTypes[type].propertyFlags & coh) != 0;
        VkMemoryAllocateInfo mi{};
        mi.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
        mi.allocationSize = mr.size;
        mi.memoryTypeIndex = type;
        r = f.vkAllocateMemory(dev, &mi, nullptr, &b->mem);
        if (r != VK_SUCCESS) {
            free_buf(b);
            return fail(err, "vkAllocateMemory failed", r);
        }
        r = f.vkBindBufferMemory(dev, b->buf, b->mem, 0);
        if (r != VK_SUCCESS) {
            free_buf(b);
            return fail(err, "vkBindBufferMemory failed", r);
        }
        b->size = size;
        b->cached = cached;
        return true;
    }

    // Submits cmd and waits for it. A wait that fails or times out leaves the work in flight: the queue is drained
    // before the fence (and, in the callers, the descriptor pool and buffers) are destroyed (issue #93).
    VkResult submit_wait(uint64_t timeout_ns) {
        VkFenceCreateInfo fi{};
        fi.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
        VkFence fence = VK_NULL_HANDLE;
        VkResult r = f.vkCreateFence(dev, &fi, nullptr, &fence);
        if (r != VK_SUCCESS) return r;
        VkSubmitInfo si{};
        si.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
        si.commandBufferCount = 1;
        si.pCommandBuffers = &cmd;
        r = f.vkQueueSubmit(queue, 1, &si, fence);
        if (r == VK_SUCCESS) {
            r = f.vkWaitForFences(dev, 1, &fence, VK_TRUE, timeout_ns);
            if (r != VK_SUCCESS) f.vkQueueWaitIdle(queue);
        }
        f.vkDestroyFence(dev, fence, nullptr);
        return r;
    }

    // The shaders' writes made visible to host reads of mapped memory (as at the end of run_seq).
    void host_read_barrier() {
        VkMemoryBarrier mb{};
        mb.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER;
        mb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        mb.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
        f.vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &mb, 0,
                               nullptr, 0, nullptr);
    }

    // Maps b and hands the mapping to fn: write (the host fills it) or read (the host reads the device's results).
    // Non-coherent memory is invalidated before a read and flushed after a write.
    template <class Fn>
    bool with_map(DevBuf& b, bool write, Fn&& fn, std::string* err) {
        void* p = nullptr;
        VkResult r = f.vkMapMemory(dev, b.mem, 0, VK_WHOLE_SIZE, 0, &p);
        if (r != VK_SUCCESS || !p) return fail(err, "vkMapMemory failed", r);
        VkMappedMemoryRange range{};
        range.sType = VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE;
        range.memory = b.mem;
        range.offset = 0;
        range.size = VK_WHOLE_SIZE;
        if (!b.coherent && !write) f.vkInvalidateMappedMemoryRanges(dev, 1, &range);
        fn(p);
        if (!b.coherent && write) f.vkFlushMappedMemoryRanges(dev, 1, &range);
        f.vkUnmapMemory(dev, b.mem);
        return true;
    }

    void free_buf(DevBuf* b) {
        if (b->buf) f.vkDestroyBuffer(dev, b->buf, nullptr);
        if (b->mem) f.vkFreeMemory(dev, b->mem, nullptr);
        *b = DevBuf();
    }

    bool copy(DevBuf& b, void* host, size_t n, bool to_device, std::string* err) {
        return with_map(b, to_device, [&](void* p) {
            if (to_device) {
                if (host && n) std::memcpy(p, host, n);
            } else {
                std::memcpy(host, p, n);
            }
        }, err);
    }

    bool run(const uint32_t* spv, size_t words, std::vector<VkBufferArg>& bufs, const void* push, uint32_t push_bytes,
             uint32_t gx, uint32_t gy, uint32_t gz, std::string* err) {
        if (!spv || !words || bufs.empty() || push_bytes > 128 || (push_bytes && !push) || !gx || !gy || !gz)
            return fail(err, "invalid arguments");
        const auto& lim = props.limits;
        if (gx > lim.maxComputeWorkGroupCount[0] || gy > lim.maxComputeWorkGroupCount[1] ||
            gz > lim.maxComputeWorkGroupCount[2])
            return fail(err, "dispatch too large for this device");
        for (const auto& b : bufs)
            if (b.bytes == 0 || b.bytes > lim.maxStorageBufferRange) return fail(err, "buffer size out of range");
        Pipe* p = nullptr;
        if (!pipeline(spv, words, static_cast<uint32_t>(bufs.size()), &p, err)) return false;
        std::vector<DevBuf> dbufs(bufs.size());
        VkDescriptorPool pool = VK_NULL_HANDLE;
        bool ok = true;
        for (size_t i = 0; ok && i < bufs.size(); ++i) {
            ok = make_buf((bufs[i].bytes + 3) & ~static_cast<VkDeviceSize>(3), &dbufs[i], err);
            if (ok && bufs[i].upload) ok = copy(dbufs[i], bufs[i].host, bufs[i].bytes, true, err);
        }
        if (ok) {
            VkDescriptorPoolSize ps{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, static_cast<uint32_t>(bufs.size())};
            VkDescriptorPoolCreateInfo dpi{};
            dpi.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
            dpi.maxSets = 1;
            dpi.poolSizeCount = 1;
            dpi.pPoolSizes = &ps;
            VkResult r = f.vkCreateDescriptorPool(dev, &dpi, nullptr, &pool);
            ok = r == VK_SUCCESS || fail(err, "vkCreateDescriptorPool failed", r);
        }
        VkDescriptorSet set = VK_NULL_HANDLE;
        if (ok) {
            VkDescriptorSetAllocateInfo ai{};
            ai.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
            ai.descriptorPool = pool;
            ai.descriptorSetCount = 1;
            ai.pSetLayouts = &p->dsl;
            VkResult r = f.vkAllocateDescriptorSets(dev, &ai, &set);
            ok = r == VK_SUCCESS || fail(err, "vkAllocateDescriptorSets failed", r);
        }
        if (ok) {
            std::vector<VkDescriptorBufferInfo> bi(bufs.size());
            std::vector<VkWriteDescriptorSet> wr(bufs.size());
            for (size_t i = 0; i < bufs.size(); ++i) {
                bi[i] = {dbufs[i].buf, 0, VK_WHOLE_SIZE};
                wr[i] = VkWriteDescriptorSet{};
                wr[i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
                wr[i].dstSet = set;
                wr[i].dstBinding = static_cast<uint32_t>(i);
                wr[i].descriptorCount = 1;
                wr[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
                wr[i].pBufferInfo = &bi[i];
            }
            f.vkUpdateDescriptorSets(dev, static_cast<uint32_t>(wr.size()), wr.data(), 0, nullptr);
            ok = record_submit(p, set, push, push_bytes, gx, gy, gz, err);
        }
        for (size_t i = 0; ok && i < bufs.size(); ++i)
            if (bufs[i].download) ok = copy(dbufs[i], bufs[i].host, bufs[i].bytes, false, err);
        if (pool) f.vkDestroyDescriptorPool(dev, pool, nullptr);
        for (auto& b : dbufs) free_buf(&b);
        return ok;
    }

    bool record_submit(Pipe* p, VkDescriptorSet set, const void* push, uint32_t push_bytes, uint32_t gx,
                       uint32_t gy, uint32_t gz, std::string* err) {
        f.vkResetCommandBuffer(cmd, 0);
        VkCommandBufferBeginInfo bi{};
        bi.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
        bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        VkResult r = f.vkBeginCommandBuffer(cmd, &bi);
        if (r != VK_SUCCESS) return fail(err, "vkBeginCommandBuffer failed", r);
        f.vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p->pipe);
        f.vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p->layout, 0, 1, &set, 0, nullptr);
        if (push_bytes) f.vkCmdPushConstants(cmd, p->layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, push_bytes, push);
        f.vkCmdDispatch(cmd, gx, gy, gz);
        host_read_barrier();
        r = f.vkEndCommandBuffer(cmd);
        if (r != VK_SUCCESS) return fail(err, "vkEndCommandBuffer failed", r);
        r = submit_wait(30ull * 1000000000ull);
        return r == VK_SUCCESS || fail(err, "dispatch submit/wait failed", r);
    }

    bool run_seq(std::vector<VkBufferArg>& bufs, const std::vector<VkStep>& steps, std::string* err) {
        if (bufs.empty() || steps.empty()) return fail(err, "invalid arguments");
        const auto& lim = props.limits;
        for (const auto& b : bufs)
            if (b.bytes == 0 || b.bytes > lim.maxStorageBufferRange) return fail(err, "buffer size out of range");
        std::vector<Pipe*> pp(steps.size(), nullptr);
        uint32_t ndesc = 0;
        for (size_t s = 0; s < steps.size(); ++s) {
            const VkStep& st = steps[s];
            if (!st.spirv || !st.words || st.bindings.empty() || st.push.size() > 128 || !st.gx || !st.gy || !st.gz)
                return fail(err, "invalid step");
            if (st.gx > lim.maxComputeWorkGroupCount[0] || st.gy > lim.maxComputeWorkGroupCount[1] ||
                st.gz > lim.maxComputeWorkGroupCount[2])
                return fail(err, "dispatch too large for this device");
            for (uint32_t b : st.bindings)
                if (b >= bufs.size()) return fail(err, "step binds a buffer that does not exist");
            if (!pipeline(st.spirv, st.words, static_cast<uint32_t>(st.bindings.size()), &pp[s], err)) return false;
            ndesc += static_cast<uint32_t>(st.bindings.size());
        }
        std::vector<DevBuf> dbufs(bufs.size());
        VkDescriptorPool pool = VK_NULL_HANDLE;
        bool ok = true;
        for (size_t i = 0; ok && i < bufs.size(); ++i) {
            const VkBufferArg& a = bufs[i];
            const VkDeviceSize need = (a.bytes + 3) & ~static_cast<VkDeviceSize>(3);
            if (a.slot >= 0) {
                DevBuf& s = slots[a.slot];
                if (s.buf && (s.size < need || s.cached != a.download)) free_buf(&s);
                if (!s.buf) ok = make_buf(need, &s, err, a.download);
                dbufs[i] = s;
            } else {
                ok = make_buf(need, &dbufs[i], err, a.read != nullptr);
            }
            if (ok && a.upload && a.fill) ok = with_map(dbufs[i], true, [&](void* p) { a.fill(p); }, err);
            else if (ok && a.upload && a.host) ok = copy(dbufs[i], a.host, a.bytes, true, err);
        }
        if (ok) {
            VkDescriptorPoolSize ps{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, ndesc};
            VkDescriptorPoolCreateInfo dpi{};
            dpi.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
            dpi.maxSets = static_cast<uint32_t>(steps.size());
            dpi.poolSizeCount = 1;
            dpi.pPoolSizes = &ps;
            VkResult r = f.vkCreateDescriptorPool(dev, &dpi, nullptr, &pool);
            ok = r == VK_SUCCESS || fail(err, "vkCreateDescriptorPool failed", r);
        }
        std::vector<VkDescriptorSet> sets(steps.size(), VK_NULL_HANDLE);
        for (size_t s = 0; ok && s < steps.size(); ++s) {
            VkDescriptorSetAllocateInfo ai{};
            ai.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
            ai.descriptorPool = pool;
            ai.descriptorSetCount = 1;
            ai.pSetLayouts = &pp[s]->dsl;
            VkResult r = f.vkAllocateDescriptorSets(dev, &ai, &sets[s]);
            ok = r == VK_SUCCESS || fail(err, "vkAllocateDescriptorSets failed", r);
            if (!ok) break;
            const auto& bind = steps[s].bindings;
            std::vector<VkDescriptorBufferInfo> bi(bind.size());
            std::vector<VkWriteDescriptorSet> wr(bind.size());
            for (size_t i = 0; i < bind.size(); ++i) {
                bi[i] = {dbufs[bind[i]].buf, 0, VK_WHOLE_SIZE};
                wr[i] = VkWriteDescriptorSet{};
                wr[i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
                wr[i].dstSet = sets[s];
                wr[i].dstBinding = static_cast<uint32_t>(i);
                wr[i].descriptorCount = 1;
                wr[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
                wr[i].pBufferInfo = &bi[i];
            }
            f.vkUpdateDescriptorSets(dev, static_cast<uint32_t>(wr.size()), wr.data(), 0, nullptr);
        }
        if (ok) {
            f.vkResetCommandBuffer(cmd, 0);
            VkCommandBufferBeginInfo cbi{};
            cbi.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
            cbi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
            VkResult r = f.vkBeginCommandBuffer(cmd, &cbi);
            ok = r == VK_SUCCESS || fail(err, "vkBeginCommandBuffer failed", r);
            for (size_t s = 0; ok && s < steps.size(); ++s) {
                const VkStep& st = steps[s];
                if (s > 0) {
                    VkMemoryBarrier mb{};
                    mb.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER;
                    mb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
                    mb.dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
                    f.vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                                           VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 1, &mb, 0, nullptr, 0, nullptr);
                }
                f.vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pp[s]->pipe);
                f.vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pp[s]->layout, 0, 1, &sets[s], 0,
                                          nullptr);
                if (!st.push.empty())
                    f.vkCmdPushConstants(cmd, pp[s]->layout, VK_SHADER_STAGE_COMPUTE_BIT, 0,
                                         static_cast<uint32_t>(st.push.size()), st.push.data());
                f.vkCmdDispatch(cmd, st.gx, st.gy, st.gz);
            }
            if (ok) {
                host_read_barrier();
                r = f.vkEndCommandBuffer(cmd);
                ok = r == VK_SUCCESS || fail(err, "vkEndCommandBuffer failed", r);
            }
            if (ok) {
                r = submit_wait(60ull * 1000000000ull);
                ok = r == VK_SUCCESS || fail(err, "sequence submit/wait failed", r);
            }
        }
        for (size_t i = 0; ok && i < bufs.size(); ++i) {
            if (!bufs[i].download) continue;
            if (bufs[i].read) ok = with_map(dbufs[i], false, [&](void* p) { bufs[i].read(p); }, err);
            else ok = copy(dbufs[i], bufs[i].host, bufs[i].bytes, false, err);
        }
        if (pool) f.vkDestroyDescriptorPool(dev, pool, nullptr);
        for (size_t i = 0; i < dbufs.size(); ++i)
            if (bufs[i].slot < 0) free_buf(&dbufs[i]);
        return ok;
    }

    void release_slots() {
        for (auto& kv : slots) free_buf(&kv.second);
        slots.clear();
    }

    bool reserve_slot(int slot, size_t bytes, bool cached, std::string* err) {
        if (slot < 0 || bytes == 0 || bytes > props.limits.maxStorageBufferRange) return fail(err, "invalid slot");
        const VkDeviceSize need = (bytes + 3) & ~static_cast<VkDeviceSize>(3);
        DevBuf& s = slots[slot];
        if (s.buf && (s.size < need || s.cached != cached)) free_buf(&s);
        if (!s.buf && !make_buf(need, &s, err, cached)) return false;
        return with_map(s, true, [&](void* p) { std::memset(p, 0, static_cast<size_t>(s.size)); }, err);
    }

    void destroy() {
        if (dev) {
            release_slots();
            for (auto& kv : pipes) destroy_pipe(kv.second);
            pipes.clear();
            if (cpool) f.vkDestroyCommandPool(dev, cpool, nullptr);
            f.vkDestroyDevice(dev, nullptr);
        }
        if (inst && f.vkDestroyInstance) f.vkDestroyInstance(inst, nullptr);
        cpool = VK_NULL_HANDLE;
        dev = VK_NULL_HANDLE;
        inst = VK_NULL_HANDLE;
    }
};

VkCompute::VkCompute(std::unique_ptr<Impl> impl) : impl_(std::move(impl)) {}
VkCompute::~VkCompute() = default;

std::unique_ptr<VkCompute> VkCompute::create(std::string* err) {
    try {
        std::unique_ptr<Impl> impl(new Impl());
        if (!impl->init(err)) return nullptr;
        return std::unique_ptr<VkCompute>(new VkCompute(std::move(impl)));
    } catch (...) {
        if (err) *err = "exception while initialising Vulkan";
        return nullptr;
    }
}

bool VkCompute::run(const uint32_t* spirv, size_t words, std::vector<VkBufferArg>& bufs, const void* push,
                    uint32_t push_bytes, uint32_t gx, uint32_t gy, uint32_t gz, std::string* err) {
    try {
        return impl_->run(spirv, words, bufs, push, push_bytes, gx, gy, gz, err);
    } catch (...) {
        return fail(err, "exception during Vulkan dispatch");
    }
}

bool VkCompute::run_sequence(std::vector<VkBufferArg>& bufs, const std::vector<VkStep>& steps, std::string* err) {
    try {
        return impl_->run_seq(bufs, steps, err);
    } catch (...) {
        return fail(err, "exception during Vulkan sequence");
    }
}

void VkCompute::release_slots() { impl_->release_slots(); }

bool VkCompute::reserve_slot(int slot, size_t bytes, bool cached, std::string* err) {
    try {
        return impl_->reserve_slot(slot, bytes, cached, err);
    } catch (...) {
        if (err) *err = "exception";
        return false;
    }
}

std::vector<std::string> VkCompute::device_extensions() const {
    std::vector<std::string> out;
    uint32_t n = 0;
    if (impl_->f.vkEnumerateDeviceExtensionProperties(impl_->phys, nullptr, &n, nullptr) != VK_SUCCESS || !n) return out;
    std::vector<VkExtensionProperties> v(n);
    if (impl_->f.vkEnumerateDeviceExtensionProperties(impl_->phys, nullptr, &n, v.data()) < VK_SUCCESS) return out;
    for (uint32_t i = 0; i < n; ++i) out.emplace_back(v[i].extensionName);
    return out;
}

std::string VkCompute::device_name() const { return impl_->props.deviceName; }

std::string VkCompute::api_version() const {
    const uint32_t v = impl_->props.apiVersion;
    return std::to_string(VK_VERSION_MAJOR(v)) + "." + std::to_string(VK_VERSION_MINOR(v)) + "." +
           std::to_string(VK_VERSION_PATCH(v));
}

std::string VkCompute::device_type() const {
    switch (impl_->props.deviceType) {
        case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU: return "discrete";
        case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU: return "integrated";
        case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU: return "virtual";
        case VK_PHYSICAL_DEVICE_TYPE_CPU: return "cpu";
        default: return "other";
    }
}

uint64_t VkCompute::max_buffer_bytes() const { return impl_->props.limits.maxStorageBufferRange; }

}  // namespace holoscope
