#ifndef SSZ_INTERNAL_H
#define SSZ_INTERNAL_H
#include <pthread.h>
#include <stdatomic.h>
struct ssz_device;
struct ssz_engine;
struct ssz_device **ssz_engine_device(struct ssz_engine *engine);
#endif
