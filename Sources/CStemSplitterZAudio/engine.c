#define _USE_MATH_DEFINES /* M_PI on Windows */
#include "CStemSplitterZAudio.h"
#include "internal.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define strdup _strdup
#else
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#endif

enum { RATE = 44100, FADE = 256, VOICES = 48, CLICK_LENGTH = 1764, CELLS = 1024 };
#define EDGE 0.01 /* sections begin this long before their first hit */

/* ---- WAV files, read straight from disk through the system's file cache.
   Shared mappings, so a file still being written shows its new sound. ---- */

typedef struct {
    void *map;
    size_t size;
    const uint8_t *data;
    int64_t frames;
    int channels, bytes, rate;
} wav;

static uint32_t u32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint16_t u16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }

static void wav_close(wav *w) {
#ifdef _WIN32
    if (w->map) UnmapViewOfFile(w->map);
#else
    if (w->map) munmap(w->map, w->size);
#endif
    memset(w, 0, sizeof *w);
}

static int wav_open(wav *w, const char *path) {
    memset(w, 0, sizeof *w);
#ifdef _WIN32
    /* Paths come in UTF-8. Others may go on writing, renaming and replacing the file, as they can on macOS. */
    WCHAR wide[4096];
    if (!MultiByteToWideChar(CP_UTF8, 0, path, -1, wide, 4096)) return -1;
    HANDLE file = CreateFileW(wide, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return -1;
    LARGE_INTEGER length;
    if (!GetFileSizeEx(file, &length) || length.QuadPart < 44) { CloseHandle(file); return -1; }
    w->size = (size_t)length.QuadPart;
    HANDLE mapping = CreateFileMappingW(file, NULL, PAGE_READONLY, 0, 0, NULL);
    CloseHandle(file);
    w->map = mapping ? MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, 0) : NULL;
    if (mapping) CloseHandle(mapping); /* the view keeps it */
    if (!w->map) return -1;
#else
    int file = open(path, O_RDONLY);
    if (file < 0) return -1;
    struct stat info;
    if (fstat(file, &info) || info.st_size < 44) { close(file); return -1; }
    w->size = (size_t)info.st_size;
    w->map = mmap(NULL, w->size, PROT_READ, MAP_SHARED, file, 0);
    close(file);
    if (w->map == MAP_FAILED) { w->map = NULL; return -1; }
#endif
    const uint8_t *p = w->map;
    if (memcmp(p, "RIFF", 4) || memcmp(p + 8, "WAVE", 4)) { wav_close(w); return -2; }
    size_t at = 12;
    int format = 0;
    while (at + 8 <= w->size) {
        size_t length = u32(p + at + 4), left = w->size - at - 8;
        if (!memcmp(p + at, "fmt ", 4) && length >= 16 && left >= 16) {
            format = u16(p + at + 8);
            w->channels = u16(p + at + 10);
            w->rate = (int)u32(p + at + 12);
            w->bytes = u16(p + at + 22) / 8;
        } else if (!memcmp(p + at, "data", 4)) {
            if (length > left) length = left;
            int pcm = (format == 1 || format == 0xFFFE) && (w->bytes == 2 || w->bytes == 3);
            int real = format == 3 && w->bytes == 4;
            if ((!pcm && !real) ||
                w->channels < 1 || w->channels > 2 || w->rate != RATE) break;
            w->data = p + at + 8;
            w->frames = (int64_t)(length / (size_t)(w->bytes * w->channels));
            return 0;
        }
        at += 8 + length + (length & 1);
    }
    wav_close(w);
    return -2;
}

static inline float sample(const uint8_t *p, int bytes) {
    if (bytes == 4) { float x; memcpy(&x, p, 4); return x; }
    if (bytes == 2) return (float)(int16_t)u16(p) / 32768.0f;
    return (float)((int32_t)((uint32_t)p[0] << 8 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 24) >> 8) / 8388608.0f;
}

/* Bring a stretch of the file into memory before the audio thread needs it. */
static void wav_touch(const wav *w, int64_t from, int64_t count) {
    if (!w->data) return;
    if (from < 0) from = 0;
    int64_t to = from + count > w->frames ? w->frames : from + count;
    int64_t step = w->bytes * w->channels;
    volatile uint8_t sink = 0;
    for (int64_t at = from * step; at < to * step; at += 4096) sink ^= w->data[at];
    if (to > from) sink ^= w->data[to * step - 1];
    (void)sink;
}

/* ---- songs ---- */

typedef struct word { struct word *next; char *path; float *data; int length; } word;
typedef struct { double time; const word *spoken; } cue;

struct ssz_song {
    double stretch; /* frames in our files per second of the original song */
    wav stems[SSZ_STEMS];
    char *paths[SSZ_STEMS];
    int64_t length;
    double *beats;
    int beat_count, downbeat, per_bar;
    cue cues[200];
    int cue_count;
    double loop_start, loop_end;
    int family;
    ssz_song *next;
};

static word *words; /* spoken cues stay loaded; they are short */

static const word *word_load(const char *path) {
    for (word *w = words; w; w = w->next) if (!strcmp(w->path, path)) return w;
    wav file;
    if (wav_open(&file, path)) return NULL;
    word *w = calloc(1, sizeof *w);
    int64_t frames = file.frames > 10 * RATE ? 10 * RATE : file.frames;
    w->data = malloc(sizeof(float) * (size_t)(frames + 1));
    for (int64_t i = 0; i < frames; i++)
        w->data[i] = sample(file.data + i * file.bytes * file.channels, file.bytes);
    w->length = (int)frames;
    w->path = strdup(path);
    w->next = words;
    words = w;
    wav_close(&file);
    return w;
}

ssz_song *ssz_song_new(int32_t speed_percent) {
    ssz_song *s = calloc(1, sizeof *s);
    s->stretch = RATE * 100.0 / (speed_percent < 10 ? 10 : speed_percent);
    s->per_bar = 4;
    s->loop_end = -1;
    s->length = INT64_MAX;
    return s;
}

void ssz_song_free(ssz_song *s) {
    if (!s) return;
    for (int i = 0; i < SSZ_STEMS; i++) { wav_close(&s->stems[i]); free(s->paths[i]); }
    free(s->beats);
    free(s);
}

int32_t ssz_song_stem(ssz_song *s, int32_t i, const char *path) {
    if (i < 0 || i >= SSZ_STEMS) return -1;
    int error = wav_open(&s->stems[i], path);
    if (error) return error;
    s->paths[i] = strdup(path);
    if (s->stems[i].frames < s->length) s->length = s->stems[i].frames;
    return 0;
}

void ssz_song_beats(ssz_song *s, const double *beats, int32_t count, int32_t downbeat, int32_t per_bar) {
    free(s->beats);
    s->beats = malloc(sizeof(double) * (size_t)(count + 1));
    for (int i = 0; i < count; i++) s->beats[i] = beats[i];
    s->beat_count = count;
    s->downbeat = downbeat;
    s->per_bar = per_bar < 1 ? 1 : per_bar;
}

int32_t ssz_song_cue(ssz_song *s, double time, const char *path) {
    const word *w = word_load(path);
    if (!w || s->cue_count >= 200) return -1;
    s->cues[s->cue_count++] = (cue){time, w};
    return 0;
}

void ssz_song_family(ssz_song *s, int32_t family) { s->family = family; }

void ssz_song_loop(ssz_song *s, double start, double end) {
    int fits = start >= 0 && end - start > 0.2 && start * s->stretch < (double)s->length;
    s->loop_start = fits ? start : 0;
    s->loop_end = fits ? end : -1;
}

static int lower_bound(const double *list, int count, double x) {
    int a = 0, b = count;
    while (a < b) { int m = (a + b) / 2; if (list[m] < x) a = m + 1; else b = m; }
    return a;
}

static int is_one(const ssz_song *s, int beat) {
    int k = (beat - s->downbeat) % s->per_bar;
    return (k < 0 ? k + s->per_bar : k) == 0;
}

/* When to start a cue's name: a bar ahead, or sooner if it is long.
   beats.py has the same rule for saved mixes. */
static double announce_at(const ssz_song *s, double time, const word *w) {
    double pace = RATE / s->stretch, bar = 2 * pace;
    if (s->beat_count > s->per_bar) {
        int i = lower_bound(s->beats, s->beat_count, time);
        if (i > 0 && (i == s->beat_count || time - s->beats[i - 1] <= s->beats[i] - time)) i--;
        if (i < s->per_bar) i = s->per_bar;
        bar = s->beats[i] - s->beats[i - s->per_bar];
    }
    double need = ((double)w->length / RATE + 0.1) * pace;
    double at = time - (bar > need ? bar : need);
    return at < 0 ? 0 : at;
}

/* ---- engine ---- */

typedef struct { const float *data; int length, at, delay, source, always, output; } voice;

struct ssz_engine {
    /* written by the main thread, read by the audio thread */
    _Atomic(ssz_song *) pending;
    _Atomic int want_play, want_count, seek_number, test_output;
    _Atomic double seek_time;
    _Atomic float level[SSZ_SOURCES];
    _Atomic int on[SSZ_SOURCES], route[SSZ_SOURCES];
    _Atomic unsigned char ready[CELLS];
    _Atomic int ready_count;
    _Atomic double cell_seconds;
    /* written by the audio thread */
    _Atomic(ssz_song *) current;
    _Atomic double position;
    _Atomic int count, waiting;
    /* audio thread only */
    ssz_song *song, *next;
    int64_t at;
    int running, counting, seek_done;
    double fade;
    int64_t count_at, count_music;
    double count_beat, count_first;
    float gain[SSZ_SOURCES], open[SSZ_SOURCES];
    int routed[SSZ_SOURCES];
    voice voices[VOICES];
    float click[2][CLICK_LENGTH];
    /* main thread only */
    ssz_song *songs;
    ssz_lock songs_lock; /* main and prefetch threads; never the audio thread */
    ssz_thread prefetch;
    _Atomic int quit;
    struct ssz_device *device;
};

struct ssz_device **ssz_engine_device(ssz_engine *e) { return &e->device; }

static void touch_song(ssz_song *s, double time, double seconds) {
    if (time < 0) time = 0;
    for (int i = 0; i < SSZ_STEMS; i++)
        wav_touch(&s->stems[i], (int64_t)(time * s->stretch), (int64_t)(seconds * s->stretch));
}

static void prefetch_loop(ssz_engine *e) {
    while (!atomic_load(&e->quit)) {
        ssz_lock_take(&e->songs_lock);
        ssz_song *s = e->songs; /* the newest */
        if (s) {
            touch_song(s, atomic_load(&e->position), 6);
            if (s->loop_end > 0) touch_song(s, s->loop_start, 3);
        }
        ssz_lock_give(&e->songs_lock);
        ssz_nap_ms(200);
    }
}

#ifdef _WIN32
static DWORD WINAPI prefetch(void *context) { prefetch_loop(context); return 0; }
#else
static void *prefetch(void *context) { prefetch_loop(context); return NULL; }
#endif

ssz_engine *ssz_create(void) {
    ssz_engine *e = calloc(1, sizeof *e);
    for (int i = 0; i < SSZ_SOURCES; i++) {
        atomic_store(&e->level[i], 1.0f);
        atomic_store(&e->on[i], i < SSZ_STEMS);
        atomic_store(&e->route[i], 1 | 2 << 8);
        e->routed[i] = 1 | 2 << 8;
    }
    for (int i = 0; i < CLICK_LENGTH; i++) {
        double t = (double)i / RATE, shape = exp(-t * 110);
        e->click[0][i] = (float)(sin(2 * M_PI * 1000 * t) * shape * 0.6);
        e->click[1][i] = (float)(sin(2 * M_PI * 1600 * t) * shape * 0.9);
    }
    ssz_lock_init(&e->songs_lock);
#ifdef _WIN32
    e->prefetch = CreateThread(NULL, 0, prefetch, e, 0, NULL);
#else
    pthread_create(&e->prefetch, NULL, prefetch, e);
#endif
    return e;
}

void ssz_destroy(ssz_engine *e) {
    if (!e) return;
    ssz_close(e);
    atomic_store(&e->quit, 1);
#ifdef _WIN32
    WaitForSingleObject(e->prefetch, INFINITE);
    CloseHandle(e->prefetch);
#else
    pthread_join(e->prefetch, NULL);
#endif
    while (e->songs) { ssz_song *s = e->songs; e->songs = s->next; ssz_song_free(s); }
    ssz_lock_end(&e->songs_lock);
    free(e);
}

void ssz_use_song(ssz_engine *e, ssz_song *s) {
    if (!s || s->length == INT64_MAX) { ssz_song_free(s); return; }
    touch_song(s, atomic_load(&e->position), 1);
    ssz_lock_take(&e->songs_lock);
    s->next = e->songs;
    e->songs = s;
    atomic_store(&e->pending, s);
    /* Free songs the audio thread has moved past. The one it uses is kept,
       and so are the newest few, one of which may be mid-handover. */
    ssz_song *used = atomic_load(&e->current);
    ssz_song **link = &s->next;
    for (int age = 0; *link; age++) {
        ssz_song *old = *link;
        if (old != used && age >= 4) { *link = old->next; ssz_song_free(old); }
        else link = &old->next;
    }
    ssz_lock_give(&e->songs_lock);
}

void ssz_play(ssz_engine *e, int32_t count_in) {
    atomic_store(&e->want_count, count_in);
    atomic_store(&e->want_play, 1);
}
void ssz_pause(ssz_engine *e) { atomic_store(&e->want_play, 0); }
int32_t ssz_is_playing(ssz_engine *e) { return atomic_load(&e->want_play); }
double ssz_position(ssz_engine *e) { return atomic_load(&e->position); }
int32_t ssz_count(ssz_engine *e) { return atomic_load(&e->count); }
int32_t ssz_is_waiting(ssz_engine *e) { return atomic_load(&e->waiting); }

void ssz_set_ready(ssz_engine *e, const uint8_t *cells, int32_t count, double cell_seconds) {
    if (count < 0 || count > CELLS || cell_seconds <= 0) count = 0;
    /* Cells first, then the count: the audio thread reads them the other way round. */
    for (int i = 0; i < count; i++) atomic_store(&e->ready[i], cells[i] ? 1 : 0);
    atomic_store(&e->cell_seconds, cell_seconds > 0 ? cell_seconds : 1);
    atomic_store(&e->ready_count, count);
}

void ssz_seek(ssz_engine *e, double time) {
    ssz_lock_take(&e->songs_lock);
    if (e->songs) touch_song(e->songs, time, 1);
    ssz_lock_give(&e->songs_lock);
    atomic_store(&e->seek_time, time < 0 ? 0 : time);
    atomic_store(&e->position, time < 0 ? 0 : time); /* shown at once, even with no device */
    atomic_fetch_add(&e->seek_number, 1);
}

void ssz_set_level(ssz_engine *e, int32_t s, float v) { if (s >= 0 && s < SSZ_SOURCES) atomic_store(&e->level[s], v); }
void ssz_set_on(ssz_engine *e, int32_t s, int32_t v) { if (s >= 0 && s < SSZ_SOURCES) atomic_store(&e->on[s], v); }
void ssz_set_route(ssz_engine *e, int32_t s, int32_t left, int32_t right) {
    if (s >= 0 && s < SSZ_SOURCES && left >= 1 && left <= SSZ_MAX_OUTPUTS && right >= 0 && right <= SSZ_MAX_OUTPUTS)
        atomic_store(&e->route[s], left | right << 8);
}
void ssz_test_output(ssz_engine *e, int32_t output) { atomic_store(&e->test_output, output); }

/* ---- audio thread ---- */

static void add_voice(ssz_engine *e, voice v) {
    for (int i = 0; i < VOICES; i++) if (!e->voices[i].data) { e->voices[i] = v; return; }
}

static int route_now(ssz_engine *e, int source, int channels) {
    int wanted = atomic_load(&e->route[source]), left = wanted & 255, right = wanted >> 8;
    if (left <= channels && right <= channels) return wanted;
    if (source >= SSZ_STEMS) return 0;
    return channels >= 2 ? 1 | 2 << 8 : 1;
}

static int same_sound(const ssz_song *a, const ssz_song *b) {
    if (!a || a->stretch != b->stretch) return 0;
    if (a->family && a->family == b->family && a->length == b->length) return 1;
    for (int i = 0; i < SSZ_STEMS; i++) {
        if (!a->paths[i] || !b->paths[i]) { if (a->paths[i] != b->paths[i]) return 0; }
        else if (strcmp(a->paths[i], b->paths[i])) return 0;
    }
    return 1;
}

static void take_song(ssz_engine *e, ssz_song *s) {
    if (e->song) e->at = (int64_t)llround((double)e->at / e->song->stretch * s->stretch);
    if (e->at > s->length) e->at = s->length;
    e->song = s;
    atomic_store(&e->current, s);
}

static void click(ssz_engine *e, const ssz_song *s, int beat, int64_t delay, int always) {
    add_voice(e, (voice){e->click[is_one(s, beat)], CLICK_LENGTH, 0, delay < 0 ? 0 : (int)delay, SSZ_CLICK, always, 0});
}

static void begin(ssz_engine *e) {
    ssz_song *s = e->song;
    if (e->at >= s->length - (int64_t)(0.05 * s->stretch)) e->at = 0;
    e->running = 1;
    e->counting = 0;
    double from = (double)e->at / s->stretch;
    int i = lower_bound(s->beats, s->beat_count, from);
    if (!atomic_load(&e->want_count) || i + 1 >= s->beat_count) return;
    int j = i + 4 < s->beat_count ? i + 4 : s->beat_count - 1;
    double beat = (s->beats[j] - s->beats[i]) / (j - i) * s->stretch;
    double lead = (s->beats[i] - from) * s->stretch, music = s->per_bar * beat - lead;
    if (music < 0) music = 0;
    e->counting = 1;
    e->fade = 1; /* the first click must be as sharp as the others */
    e->count_at = 0;
    e->count_music = (int64_t)llround(music);
    e->count_beat = beat;
    e->count_first = music + lead - s->per_bar * beat;
    for (int k = 0; k < s->per_bar; k++)
        click(e, s, i - s->per_bar + k, (int64_t)llround(e->count_first + k * beat), 1);
    for (int k = 0; k < s->cue_count; k++)
        if (fabs(s->cues[k].time - from) < 0.05)
            add_voice(e, (voice){s->cues[k].spoken->data, s->cues[k].spoken->length, 0, 0, SSZ_CUE, 0, 0});
}

/* The frame where ready sound ends, counting on from the current place. */
static int64_t ready_until(ssz_engine *e) {
    ssz_song *s = e->song;
    int count = atomic_load(&e->ready_count);
    if (!count || !s) return s ? s->length : 0;
    double cell = atomic_load(&e->cell_seconds);
    int i = (int)((double)e->at / s->stretch / cell);
    while (i < count && atomic_load(&e->ready[i])) i++;
    if (i >= count) return s->length;
    int64_t end = (int64_t)((double)i * cell * s->stretch);
    return end < s->length ? end : s->length;
}

/* Playing, and close enough to the edge of what is ready to start fading out.
   The end of the song itself is not such an edge. */
static int waits(ssz_engine *e) {
    if (!e->running || e->counting || !e->song) return 0;
    int64_t until = ready_until(e);
    return until < e->song->length && e->at + 2 * FADE >= until;
}

/* Start every click and cue that falls in the next `n` frames of the song. */
static void schedule(ssz_engine *e, int n) {
    ssz_song *s = e->song;
    double from = (double)e->at / s->stretch, to = (double)(e->at + n) / s->stretch;
    for (int i = lower_bound(s->beats, s->beat_count, from); i < s->beat_count && s->beats[i] < to; i++)
        click(e, s, i, (int64_t)llround(s->beats[i] * s->stretch) - e->at, 0);
    int looping = s->loop_end > 0;
    for (int i = 0; i < s->cue_count; i++) {
        double target = s->cues[i].time;
        /* In a loop the next section is the loop itself, not the one after. */
        int home = looping && fabs(target - EDGE - s->loop_start) < 0.02;
        if (home) target = s->loop_end + EDGE;
        else if (looping && target > s->loop_end - 0.02) continue;
        double at = announce_at(s, target, s->cues[i].spoken);
        if (home && at < s->loop_start) at = s->loop_start;
        if (at >= from && at < to)
            add_voice(e, (voice){s->cues[i].spoken->data, s->cues[i].spoken->length, 0,
                                 (int)((int64_t)llround(at * s->stretch) - e->at), SSZ_CUE, 0, 0});
    }
}

static inline void put(float *const *out, int route, int frame, float left, float right) {
    int a = route & 255, b = route >> 8;
    if (!a) return;
    if (b) { out[a - 1][frame] += left; out[b - 1][frame] += right; }
    else out[a - 1][frame] += 0.5f * (left + right);
}

static void mix(ssz_engine *e, float *const *out, int channels, int start, int n, int music, float *fades) {
    ssz_song *s = e->song;
    const float ease = 0.0045f; /* about 5 ms, so faders and mutes never click */
    float gains[2][1024], opens[2][1024];
    for (int source = 0; source < SSZ_SOURCES; source++) {
        int route = route_now(e, source, channels);
        /* An output that has gone cannot be written to, not even for a fade. */
        if ((e->routed[source] & 255) > channels || (e->routed[source] >> 8) > channels) {
            e->routed[source] = route;
            e->gain[source] = 0;
        }
        int moving = route != e->routed[source];
        float level = moving ? 0 : atomic_load(&e->level[source]);
        float open = atomic_load(&e->on[source]) ? 1 : 0, g = e->gain[source], o = e->open[source];
        const wav *w = source < SSZ_STEMS && s ? &s->stems[source] : NULL;
        int width = w ? w->bytes : 0, right = w && w->channels == 2 ? width : 0, step = width + right;
        const uint8_t *p = w && w->data && music ? w->data + e->at * step : NULL;
        for (int i = 0; i < n; i++) {
            g += (level - g) * ease;
            o += (open - o) * ease;
            if (source >= SSZ_STEMS) { gains[source - SSZ_STEMS][i] = g; opens[source - SSZ_STEMS][i] = o; }
            else if (p) {
                float k = g * o * fades[i];
                put(out, e->routed[source], start + i, sample(p, width) * k, sample(p + right, width) * k);
                p += step;
            }
        }
        if (moving && g < 0.001f) { e->routed[source] = route; g = 0; }
        e->gain[source] = g;
        e->open[source] = o;
    }
    for (int v = 0; v < VOICES; v++) {
        voice *one = &e->voices[v];
        if (!one->data) continue;
        for (int i = 0; i < n && one->data; i++) {
            if (one->delay > 0) { one->delay--; continue; }
            if (one->output) {
                if (one->output <= channels) out[one->output - 1][start + i] += one->data[one->at] * 0.8f;
            } else {
                int k = one->source - SSZ_STEMS;
                float x = one->data[one->at] * gains[k][i] * (one->always ? 1 : opens[k][i]) * fades[i];
                put(out, e->routed[one->source], start + i, x, x);
            }
            if (++one->at >= one->length) one->data = NULL;
        }
    }
}

void ssz_render(ssz_engine *e, float *const *out, int32_t channels, int32_t frames) {
    for (int c = 0; c < channels; c++) memset(out[c], 0, sizeof(float) * (size_t)frames);
    if (channels > SSZ_MAX_OUTPUTS) channels = SSZ_MAX_OUTPUTS;
    int test = atomic_exchange(&e->test_output, 0);
    for (int k = 0; test > 0 && k < 3; k++)
        add_voice(e, (voice){e->click[1], CLICK_LENGTH, 0, k * RATE / 6, SSZ_CLICK, 1, test});

    for (int done = 0; done < frames;) {
        ssz_song *arrived = atomic_exchange(&e->pending, NULL);
        if (arrived) e->next = arrived;
        if (e->next && e->running && same_sound(e->song, e->next)) { take_song(e, e->next); e->next = NULL; }
        int seek = atomic_load(&e->seek_number), want = atomic_load(&e->want_play);
        /* Close to the edge of what is ready: fade out in time, then wait. */
        int stall = waits(e);
        int change = e->next || seek != e->seek_done || want != e->running || stall;

        if (change && e->fade <= 0) {
            if (e->next) { take_song(e, e->next); e->next = NULL; }
            if (seek != e->seek_done && e->song) {
                e->at = (int64_t)llround(atomic_load(&e->seek_time) * e->song->stretch);
                if (e->at > e->song->length) e->at = e->song->length;
            }
            int moved = seek != e->seek_done || want != e->running;
            e->seek_done = seek;
            if (moved) for (int v = 0; v < VOICES; v++) if (!e->voices[v].output) e->voices[v].data = NULL;
            if (moved) { e->running = e->counting = 0; }
            if (moved && want && e->song) begin(e);
            else if (want && !e->song) { atomic_store(&e->want_play, 0); }
            if (e->song) atomic_store(&e->position, (double)e->at / e->song->stretch);
            stall = waits(e);
            change = stall;
        }
        int hold = stall && e->fade <= 0;
        atomic_store(&e->waiting, stall);

        int n = frames - done;
        if (n > 1024) n = 1024;
        int64_t end = 0;
        if (e->running) {
            ssz_song *s = e->song;
            int64_t loop = (int64_t)llround(s->loop_end * s->stretch);
            end = s->loop_end > 0 && e->at < loop && loop < s->length ? loop : s->length;
            if (s->loop_end > 0 && e->at < loop && loop >= s->length) end = s->length;
            int64_t left = e->counting ? e->count_music - e->count_at : end - e->at;
            if (left < n) n = (int)left;
            /* Stop where a fade-out must begin, so it ends before unready sound. */
            int64_t until = ready_until(e);
            if (!change && !e->counting && until < s->length && until - 2 * FADE - e->at < n)
                n = until - 2 * FADE - e->at > 0 ? (int)(until - 2 * FADE - e->at) : n;
        }
        if (change && e->fade > 0) { /* finish the fade-out first */
            int left = (int)ceil(e->fade * FADE);
            if (left < n) n = left;
        }
        float fades[1024];
        for (int i = 0; i < n; i++) {
            if (change || !e->running) { e->fade -= 1.0 / FADE; if (e->fade < 1e-9) e->fade = 0; }
            else { e->fade += 1.0 / FADE; if (e->fade > 1) e->fade = 1; }
            fades[i] = (float)e->fade;
        }
        int music = e->running && !e->counting && !hold;
        if (music && !change) schedule(e, n);
        if (n > 0) mix(e, out, channels, done, n, music, fades);
        done += n;

        if (e->counting) {
            e->count_at += n;
            int number = (int)floor(((double)e->count_at - e->count_first) / e->count_beat) + 1;
            atomic_store(&e->count, number < 1 ? 1 : number > e->song->per_bar ? e->song->per_bar : number);
            if (e->count_at >= e->count_music) {
                e->counting = 0;
                for (int i = 0; i < SSZ_STEMS; i++) e->gain[i] = 0; /* the music eases in */
            }
        } else {
            atomic_store(&e->count, 0);
            if (music) {
                e->at += n;
                if (e->at >= end) {
                    if (e->song->loop_end > 0) e->at = (int64_t)llround(e->song->loop_start * e->song->stretch);
                    else { e->at = 0; e->running = 0; e->fade = 0; atomic_store(&e->want_play, 0); }
                }
                /* a waiting seek already shows its own position */
                if (atomic_load(&e->seek_number) == e->seek_done)
                    atomic_store(&e->position, (double)e->at / e->song->stretch);
            }
        }
    }
    for (int c = 0; c < channels; c++)
        for (int i = 0; i < frames; i++) out[c][i] = out[c][i] > 1 ? 1 : out[c][i] < -1 ? -1 : out[c][i];
}
