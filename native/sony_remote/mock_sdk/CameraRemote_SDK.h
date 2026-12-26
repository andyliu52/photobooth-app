// Simulated camera to build and test the helper without Sony's SDK and without a camera.
//
// This is NOT Sony's SDK. It declares only what main.cpp uses, as far as known from public projects using the SDK. It
// proves that the helper works as intended, but not that a real camera behaves the same.
#pragma once

#include <cstdint>

#if defined(_WIN32)
typedef wchar_t CrChar;
#else
typedef char CrChar;
#endif
typedef uint8_t CrInt8u;
typedef int32_t CrInt32;
typedef uint32_t CrInt32u;
typedef int64_t CrInt64;
typedef uint64_t CrInt64u;

namespace SCRSDK {

typedef CrInt32u CrError;
typedef CrInt64 CrDeviceHandle;
enum : CrInt32u { CrError_None = 0, CrError_Generic = 0x8000, CrWarning_Frame_NotUpdated = 0x20004, CrNotify_Captured_Event = 0x20010 };
enum DeviceConnectionVersioin { CrDeviceConnectionVersion_Mock = 300 };
enum CrSdkControlMode { CrSdkControlMode_Remote = 0 };
enum CrReconnectingSet { CrReconnecting_OFF = 0, CrReconnecting_ON = 1 };
enum CrCommandId : CrInt32u { CrCommandId_Release = 0 };
enum CrCommandParam { CrCommandParam_Up = 0, CrCommandParam_Down = 1 };
enum : CrInt32u { Setting_Key_EnableLiveView = 0 };

class ICrCameraObjectInfo {
   public:
    virtual CrChar* GetModel() const = 0;
};

class ICrEnumCameraObjectInfo {
   public:
    virtual CrInt32u GetCount() const = 0;
    virtual const ICrCameraObjectInfo* GetCameraObjectInfo(CrInt32u index) const = 0;
    virtual void Release() = 0;
};

class IDeviceCallback {
   public:
    virtual void OnConnected(DeviceConnectionVersioin) {}
    virtual void OnDisconnected(CrInt32u) {}
    virtual void OnCompleteDownload(CrChar*, CrInt32u) {}
    virtual void OnWarning(CrInt32u) {}
    virtual void OnError(CrInt32u) {}
};

class CrDeviceProperty {
   public:
    CrInt64u GetCurrentValue() { return value; }
    void SetCurrentValue(CrInt64u new_value) { value = new_value; }
    bool IsSetEnableCurrentValue() { return settable; }

    CrInt32u code = 0;
    CrInt64u value = 0;
    bool settable = false;
};

class CrImageInfo {
   public:
    CrInt32u GetBufferSize() const { return size; }
    CrInt32u size = 0;
};

class CrImageDataBlock {
   public:
    void SetSize(CrInt32u size) { capacity = size; }
    void SetData(CrInt8u* buffer) { data = buffer; }
    CrInt32u GetImageSize() const { return image_size; }
    CrInt8u* GetImageData() const { return data; }

    CrInt32u capacity = 0;
    CrInt32u image_size = 0;
    CrInt8u* data = nullptr;
};

bool Init(CrInt32u log_type = 0);
bool Release();
CrError EnumCameraObjects(ICrEnumCameraObjectInfo** cameras, CrInt8u timeout = 3);
CrError Connect(ICrCameraObjectInfo* info, IDeviceCallback* callback, CrDeviceHandle* handle, CrSdkControlMode mode = CrSdkControlMode_Remote,
                CrReconnectingSet reconnect = CrReconnecting_ON);
CrError Disconnect(CrDeviceHandle handle);
CrError ReleaseDevice(CrDeviceHandle handle);
CrError GetSelectDeviceProperties(CrDeviceHandle handle, CrInt32u count, CrInt32u* codes, CrDeviceProperty** properties, CrInt32* found);
CrError ReleaseDeviceProperties(CrDeviceHandle handle, CrDeviceProperty* properties);
CrError SetDeviceProperty(CrDeviceHandle handle, CrDeviceProperty* property);
CrError SendCommand(CrDeviceHandle handle, CrInt32u command, CrCommandParam param);
CrError SetSaveInfo(CrDeviceHandle handle, CrChar* path, CrChar* prefix, CrInt32 number);
CrError SetDeviceSetting(CrDeviceHandle handle, CrInt32u key, CrInt32u value);
CrError GetLiveViewImageInfo(CrDeviceHandle handle, CrImageInfo* info);
CrError GetLiveViewImage(CrDeviceHandle handle, CrImageDataBlock* image);

}  // namespace SCRSDK
