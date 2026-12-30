/* Windows' audio devices, through WASAPI in shared mode: Windows converts our 44.1 kHz to the device's rate, as
   Core Audio's output unit does on macOS (device.c). Plain C calls into COM; link with ole32 and avrt. */
#ifdef _WIN32
#define COBJMACROS
#include "CStemSplitterZAudio.h"
#include "internal.h"
#include <objbase.h>
#include <mmreg.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <avrt.h>
#include <stdlib.h>
#include <string.h>

/* Defined here rather than taken from uuid.lib, so the engine needs nothing more to link. */
static const GUID MM_DEVICE_ENUMERATOR = {0xbcde0395, 0xe52f, 0x467c, {0x8e, 0x3d, 0xc4, 0x57, 0x92, 0x91, 0x69, 0x2e}};
static const GUID I_MM_DEVICE_ENUMERATOR = {0xa95664d2, 0x9614, 0x4f35, {0xa7, 0x46, 0xde, 0x8d, 0xb6, 0x36, 0x17, 0xe6}};
static const GUID I_AUDIO_CLIENT = {0x1cb9ad4c, 0xdbfa, 0x4c32, {0xb1, 0x78, 0xc2, 0xf5, 0x68, 0xa7, 0x03, 0xb2}};
static const GUID I_AUDIO_RENDER_CLIENT = {0xf294acfc, 0x3146, 0x4483, {0xa7, 0xbf, 0xad, 0xdc, 0xa7, 0xc2, 0x60, 0xe2}};
static const GUID I_MM_NOTIFICATION_CLIENT = {0x7991eec9, 0x7e89, 0x4d85, {0x83, 0x90, 0x6c, 0x70, 0x3c, 0xec, 0x60, 0xc0}};
static const GUID I_UNKNOWN = {0x00000000, 0x0000, 0x0000, {0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46}};
static const GUID FLOAT_SAMPLES = {0x00000003, 0x0000, 0x0010, {0x80, 0x00, 0x00, 0xaa, 0x00, 0x38, 0x9b, 0x71}};
static const PROPERTYKEY FRIENDLY_NAME = {{0xa45c254e, 0xdf1c, 0x4efd, {0x80, 0x20, 0x67, 0xd1, 0x46, 0xa8, 0x50, 0xe0}}, 14};

enum { MOST = 64 };
typedef struct { char name[256], uid[512]; int outputs, is_default; } found;
static found devices[MOST];
static int device_count;
static _Atomic int changes;

struct ssz_device {
    ssz_engine *engine;
    IAudioClient *client;
    IAudioRenderClient *render;
    HANDLE wake, thread;
    _Atomic int quit;
    int channels, outputs; /* the device's, and how many of them we fill */
    UINT32 frames;
    float *planes;
};

/* ---- devices coming and going, and the default changing: counted, as on macOS ---- */

static HRESULT STDMETHODCALLTYPE note_query(IMMNotificationClient *self, REFIID iid, void **out) {
    if (IsEqualIID(iid, &I_UNKNOWN) || IsEqualIID(iid, &I_MM_NOTIFICATION_CLIENT)) { *out = self; return S_OK; }
    *out = NULL;
    return E_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE note_count(IMMNotificationClient *self) { (void)self; return 1; } /* never freed */
static HRESULT STDMETHODCALLTYPE note_state(IMMNotificationClient *self, LPCWSTR id, DWORD state) {
    (void)self; (void)id; (void)state;
    atomic_fetch_add(&changes, 1);
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE note_device(IMMNotificationClient *self, LPCWSTR id) {
    (void)self; (void)id;
    atomic_fetch_add(&changes, 1);
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE note_default(IMMNotificationClient *self, EDataFlow flow, ERole role, LPCWSTR id) {
    (void)self; (void)id;
    if (flow == eRender && role == eConsole) atomic_fetch_add(&changes, 1);
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE note_property(IMMNotificationClient *self, LPCWSTR id, const PROPERTYKEY key) {
    (void)self; (void)id; (void)key; /* volume and the like: nothing that changes a device list */
    return S_OK;
}
static IMMNotificationClientVtbl note_calls = {
    .QueryInterface = note_query, .AddRef = note_count, .Release = note_count,
    .OnDeviceStateChanged = note_state, .OnDeviceAdded = note_device, .OnDeviceRemoved = note_device,
    .OnDefaultDeviceChanged = note_default, .OnPropertyValueChanged = note_property};
static IMMNotificationClient note = {&note_calls};

static IMMDeviceEnumerator *enumerator(void) {
    static IMMDeviceEnumerator *e;
    if (!e) {
        CoInitializeEx(NULL, COINIT_MULTITHREADED); /* already initialised another way is fine too */
        if (FAILED(CoCreateInstance(&MM_DEVICE_ENUMERATOR, NULL, CLSCTX_ALL, &I_MM_DEVICE_ENUMERATOR, (void **)&e)))
            e = NULL;
        else
            IMMDeviceEnumerator_RegisterEndpointNotificationCallback(e, &note);
    }
    return e;
}

static void utf8(const WCHAR *text, char *into, int size) {
    into[0] = 0;
    if (text && !WideCharToMultiByte(CP_UTF8, 0, text, -1, into, size, NULL, NULL)) into[0] = 0;
}

static int channels_of(IMMDevice *device) {
    IAudioClient *client = NULL;
    WAVEFORMATEX *mix = NULL;
    int channels = 0;
    if (SUCCEEDED(IMMDevice_Activate(device, &I_AUDIO_CLIENT, CLSCTX_ALL, NULL, (void **)&client))) {
        if (SUCCEEDED(IAudioClient_GetMixFormat(client, &mix)) && mix) channels = mix->nChannels;
        CoTaskMemFree(mix);
        IAudioClient_Release(client);
    }
    return channels;
}

int32_t ssz_devices_refresh(void) {
    IMMDeviceEnumerator *e = enumerator();
    device_count = 0;
    if (!e) return 0;
    char chosen[512] = "";
    IMMDevice *device = NULL;
    LPWSTR id = NULL;
    if (SUCCEEDED(IMMDeviceEnumerator_GetDefaultAudioEndpoint(e, eRender, eConsole, &device))) {
        if (SUCCEEDED(IMMDevice_GetId(device, &id))) { utf8(id, chosen, sizeof chosen); CoTaskMemFree(id); }
        IMMDevice_Release(device);
    }
    IMMDeviceCollection *all = NULL;
    if (FAILED(IMMDeviceEnumerator_EnumAudioEndpoints(e, eRender, DEVICE_STATE_ACTIVE, &all))) return 0;
    UINT count = 0;
    IMMDeviceCollection_GetCount(all, &count);
    for (UINT i = 0; i < count && device_count < MOST; i++) {
        if (FAILED(IMMDeviceCollection_Item(all, i, &device))) continue;
        found *d = &devices[device_count];
        d->uid[0] = d->name[0] = 0;
        if (SUCCEEDED(IMMDevice_GetId(device, &id))) { utf8(id, d->uid, sizeof d->uid); CoTaskMemFree(id); }
        IPropertyStore *store = NULL;
        if (SUCCEEDED(IMMDevice_OpenPropertyStore(device, STGM_READ, &store))) {
            PROPVARIANT value;
            PropVariantInit(&value);
            if (SUCCEEDED(IPropertyStore_GetValue(store, &FRIENDLY_NAME, &value)) && value.vt == VT_LPWSTR)
                utf8(value.pwszVal, d->name, sizeof d->name);
            PropVariantClear(&value);
            IPropertyStore_Release(store);
        }
        d->outputs = channels_of(device);
        d->is_default = chosen[0] && !strcmp(d->uid, chosen);
        IMMDevice_Release(device);
        if (d->outputs > 0 && d->uid[0]) device_count++;
    }
    IMMDeviceCollection_Release(all);
    return device_count;
}

static int valid(int32_t i) { return i >= 0 && i < device_count; }
const char *ssz_device_name(int32_t i) { return valid(i) ? devices[i].name : ""; }
const char *ssz_device_uid(int32_t i) { return valid(i) ? devices[i].uid : ""; }
int32_t ssz_device_outputs(int32_t i) { return valid(i) ? devices[i].outputs : 0; }
int32_t ssz_device_is_default(int32_t i) { return valid(i) && devices[i].is_default; }
int32_t ssz_device_changes(void) { return atomic_load(&changes); }

/* ---- playing: a thread of its own, woken by Windows whenever the device wants more ---- */

static DWORD WINAPI pump(void *context) {
    struct ssz_device *d = context;
    CoInitializeEx(NULL, COINIT_MULTITHREADED);
    DWORD task = 0;
    HANDLE priority = AvSetMmThreadCharacteristicsW(L"Pro Audio", &task);
    float *out[SSZ_MAX_OUTPUTS];
    for (int c = 0; c < d->outputs; c++) out[c] = d->planes + (size_t)c * d->frames;
    while (!atomic_load(&d->quit)) {
        if (WaitForSingleObject(d->wake, 200) != WAIT_OBJECT_0) continue;
        UINT32 waiting = 0;
        BYTE *buffer = NULL;
        if (FAILED(IAudioClient_GetCurrentPadding(d->client, &waiting))) break; /* the device has gone */
        UINT32 n = d->frames - waiting;
        if (!n) continue;
        if (FAILED(IAudioRenderClient_GetBuffer(d->render, n, &buffer))) break;
        ssz_render(d->engine, out, d->outputs, (int32_t)n);
        float *f = (float *)buffer; /* interleaved: our output 1 is the device's output 1, and so on */
        for (UINT32 i = 0; i < n; i++)
            for (int c = 0; c < d->channels; c++) f[i * (UINT32)d->channels + (UINT32)c] = c < d->outputs ? out[c][i] : 0;
        IAudioRenderClient_ReleaseBuffer(d->render, n, 0);
    }
    if (priority) AvRevertMmThreadCharacteristics(priority);
    CoUninitialize();
    return 0;
}

static void release(struct ssz_device *d) {
    if (d->render) IAudioRenderClient_Release(d->render);
    if (d->client) IAudioClient_Release(d->client);
    if (d->wake) CloseHandle(d->wake);
    free(d->planes);
    free(d);
}

void ssz_close(ssz_engine *engine) {
    struct ssz_device **slot = ssz_engine_device(engine), *d = *slot;
    if (!d) return;
    *slot = NULL;
    atomic_store(&d->quit, 1);
    SetEvent(d->wake);
    WaitForSingleObject(d->thread, INFINITE);
    CloseHandle(d->thread);
    IAudioClient_Stop(d->client);
    release(d);
}

int32_t ssz_open(ssz_engine *engine, const char *uid) {
    ssz_close(engine);
    IMMDeviceEnumerator *e = enumerator();
    if (!e) return -1;
    IMMDevice *device = NULL;
    HRESULT error;
    if (uid && uid[0]) {
        WCHAR wide[512];
        if (!MultiByteToWideChar(CP_UTF8, 0, uid, -1, wide, 512)) return -1;
        error = IMMDeviceEnumerator_GetDevice(e, wide, &device);
    } else {
        error = IMMDeviceEnumerator_GetDefaultAudioEndpoint(e, eRender, eConsole, &device);
    }
    if (FAILED(error)) return -1;
    struct ssz_device *d = calloc(1, sizeof *d);
    d->engine = engine;
    error = IMMDevice_Activate(device, &I_AUDIO_CLIENT, CLSCTX_ALL, NULL, (void **)&d->client);
    IMMDevice_Release(device);
    if (FAILED(error)) { release(d); return (int32_t)error; }

    /* Our sound is always 44.1 kHz float, in the device's own channels and speaker layout; Windows converts. */
    WAVEFORMATEX *mix = NULL;
    if (FAILED(IAudioClient_GetMixFormat(d->client, &mix)) || !mix) { release(d); return -1; }
    d->channels = mix->nChannels;
    DWORD speakers = mix->wFormatTag == WAVE_FORMAT_EXTENSIBLE ? ((WAVEFORMATEXTENSIBLE *)mix)->dwChannelMask : 0;
    CoTaskMemFree(mix);
    d->outputs = d->channels > SSZ_MAX_OUTPUTS ? SSZ_MAX_OUTPUTS : d->channels;
    WAVEFORMATEXTENSIBLE format = {0};
    format.Format.wFormatTag = WAVE_FORMAT_EXTENSIBLE;
    format.Format.nChannels = (WORD)d->channels;
    format.Format.nSamplesPerSec = 44100;
    format.Format.wBitsPerSample = 32;
    format.Format.nBlockAlign = (WORD)(4 * d->channels);
    format.Format.nAvgBytesPerSec = 44100 * format.Format.nBlockAlign;
    format.Format.cbSize = sizeof format - sizeof format.Format;
    format.Samples.wValidBitsPerSample = 32;
    format.dwChannelMask = speakers;
    format.SubFormat = FLOAT_SAMPLES;
    error = IAudioClient_Initialize(d->client, AUDCLNT_SHAREMODE_SHARED,
                                    AUDCLNT_STREAMFLAGS_EVENTCALLBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM |
                                    AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,
                                    200000 /* 20 ms, in 100 ns */, 0, (WAVEFORMATEX *)&format, NULL);
    d->wake = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (SUCCEEDED(error)) error = d->wake ? IAudioClient_SetEventHandle(d->client, d->wake) : E_FAIL;
    if (SUCCEEDED(error)) error = IAudioClient_GetBufferSize(d->client, &d->frames);
    if (SUCCEEDED(error)) error = IAudioClient_GetService(d->client, &I_AUDIO_RENDER_CLIENT, (void **)&d->render);
    if (SUCCEEDED(error)) {
        d->planes = calloc((size_t)d->outputs * d->frames, sizeof(float));
        d->thread = d->planes ? CreateThread(NULL, 0, pump, d, 0, NULL) : NULL;
        if (!d->thread) error = E_OUTOFMEMORY;
    }
    if (SUCCEEDED(error)) error = IAudioClient_Start(d->client);
    if (FAILED(error)) {
        if (d->thread) {
            atomic_store(&d->quit, 1);
            SetEvent(d->wake);
            WaitForSingleObject(d->thread, INFINITE);
            CloseHandle(d->thread);
        }
        release(d);
        return (int32_t)error;
    }
    *ssz_engine_device(engine) = d;
    return 0;
}

int32_t ssz_open_outputs(ssz_engine *engine) {
    struct ssz_device *d = *ssz_engine_device(engine);
    return d ? d->outputs : 0;
}
#endif
