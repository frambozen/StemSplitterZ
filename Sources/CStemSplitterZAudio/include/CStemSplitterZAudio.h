/* StemSplitterZ's playback engine. Plain C, so nothing on the audio thread can pause
   to allocate memory or wait for a lock.

   All functions are for the main thread, except ssz_render, which the audio
   device calls (or a test). Times are seconds in the original song, whatever
   speed is being played. */
#ifndef CSTEMSPLITTERZAUDIO_H
#define CSTEMSPLITTERZAUDIO_H
#include <stdint.h>

/* Stems 0-5 are drums, bass, vocals, guitar, piano, other. 6 is the kick, split off the drums,
   and 7 the lead guitar, split off the guitar, after a song is finished; each is silent while
   a song has none. */
enum { SSZ_STEMS = 8, SSZ_CLICK = 8, SSZ_CUE = 9, SSZ_SOURCES = 10, SSZ_MAX_OUTPUTS = 32 };

typedef struct ssz_engine ssz_engine;
typedef struct ssz_song ssz_song;

ssz_engine *ssz_create(void);
void ssz_destroy(ssz_engine *engine);

/* A song is built, then handed over. Building a new one with the same files
   and speed (to move a loop or add a cue) does not interrupt playback. */
ssz_song *ssz_song_new(int32_t speed_percent);
void ssz_song_free(ssz_song *song);                 /* only if never used */
int32_t ssz_song_stem(ssz_song *song, int32_t index, const char *wav_path); /* 0 = ok */
void ssz_song_beats(ssz_song *song, const double *beats, int32_t count, int32_t downbeat, int32_t per_bar);
int32_t ssz_song_cue(ssz_song *song, double time, const char *spoken_wav_path);
void ssz_song_loop(ssz_song *song, double start, double end);
/* Songs of one family (the same non-zero number, speed and length) take over
   from each other with no fade: a preview of a song and the finished song. */
void ssz_song_family(ssz_song *song, int32_t family);
void ssz_use_song(ssz_engine *engine, ssz_song *song);

void ssz_play(ssz_engine *engine, int32_t count_in);
void ssz_pause(ssz_engine *engine);
void ssz_seek(ssz_engine *engine, double time);
int32_t ssz_is_playing(ssz_engine *engine);
double ssz_position(ssz_engine *engine);
int32_t ssz_count(ssz_engine *engine);              /* 1, 2, ... during a count-in, else 0 */

/* For a song still being split: which cells of `cell_seconds` are ready.
   Playback fades out at the edge of what is ready, waits there, and goes on
   when more arrives. count = 0 means everything is ready. */
void ssz_set_ready(ssz_engine *engine, const uint8_t *cells, int32_t count, double cell_seconds);
int32_t ssz_is_waiting(ssz_engine *engine);

void ssz_set_level(ssz_engine *engine, int32_t source, float level);
void ssz_set_on(ssz_engine *engine, int32_t source, int32_t on);
/* Outputs count from 1. right = 0 sends a mono sum to `left` alone. If the
   device lacks them, stems use 1-2, while click and cues fall silent. */
void ssz_set_route(ssz_engine *engine, int32_t source, int32_t left, int32_t right);

/* Fills outputs[channel][frame] at 44.1 kHz. */
void ssz_render(ssz_engine *engine, float *const *outputs, int32_t channels, int32_t frames);

/* Devices (Core Audio on macOS, WASAPI on Windows). Call ssz_devices_refresh, then ask by index. */
int32_t ssz_devices_refresh(void);
const char *ssz_device_name(int32_t index);
const char *ssz_device_uid(int32_t index);
int32_t ssz_device_outputs(int32_t index);
int32_t ssz_device_is_default(int32_t index);
int32_t ssz_device_changes(void);                     /* goes up when devices change */
int32_t ssz_open(ssz_engine *engine, const char *uid); /* "" = the system's default. 0 = ok */
void ssz_close(ssz_engine *engine);
int32_t ssz_open_outputs(ssz_engine *engine);
void ssz_test_output(ssz_engine *engine, int32_t output); /* three clicks on one output */

#endif
