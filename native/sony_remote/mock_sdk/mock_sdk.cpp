// Simulated camera, see CameraRemote_SDK.h. Configured by environment variables:
//   MOCK_SONY_PHOTO     JPEG "taken" by the camera (required)
//   MOCK_SONY_FRAME     JPEG used as live view (required)
//   MOCK_SONY_SCENARIO  no_camera      nothing is connected
//                       stale_session  the first connection attempt gets no answer
//                       no_focus       no focus and therefore no photo, but only from the second photo on
//                       raw            photos are ARW files
//                       disconnect     the cable is pulled when taking a photo

#include <atomic>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "CameraRemote_SDK.h"

namespace SCRSDK {
namespace {

std::string env(const char* name) {
    const char* value = std::getenv(name);
    return value ? value : "";
}

struct Info final : ICrCameraObjectInfo {
    CrChar* GetModel() const override {
#if defined(_WIN32)
        static CrChar model[] = L"ZV-E10M2";
#else
        static CrChar model[] = "ZV-E10M2";
#endif
        return model;
    }
};

struct Cameras final : ICrEnumCameraObjectInfo {
    Info info;
    CrInt32u GetCount() const override { return 1; }
    const ICrCameraObjectInfo* GetCameraObjectInfo(CrInt32u) const override { return &info; }
    void Release() override { delete this; }
};

std::mutex g_mutex;
IDeviceCallback* g_callback = nullptr;
std::map<CrInt32u, CrInt64u> g_properties;
std::filesystem::path g_save_dir;
std::vector<char> g_frame;
bool g_live_view = false;
int g_connects = 0;
int g_photos = 0;

template <typename Function>
void later(int delay_ms, Function function) {
    std::thread([=] {
        std::this_thread::sleep_for(std::chrono::milliseconds(delay_ms));
        function();
    }).detach();
}

void take_photo() {
    const std::string scenario = env("MOCK_SONY_SCENARIO");
    std::filesystem::path target;
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        const bool focused = g_properties[0x0707] == 0x0102;
        const bool to_host = g_properties[0x0119] != 2;
        if (!focused || !to_host || g_save_dir.empty()) return;  // silently ignored by the camera
        target = g_save_dir / ("DSC0000" + std::to_string(++g_photos) + (scenario == "raw" ? ".ARW" : ".JPG"));
    }
    if (scenario == "disconnect") {
        g_callback->OnDisconnected(0x8208);
        return;
    }
    g_callback->OnWarning(CrNotify_Captured_Event);
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    std::filesystem::copy_file(env("MOCK_SONY_PHOTO"), target, std::filesystem::copy_options::overwrite_existing);
    std::basic_string<CrChar> name = target.string<CrChar>();
    g_callback->OnCompleteDownload(&name[0], 0);
}

}  // namespace

bool Init(CrInt32u) {
    std::cout << "the SDK prints something to stdout" << std::endl;
    std::ifstream file(env("MOCK_SONY_FRAME"), std::ios::binary);
    g_frame.assign(std::istreambuf_iterator<char>(file), {});
    g_properties = {{0x0001, 1}, {0x0109, 2}, {0x0119, 2}, {0x0506, 1}, {0x0508, 0}, {0x0707, 1}};
    return true;
}

bool Release() { return true; }

CrError EnumCameraObjects(ICrEnumCameraObjectInfo** cameras, CrInt8u) {
    if (env("MOCK_SONY_SCENARIO") == "no_camera") return CrError_Generic;
    *cameras = new Cameras;
    return CrError_None;
}

CrError Connect(ICrCameraObjectInfo*, IDeviceCallback* callback, CrDeviceHandle* handle, CrSdkControlMode, CrReconnectingSet) {
    g_callback = callback;
    *handle = 1;
    if (++g_connects == 1 && env("MOCK_SONY_SCENARIO") == "stale_session") return CrError_None;
    later(50, [callback] { callback->OnConnected(CrDeviceConnectionVersion_Mock); });
    return CrError_None;
}

CrError Disconnect(CrDeviceHandle) {
    std::cerr << "mock camera disconnected" << std::endl;
    g_callback->OnDisconnected(0);
    return CrError_None;
}

CrError ReleaseDevice(CrDeviceHandle) { return CrError_None; }

CrError GetSelectDeviceProperties(CrDeviceHandle, CrInt32u, CrInt32u* codes, CrDeviceProperty** properties, CrInt32* found) {
    std::lock_guard<std::mutex> lock(g_mutex);
    const auto entry = g_properties.find(codes[0]);
    if (entry == g_properties.end()) return CrError_Generic;
    *properties = new CrDeviceProperty[1];
    (*properties)[0].code = entry->first;
    (*properties)[0].value = entry->second;
    // the transfer size is a choice only if also storing to the card
    (*properties)[0].settable = entry->first != 0x0707 && (entry->first != 0x0506 || g_properties[0x0119] == 3);
    *found = 1;
    return CrError_None;
}

CrError ReleaseDeviceProperties(CrDeviceHandle, CrDeviceProperty* properties) {
    delete[] properties;
    return CrError_None;
}

void set(CrInt32u code, CrInt64u value) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_properties[code] = value;
}

CrError SetDeviceProperty(CrDeviceHandle, CrDeviceProperty* property) {
    const CrInt32u code = property->code;
    const CrInt64u value = property->value;
    if (code != 0x0001) std::cerr << "mock property " << code << "=" << value << std::endl;
    later(20, [=] { set(code, value); });
    if (code == 0x0001) {
        const bool can_focus = env("MOCK_SONY_SCENARIO") != "no_focus" || g_photos == 0;
        later(value == 2 ? 150 : 20, [=] { set(0x0707, value == 1 ? 1 : (can_focus ? 0x0102 : 0x0202)); });
    }
    return CrError_None;
}

CrError SendCommand(CrDeviceHandle, CrInt32u, CrCommandParam param) {
    if (param == CrCommandParam_Down) later(50, take_photo);
    return CrError_None;
}

CrError SetSaveInfo(CrDeviceHandle, CrChar* path, CrChar*, CrInt32) {
    g_save_dir = path;
    return CrError_None;
}

CrError SetDeviceSetting(CrDeviceHandle, CrInt32u, CrInt32u value) {
    g_live_view = value == 1;
    return CrError_None;
}

CrError GetLiveViewImageInfo(CrDeviceHandle, CrImageInfo* info) {
    info->size = g_live_view ? static_cast<CrInt32u>(g_frame.size()) + 1024 : 0;
    return CrError_None;
}

CrError GetLiveViewImage(CrDeviceHandle, CrImageDataBlock* image) {
    if (!g_live_view) return CrWarning_Frame_NotUpdated;
    std::memcpy(image->data, g_frame.data(), g_frame.size());
    image->image_size = static_cast<CrInt32u>(g_frame.size());
    return CrError_None;
}

}  // namespace SCRSDK
