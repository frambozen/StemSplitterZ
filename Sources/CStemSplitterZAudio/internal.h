#ifndef SSZ_INTERNAL_H
#define SSZ_INTERNAL_H
#include <stdatomic.h>

/* A lock and a thread for the main and prefetch threads (never the audio thread): pthreads on macOS and Linux,
   Windows' own on Windows. */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef SRWLOCK ssz_lock;
typedef HANDLE ssz_thread;
#define ssz_lock_init(l) InitializeSRWLock(l)
#define ssz_lock_take(l) AcquireSRWLockExclusive(l)
#define ssz_lock_give(l) ReleaseSRWLockExclusive(l)
#define ssz_lock_end(l) ((void)(l))
#define ssz_nap_ms(ms) Sleep(ms)
#else
#include <pthread.h>
#include <unistd.h>
typedef pthread_mutex_t ssz_lock;
typedef pthread_t ssz_thread;
#define ssz_lock_init(l) pthread_mutex_init(l, NULL)
#define ssz_lock_take(l) pthread_mutex_lock(l)
#define ssz_lock_give(l) pthread_mutex_unlock(l)
#define ssz_lock_end(l) pthread_mutex_destroy(l)
#define ssz_nap_ms(ms) usleep((ms) * 1000)
#endif

struct ssz_device;
struct ssz_engine;
struct ssz_device **ssz_engine_device(struct ssz_engine *engine);
#endif
