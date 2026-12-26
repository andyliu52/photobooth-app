// Helper process that connects photobooth-app to a Sony camera using Sony's Camera Remote SDK.
//
// Why a separate process: the SDK looks for its CrAdapter folder next to the running executable, which would be
// python.exe otherwise. Also a crash or hang in the SDK cannot take down the photobooth.
//
// stdin, one command per line:
//   liveview on|off
//   capture <id>
//   quit              (closing stdin has the same effect, so the camera is released if the app dies)
//
// stdout, binary messages: 1 byte type, 4 byte little endian payload length, payload
//   'F'  live view frame (JPEG)
//   'E'  event (JSON), see the send_event() calls
//
// All SDK calls are issued from the main thread. SDK callbacks arrive on threads of the SDK, they only set state.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
// needs to be included after windows.h
#include <shellapi.h>
#include <fcntl.h>
#include <io.h>
#else
#include <unistd.h>
#endif

#include "CameraRemote_SDK.h"
#include "CrCommandData.h"
#include "CrDeviceProperty.h"
#include "IDeviceCallback.h"

namespace SDK = SCRSDK;
using Clock = std::chrono::steady_clock;
using std::chrono::milliseconds;

namespace {

// Property codes and values, numeric because some of their names changed between SDK releases.
constexpr CrInt32u kPropS1 = 0x0001;  // shutter button half pressed
constexpr CrInt64u kS1Unlocked = 1;
constexpr CrInt64u kS1Locked = 2;
constexpr CrInt32u kPropFocusMode = 0x0109;
constexpr CrInt64u kFocusModeManual = 1;
constexpr CrInt32u kPropStillStoreDestination = 0x0119;
constexpr CrInt64u kStoreHost = 1;
constexpr CrInt64u kStoreHostAndCard = 3;
constexpr CrInt32u kPropStillTransferSize = 0x0506;  // 0: original, 1: 2 megapixel
constexpr CrInt64u kTransferOriginal = 0;
constexpr CrInt32u kPropLiveViewQuality = 0x0508;  // 0: low, 1: high
constexpr CrInt64u kLiveViewHigh = 1;
constexpr CrInt32u kPropFocusIndication = 0x0707;
constexpr CrInt64u kFocusedAfS = 0x0102;
constexpr CrInt64u kNotFocusedAfS = 0x0202;
constexpr CrInt64u kFocusedAfC = 0x0103;

constexpr CrInt32u kMaxFrameBytes = 32 * 1024 * 1024;

struct Options {
    std::string save_dir;
    bool save_to_card = false;
    int focus_timeout_ms = 1500;
    int capture_timeout_ms = 10000;
    int fps = 20;
};

// ---- text conversion -------------------------------------------------------------------------------------------

#if defined(_WIN32)
std::string narrow(const wchar_t* text) {
    if (!text || !*text) return {};
    const int size = WideCharToMultiByte(CP_UTF8, 0, text, -1, nullptr, 0, nullptr, nullptr);
    if (size <= 1) return {};
    std::string out(static_cast<size_t>(size), '\0');
    WideCharToMultiByte(CP_UTF8, 0, text, -1, &out[0], size, nullptr, nullptr);
    out.resize(static_cast<size_t>(size) - 1);
    return out;
}

std::string to_utf8(const CrChar* text) { return narrow(reinterpret_cast<const wchar_t*>(text)); }

std::vector<CrChar> to_crchar(const std::string& text) {
    const int size = MultiByteToWideChar(CP_UTF8, 0, text.c_str(), -1, nullptr, 0);
    std::vector<CrChar> out(static_cast<size_t>(size > 0 ? size : 1), 0);
    if (size > 0) MultiByteToWideChar(CP_UTF8, 0, text.c_str(), -1, reinterpret_cast<wchar_t*>(out.data()), size);
    return out;
}
#else
std::string to_utf8(const CrChar* text) { return text ? std::string(text) : std::string(); }

std::vector<CrChar> to_crchar(const std::string& text) {
    std::vector<CrChar> out(text.begin(), text.end());
    out.push_back(0);
    return out;
}
#endif

std::string json_string(const std::string& text) {
    std::string out = "\"";
    for (const char c : text) {
        if (c == '"' || c == '\\') {
            out += '\\';
            out += c;
        } else if (static_cast<unsigned char>(c) < 0x20) {
            char buffer[8];
            std::snprintf(buffer, sizeof(buffer), "\\u%04x", static_cast<unsigned>(static_cast<unsigned char>(c)));
            out += buffer;
        } else {
            out += c;
        }
    }
    return out + "\"";
}

std::string hex(long long code) {
    std::ostringstream out;
    out << "0x" << std::hex << (static_cast<unsigned long long>(code) & 0xFFFFFFFFULL);
    return out.str();
}

// ---- output ----------------------------------------------------------------------------------------------------

int g_out = -1;
std::mutex g_out_mutex;

// The SDK may print to stdout, which would corrupt the messages. Keep the original stdout for us and let everybody else
// write to stderr.
void claim_stdout() {
#if defined(_WIN32)
    g_out = _dup(_fileno(stdout));
    _setmode(g_out, _O_BINARY);
    _dup2(_fileno(stderr), _fileno(stdout));
#else
    g_out = dup(STDOUT_FILENO);
    dup2(STDERR_FILENO, STDOUT_FILENO);
#endif
}

bool write_all(const uint8_t* data, size_t size) {
    while (size > 0) {
#if defined(_WIN32)
        const int written = _write(g_out, data, static_cast<unsigned>(std::min<size_t>(size, 1 << 20)));
#else
        const ssize_t written = write(g_out, data, size);
#endif
        if (written <= 0) return false;
        data += written;
        size -= static_cast<size_t>(written);
    }
    return true;
}

void send_message(char type, const uint8_t* data, size_t size) {
    const auto length = static_cast<uint32_t>(size);
    const uint8_t header[5] = {static_cast<uint8_t>(type), static_cast<uint8_t>(length), static_cast<uint8_t>(length >> 8),
                               static_cast<uint8_t>(length >> 16), static_cast<uint8_t>(length >> 24)};
    std::lock_guard<std::mutex> lock(g_out_mutex);
    // the app is gone if this fails, the closed stdin ends the helper then
    if (write_all(header, sizeof(header))) write_all(data, size);
}

void send_event(const std::string& name, const std::string& fields = "") {
    const std::string json = "{\"event\":" + json_string(name) + (fields.empty() ? "" : "," + fields) + "}";
    send_message('E', reinterpret_cast<const uint8_t*>(json.data()), json.size());
}

void send_log(const std::string& level, const std::string& message) {
    send_event("log", "\"level\":" + json_string(level) + ",\"message\":" + json_string(message));
}

// ---- input -----------------------------------------------------------------------------------------------------

class Commands {
   public:
    void start() {
        std::thread([this] {
            std::string line;
            while (std::getline(std::cin, line)) {
                if (!line.empty() && line.back() == '\r') line.pop_back();
                if (line == "quit") break;
                std::lock_guard<std::mutex> lock(mutex_);
                queue_.push_back(line);
                condition_.notify_all();
            }
            std::lock_guard<std::mutex> lock(mutex_);
            quit_ = true;
            condition_.notify_all();
        }).detach();
    }

    bool quit() const { return quit_; }

    bool next(std::string* line, milliseconds timeout) {
        std::unique_lock<std::mutex> lock(mutex_);
        condition_.wait_for(lock, timeout, [this] { return quit_ || !queue_.empty(); });
        if (quit_ || queue_.empty()) return false;
        *line = queue_.front();
        queue_.pop_front();
        return true;
    }

   private:
    std::mutex mutex_;
    std::condition_variable condition_;
    std::deque<std::string> queue_;
    std::atomic<bool> quit_{false};
};

// ---- camera ----------------------------------------------------------------------------------------------------

class Callback final : public SDK::IDeviceCallback {
   public:
    std::atomic<bool> connected{false};
    std::atomic<bool> disconnected{false};
    std::atomic<CrInt32u> disconnect_reason{0};
    std::atomic<unsigned> exposures{0};

    void OnConnected(SDK::DeviceConnectionVersioin) override { connected = true; }

    void OnDisconnected(CrInt32u error) override {
        disconnect_reason = error;
        disconnected = true;
    }

    void OnCompleteDownload(CrChar* filename, CrInt32u) override {
        std::lock_guard<std::mutex> lock(mutex_);
        downloads_.push_back(to_utf8(filename));
    }

    void OnWarning(CrInt32u warning) override {
        if (warning == SDK::CrNotify_Captured_Event) {
            exposures++;
        } else {
            send_log("debug", "camera warning " + hex(warning));
        }
    }

    void OnError(CrInt32u error) override { send_log("warning", "camera error " + hex(error)); }

    bool pop_download(std::string* path) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (downloads_.empty()) return false;
        *path = downloads_.front();
        downloads_.pop_front();
        return true;
    }

   private:
    std::mutex mutex_;
    std::deque<std::string> downloads_;
};

bool is_jpeg(const std::string& path) {
    std::string extension = path.substr(path.find_last_of('.') + 1);
    std::transform(extension.begin(), extension.end(), extension.begin(),
                   [](char c) { return (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c; });
    return extension == "jpg" || extension == "jpeg";
}

class Camera {
   public:
    Camera(const Options& options, Commands& commands) : options_(options), commands_(commands) {}

    // returns an error message, empty if connected
    std::string connect() {
        SDK::ICrEnumCameraObjectInfo* cameras = nullptr;
        const auto enum_error = SDK::EnumCameraObjects(&cameras, 3);
        if (!cameras || cameras->GetCount() == 0) {
            if (cameras) cameras->Release();
            std::string message = "no Sony camera found, check that it is switched on, set to 'Remote Shoot (PC Remote)' and uses Sony's USB driver";
            if (enum_error != SDK::CrError_None) message += " (" + hex(enum_error) + ")";
            return message;
        }

        auto* info = const_cast<SDK::ICrCameraObjectInfo*>(cameras->GetCameraObjectInfo(0));
        model_ = to_utf8(info->GetModel());

        // If the previous session was not closed properly the camera still holds it, and the first attempt only cleans up.
        std::string message;
        for (int attempt = 0; attempt < 2 && !commands_.quit(); attempt++) {
            message = open(info);
            if (message.empty()) break;
            send_log("warning", message);
        }
        cameras->Release();
        if (!message.empty()) return message;
        if (!handle_) return "stopped while connecting";

        configure();
        return {};
    }

    void disconnect() {
        if (!handle_) return;
        SDK::Disconnect(handle_);
        const auto deadline = Clock::now() + milliseconds(2000);
        while (!callback_.disconnected && Clock::now() < deadline) std::this_thread::sleep_for(milliseconds(10));
        SDK::ReleaseDevice(handle_);
        handle_ = 0;
    }

    void run() {
        while (!commands_.quit() && !callback_.disconnected) {
            std::string line;
            if (commands_.next(&line, idle_time())) {
                handle(line);
            }
            report_unrequested_files();
            send_frame_if_due();
        }
    }

    const std::string& model() const { return model_; }
    bool lost() const { return callback_.disconnected; }
    CrInt32u lost_reason() const { return callback_.disconnect_reason; }

   private:
    std::string open(SDK::ICrCameraObjectInfo* info) {
        callback_.connected = false;
        callback_.disconnected = false;

        const auto error = SDK::Connect(info, &callback_, &handle_, SDK::CrSdkControlMode_Remote, SDK::CrReconnecting_OFF);
        if (error != SDK::CrError_None) {
            handle_ = 0;
            return "connecting to " + model_ + " failed (" + hex(error) + ")";
        }

        const auto deadline = Clock::now() + milliseconds(10000);
        while (!callback_.connected && !callback_.disconnected && !commands_.quit() && Clock::now() < deadline) {
            std::this_thread::sleep_for(milliseconds(10));
        }
        if (callback_.connected && !callback_.disconnected) return {};

        const CrInt32u reason = callback_.disconnect_reason;
        disconnect();
        return model_ + " did not accept the connection" + (reason ? " (" + hex(reason) + ")" : "");
    }

    void configure() {
        // The properties are loaded in the background after connecting.
        CrInt64u value = 0;
        const auto deadline = Clock::now() + milliseconds(5000);
        while (!get_property(kPropStillStoreDestination, &value) && !callback_.disconnected && Clock::now() < deadline) {
            std::this_thread::sleep_for(milliseconds(50));
        }

        auto path = to_crchar(options_.save_dir);
        auto prefix = to_crchar("");
        const auto error = SDK::SetSaveInfo(handle_, path.data(), prefix.data(), -1);
        if (error != SDK::CrError_None) send_log("error", "the folder for photos was not accepted (" + hex(error) + ")");

        // The transfer size only exists as a choice while also storing to the card, so set the destination first.
        require_property(kPropStillStoreDestination, options_.save_to_card ? kStoreHostAndCard : kStoreHost,
                         "Still Img. Save Dest. (set it to 'Destination Only' or 'Dest.+Camera' on the camera)");
        if (options_.save_to_card) {
            require_property(kPropStillTransferSize, kTransferOriginal, "Save Image Size (set it to 'Original' on the camera)");
        }

        set_property(kPropLiveViewQuality, kLiveViewHigh);  // nice to have, ignored if not supported
    }

    bool get_property(CrInt32u code, CrInt64u* value, SDK::CrDeviceProperty* property = nullptr) {
        SDK::CrDeviceProperty* list = nullptr;
        CrInt32 count = 0;
        const auto error = SDK::GetSelectDeviceProperties(handle_, 1, &code, &list, &count);
        const bool found = error == SDK::CrError_None && list && count > 0;
        if (found) {
            *value = list[0].GetCurrentValue() & 0xFFFFFFFFULL;
            if (property) *property = list[0];
        }
        if (list) SDK::ReleaseDeviceProperties(handle_, list);
        return found;
    }

    // Changes the value of the property as reported by the camera, so its data type does not need to be known.
    // Use force to write regardless of the reported state, because it lags behind for things that change quickly.
    bool set_property(CrInt32u code, CrInt64u value, bool force = false) {
        SDK::CrDeviceProperty property;
        CrInt64u current = 0;
        if (!get_property(code, &current, &property)) return false;
        if (!force && current == value) return true;
        if (!force && !property.IsSetEnableCurrentValue()) return false;
        property.SetCurrentValue(value);
        return SDK::SetDeviceProperty(handle_, &property) == SDK::CrError_None;
    }

    void require_property(CrInt32u code, CrInt64u value, const std::string& name) {
        // it takes a moment until a changed value can be read
        const auto deadline = Clock::now() + milliseconds(2000);
        do {
            CrInt64u current = 0;
            if (get_property(code, &current) && current == value) return;
            set_property(code, value);
            std::this_thread::sleep_for(milliseconds(200));
        } while (!callback_.disconnected && Clock::now() < deadline);
        send_log("warning", "could not set " + name);
    }

    void handle(const std::string& line) {
        std::istringstream input(line);
        std::string command;
        input >> command;
        if (command == "liveview") {
            std::string state;
            input >> state;
            set_live_view(state == "on");
        } else if (command == "capture") {
            std::string id;
            input >> id;
            capture(id);
        } else {
            send_log("warning", "unknown command: " + line);
        }
    }

    // ---- live view

    void set_live_view(bool enable) {
        const auto error = SDK::SetDeviceSetting(handle_, SDK::Setting_Key_EnableLiveView, enable ? 1 : 0);
        if (error != SDK::CrError_None) send_log("warning", "switching the live view failed (" + hex(error) + ")");
        live_view_ = enable;
        next_frame_ = Clock::now();
    }

    milliseconds idle_time() const {
        if (!live_view_) return milliseconds(50);
        const auto remaining = std::chrono::duration_cast<milliseconds>(next_frame_ - Clock::now());
        return std::max(milliseconds(1), std::min(remaining, milliseconds(50)));
    }

    void send_frame_if_due() {
        if (!live_view_ || Clock::now() < next_frame_) return;

        if (send_frame()) {
            next_frame_ = std::max(next_frame_ + milliseconds(1000 / options_.fps), Clock::now());
        } else {
            next_frame_ = Clock::now() + milliseconds(10);  // no new frame yet
        }
    }

    bool send_frame() {
        SDK::CrImageInfo info;
        if (SDK::GetLiveViewImageInfo(handle_, &info) != SDK::CrError_None) return false;
        const CrInt32u size = info.GetBufferSize();
        if (size == 0 || size > kMaxFrameBytes) return false;
        if (frame_.size() < size) frame_.resize(size);

        SDK::CrImageDataBlock block;
        block.SetSize(size);
        block.SetData(frame_.data());
        if (SDK::GetLiveViewImage(handle_, &block) != SDK::CrError_None) return false;
        const CrInt32u image_size = block.GetImageSize();
        const CrInt8u* image = block.GetImageData();
        if (image_size == 0 || image_size > size || !image) return false;

        send_message('F', reinterpret_cast<const uint8_t*>(image), image_size);
        return true;
    }

    // ---- photos

    // The live view continues while waiting. Returns false on timeout or if the camera is gone.
    template <typename Condition>
    bool wait_for(Condition condition, milliseconds timeout) {
        const auto deadline = Clock::now() + timeout;
        while (!condition()) {
            if (commands_.quit() || callback_.disconnected || Clock::now() >= deadline) return false;
            send_frame_if_due();
            std::this_thread::sleep_for(milliseconds(5));
        }
        return true;
    }

    bool focus_state(CrInt64u* state) { return get_property(kPropFocusIndication, state); }

    static bool is_focused(CrInt64u state) { return state == kFocusedAfS || state == kFocusedAfC; }

    // Half presses the shutter button. Needed for manual focus also, some cameras ignore the shutter without it.
    void focus() {
        CrInt64u state = 0;
        // The result of the previous run remains visible for a moment and must not be taken for the new one.
        set_property(kPropS1, kS1Unlocked, true);
        wait_for([&] { return !focus_state(&state) || (!is_focused(state) && state != kNotFocusedAfS); }, milliseconds(500));

        if (!set_property(kPropS1, kS1Locked, true)) send_log("warning", "could not half press the shutter button");

        CrInt64u mode = 0;
        if (get_property(kPropFocusMode, &mode) && mode == kFocusModeManual) {
            wait_for([] { return false; }, milliseconds(100));
            return;
        }

        state = 0;
        wait_for([&] { return focus_state(&state) && (is_focused(state) || state == kNotFocusedAfS); }, milliseconds(options_.focus_timeout_ms));
        // A slightly soft photo is better than none, so continue in any case.
        if (!is_focused(state)) send_log("warning", "the camera could not focus, trying to take the photo anyway");
    }

    std::string release_shutter() {
        const auto down = SDK::SendCommand(handle_, SDK::CrCommandId::CrCommandId_Release, SDK::CrCommandParam_Down);
        wait_for([] { return false; }, milliseconds(35));
        // always sent, so the button never remains pressed
        const auto up = SDK::SendCommand(handle_, SDK::CrCommandId::CrCommandId_Release, SDK::CrCommandParam_Up);
        if (down != SDK::CrError_None) return "the camera refused to take a photo (" + hex(down) + ")";
        if (up != SDK::CrError_None) return "the camera refused to release the shutter button (" + hex(up) + ")";
        return {};
    }

    std::string take_photo(std::string* photo) {
        const unsigned exposures_before = callback_.exposures;
        const std::string error = release_shutter();
        if (!error.empty()) return error;

        const auto started = Clock::now();
        std::string other_file;
        bool not_exposed = false;
        const bool received = wait_for(
            [&] {
                std::string path;
                while (callback_.pop_download(&path)) {
                    if (is_jpeg(path)) {
                        *photo = path;
                        return true;
                    }
                    other_file = path;
                }
                const bool exposed = callback_.exposures != exposures_before;
                reports_exposures_ = reports_exposures_ || exposed;
                // Do not wait for the full timeout if this camera is known to report exposures, but did not.
                not_exposed = reports_exposures_ && !exposed && Clock::now() - started > milliseconds(3000);
                return not_exposed;
            },
            milliseconds(options_.capture_timeout_ms));

        if (not_exposed) return "the camera did not take a photo, it probably could not focus";
        if (received) return {};
        if (callback_.disconnected) return "the camera got disconnected";
        if (!other_file.empty()) return "the camera sent " + other_file + " but no JPEG, set its file format to JPEG";
        return "the camera did not send a photo in time";
    }

    void capture(const std::string& id) {
        focus();
        report_unrequested_files();  // a late photo of a previous capture must not be mistaken for the new one

        std::string photo;
        const std::string error = take_photo(&photo);
        set_property(kPropS1, kS1Unlocked, true);

        if (error.empty()) {
            send_event("photo", "\"id\":" + json_string(id) + ",\"path\":" + json_string(photo));
        } else {
            send_event("capture_failed", "\"id\":" + json_string(id) + ",\"message\":" + json_string(error));
        }
    }

    void report_unrequested_files() {
        std::string path;
        while (callback_.pop_download(&path)) send_event("unrequested_file", "\"path\":" + json_string(path));
    }

    const Options& options_;
    Commands& commands_;
    Callback callback_;
    SDK::CrDeviceHandle handle_ = 0;
    std::string model_;
    bool live_view_ = false;
    bool reports_exposures_ = false;
    Clock::time_point next_frame_;
    std::vector<CrInt8u> frame_;
};

// ---- startup ---------------------------------------------------------------------------------------------------

std::vector<std::string> arguments(int argc, char** argv) {
    std::vector<std::string> out;
#if defined(_WIN32)
    // argv is converted to the ANSI code page and would break paths with special characters
    (void)argc;
    (void)argv;
    int count = 0;
    wchar_t** wide = CommandLineToArgvW(GetCommandLineW(), &count);
    for (int i = 1; wide && i < count; i++) out.push_back(narrow(wide[i]));
    LocalFree(wide);
#else
    for (int i = 1; i < argc; i++) out.emplace_back(argv[i]);
#endif
    return out;
}

bool parse(const std::vector<std::string>& args, Options* options) {
    for (size_t i = 0; i < args.size(); i++) {
        if (args[i] == "--save-to-card") {
            options->save_to_card = true;
        } else if (i + 1 < args.size() && args[i] == "--save-dir") {
            options->save_dir = args[++i];
        } else if (i + 1 < args.size() && args[i] == "--capture-timeout-ms") {
            options->capture_timeout_ms = std::atoi(args[++i].c_str());
        } else if (i + 1 < args.size() && args[i] == "--fps") {
            options->fps = std::atoi(args[++i].c_str());
        } else {
            return false;
        }
    }
    return !options->save_dir.empty() && options->capture_timeout_ms > 0 && options->fps > 0 && options->fps <= 1000;
}

int run(const Options& options) {
    Commands commands;
    commands.start();

    if (!SDK::Init()) {
        send_event("fatal", "\"message\":\"the Sony SDK could not be initialized\"");
        return 1;
    }

    int result = 0;
    {
        Camera camera(options, commands);
        const std::string error = camera.connect();
        if (!error.empty()) {
            send_event("fatal", "\"message\":" + json_string(error));
            result = 1;
        } else {
            send_event("connected", "\"model\":" + json_string(camera.model()));
            camera.run();
            if (camera.lost()) {
                send_event("fatal", "\"message\":" + json_string("the camera got disconnected (" + hex(camera.lost_reason()) + ")"));
                result = 1;
            }
            camera.disconnect();
        }
    }
    SDK::Release();
    return result;
}

}  // namespace

int main(int argc, char** argv) {
    Options options;
    if (!parse(arguments(argc, argv), &options)) {
        std::cerr << "This program is started by photobooth-app.\n"
                     "usage: sony_remote_helper --save-dir DIR [--save-to-card] [--capture-timeout-ms MS] [--fps N]\n";
        return 2;
    }
    claim_stdout();
    const int result = run(options);
    std::fflush(nullptr);
    std::_Exit(result);  // the thread reading stdin might still be blocked
}
