/* The Mac's audio devices, through Core Audio's own output unit (AUHAL). */
#include "CStemSplitterZAudio.h"
#include "internal.h"
#include <stdlib.h>
#include <string.h>

#ifdef __APPLE__
#include <AudioToolbox/AudioToolbox.h>
#include <CoreAudio/CoreAudio.h>

enum { MOST = 64 };
typedef struct { AudioDeviceID id; char name[256], uid[256]; int outputs; } found;
static found devices[MOST];
static int device_count;
static AudioDeviceID default_device;
static _Atomic int changes;

struct ssz_device { AudioUnit unit; int outputs; };

static OSStatus device_changed(AudioObjectID object, UInt32 count, const AudioObjectPropertyAddress *what, void *context) {
    (void)object; (void)count; (void)what; (void)context;
    atomic_fetch_add(&changes, 1);
    return noErr;
}

static void text_of(AudioDeviceID id, AudioObjectPropertySelector what, char *into, size_t size) {
    AudioObjectPropertyAddress address = {what, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    CFStringRef text = NULL;
    UInt32 length = sizeof text;
    into[0] = 0;
    if (AudioObjectGetPropertyData(id, &address, 0, NULL, &length, &text) == noErr && text) {
        CFStringGetCString(text, into, (CFIndex)size, kCFStringEncodingUTF8);
        CFRelease(text);
    }
}

static int outputs_of(AudioDeviceID id) {
    AudioObjectPropertyAddress address = {kAudioDevicePropertyStreamConfiguration, kAudioObjectPropertyScopeOutput, kAudioObjectPropertyElementMain};
    UInt32 size = 0;
    if (AudioObjectGetPropertyDataSize(id, &address, 0, NULL, &size) != noErr || size == 0) return 0;
    AudioBufferList *list = malloc(size);
    int total = 0;
    if (AudioObjectGetPropertyData(id, &address, 0, NULL, &size, list) == noErr)
        for (UInt32 i = 0; i < list->mNumberBuffers; i++) total += (int)list->mBuffers[i].mNumberChannels;
    free(list);
    return total;
}

int32_t ssz_devices_refresh(void) {
    static int listening;
    AudioObjectPropertyAddress all = {kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    AudioObjectPropertyAddress chosen = {kAudioHardwarePropertyDefaultOutputDevice, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    if (!listening) {
        listening = 1;
        AudioObjectAddPropertyListener(kAudioObjectSystemObject, &all, device_changed, NULL);
        AudioObjectAddPropertyListener(kAudioObjectSystemObject, &chosen, device_changed, NULL);
    }
    AudioDeviceID ids[256];
    UInt32 size = sizeof ids;
    device_count = 0;
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &all, 0, NULL, &size, ids) != noErr) return 0;
    for (UInt32 i = 0; i < size / sizeof ids[0] && device_count < MOST; i++) {
        int outputs = outputs_of(ids[i]);
        if (outputs < 1) continue;
        found *d = &devices[device_count++];
        d->id = ids[i];
        d->outputs = outputs;
        text_of(ids[i], kAudioObjectPropertyName, d->name, sizeof d->name);
        text_of(ids[i], kAudioDevicePropertyDeviceUID, d->uid, sizeof d->uid);
    }
    size = sizeof default_device;
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &chosen, 0, NULL, &size, &default_device) != noErr)
        default_device = kAudioObjectUnknown;
    return device_count;
}

static int valid(int32_t i) { return i >= 0 && i < device_count; }
const char *ssz_device_name(int32_t i) { return valid(i) ? devices[i].name : ""; }
const char *ssz_device_uid(int32_t i) { return valid(i) ? devices[i].uid : ""; }
int32_t ssz_device_outputs(int32_t i) { return valid(i) ? devices[i].outputs : 0; }
int32_t ssz_device_is_default(int32_t i) { return valid(i) && devices[i].id == default_device; }
int32_t ssz_device_changes(void) { return atomic_load(&changes); }

static OSStatus render(void *context, AudioUnitRenderActionFlags *flags, const AudioTimeStamp *time, UInt32 bus,
                       UInt32 frames, AudioBufferList *list) {
    (void)flags; (void)time; (void)bus;
    float *out[SSZ_MAX_OUTPUTS];
    int channels = (int)list->mNumberBuffers;
    if (channels > SSZ_MAX_OUTPUTS) channels = SSZ_MAX_OUTPUTS;
    for (int c = 0; c < channels; c++) out[c] = list->mBuffers[c].mData;
    ssz_render(context, out, channels, (int32_t)frames);
    return noErr;
}

void ssz_close(ssz_engine *engine) {
    struct ssz_device **slot = ssz_engine_device(engine), *d = *slot;
    if (!d) return;
    *slot = NULL;
    AudioOutputUnitStop(d->unit);
    AudioUnitUninitialize(d->unit);
    AudioComponentInstanceDispose(d->unit);
    free(d);
}

int32_t ssz_open(ssz_engine *engine, const char *uid) {
    ssz_close(engine);
    ssz_devices_refresh();
    int index = -1;
    for (int i = 0; i < device_count; i++)
        if (uid && uid[0] ? !strcmp(devices[i].uid, uid) : devices[i].id == default_device) { index = i; break; }
    if (index < 0) return -1;
    int outputs = devices[index].outputs > SSZ_MAX_OUTPUTS ? SSZ_MAX_OUTPUTS : devices[index].outputs;

    AudioComponentDescription what = {kAudioUnitType_Output, kAudioUnitSubType_HALOutput, kAudioUnitManufacturer_Apple, 0, 0};
    AudioComponent component = AudioComponentFindNext(NULL, &what);
    struct ssz_device *d = calloc(1, sizeof *d);
    d->outputs = outputs;
    OSStatus error = component ? AudioComponentInstanceNew(component, &d->unit) : -1;
    if (error) { free(d); return error; }

    /* Our sound is always 44.1 kHz; the output unit converts to the device's rate. */
    AudioStreamBasicDescription format = {
        .mSampleRate = 44100, .mFormatID = kAudioFormatLinearPCM,
        .mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked | kAudioFormatFlagIsNonInterleaved,
        .mBytesPerPacket = 4, .mFramesPerPacket = 1, .mBytesPerFrame = 4,
        .mChannelsPerFrame = (UInt32)outputs, .mBitsPerChannel = 32};
    AURenderCallbackStruct callback = {render, engine};
    AudioDeviceID id = devices[index].id;
    /* Our output 1 goes to the device's output 1, and so on. */
    SInt32 map[SSZ_MAX_OUTPUTS * 4];
    int real = devices[index].outputs > SSZ_MAX_OUTPUTS * 4 ? SSZ_MAX_OUTPUTS * 4 : devices[index].outputs;
    for (int i = 0; i < real; i++) map[i] = i < outputs ? i : -1;

    error = AudioUnitSetProperty(d->unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0, &id, sizeof id);
    if (!error) error = AudioUnitSetProperty(d->unit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &format, sizeof format);
    if (!error) error = AudioUnitSetProperty(d->unit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &callback, sizeof callback);
    if (!error) error = AudioUnitInitialize(d->unit);
    if (!error) /* the plain order is already the default, so a refusal here is harmless */
        AudioUnitSetProperty(d->unit, kAudioOutputUnitProperty_ChannelMap, kAudioUnitScope_Output, 0, map, (UInt32)(sizeof(SInt32) * (size_t)real));
    if (!error) error = AudioOutputUnitStart(d->unit);
    if (error) {
        AudioUnitUninitialize(d->unit);
        AudioComponentInstanceDispose(d->unit);
        free(d);
        return error;
    }
    *ssz_engine_device(engine) = d;
    return 0;
}

int32_t ssz_open_outputs(ssz_engine *engine) {
    struct ssz_device *d = *ssz_engine_device(engine);
    return d ? d->outputs : 0;
}

#elif !defined(_WIN32) /* on Linux the engine is only rendered by tests; Windows: device_windows.c */
int32_t ssz_devices_refresh(void) { return 0; }
const char *ssz_device_name(int32_t i) { (void)i; return ""; }
const char *ssz_device_uid(int32_t i) { (void)i; return ""; }
int32_t ssz_device_outputs(int32_t i) { (void)i; return 0; }
int32_t ssz_device_is_default(int32_t i) { (void)i; return 0; }
int32_t ssz_device_changes(void) { return 0; }
int32_t ssz_open(ssz_engine *e, const char *uid) { (void)e; (void)uid; return -1; }
void ssz_close(ssz_engine *e) { (void)e; }
int32_t ssz_open_outputs(ssz_engine *e) { (void)e; return 0; }
#endif
