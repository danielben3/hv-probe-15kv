#ifndef DAQ_ACQUIRE_H
#define DAQ_ACQUIRE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "daq_proto.h"

#ifdef __cplusplus
extern "C" {
#endif

/* STREAM mode: 10-100 kSPS DMA ping-pong double buffer (512 samples per half) */
#define DAQ_STREAM_CHUNK_SAMPLES     512U
#define DAQ_STREAM_DMA_BUF_SAMPLES   (DAQ_STREAM_CHUNK_SAMPLES * 2U)
#define DAQ_STREAM_RATE_MIN_HZ       10000U
#define DAQ_STREAM_RATE_MAX_HZ       100000U
#define DAQ_STREAM_DEFAULT_RATE_HZ   50000U

/* BURST mode: 4 MSPS 12-bit ADC -> 48,000-sample (96 KB) circular DMA buffer */
#define DAQ_BURST_BUF_SAMPLES        48000U
#define DAQ_BURST_RATE_HZ            4000000U
#define DAQ_BURST_DEFAULT_PRETRIG    9600U  /* 20% pre-trigger (2.4 ms @ 4 MSPS) */

/* Telemetry & saturation thresholds (2S LiFePO4 pack: 6.4 V nom, low_bat < 6000 mV) */
#define DAQ_LOW_BAT_THRESHOLD_MV     6000U
#define DAQ_ADC_CLAMP_HIGH_COUNTS    4070U
#define DAQ_ADC_CLAMP_LOW_COUNTS     25U

typedef enum {
    DAQ_STATE_IDLE = 0,
    DAQ_STATE_STREAMING,
    DAQ_STATE_BURST_PRETRIG,
    DAQ_STATE_BURST_ARMED,
    DAQ_STATE_BURST_POSTTRIG,
    DAQ_STATE_BURST_READOUT,
    DAQ_STATE_FAULT
} daq_acq_state_t;

typedef enum {
    DAQ_TRIG_SRC_COMP1    = 0, /* Internal COMP1 + DAC1 analog threshold */
    DAQ_TRIG_SRC_OPTICAL  = 1, /* External optical fiber trigger (EXTI) */
    DAQ_TRIG_SRC_SOFTWARE = 2  /* Manual / command-initiated trigger */
} daq_trig_source_t;

typedef struct {
    daq_mode_t        mode;
    uint32_t          stream_rate_hz;
    uint32_t          burst_pretrig_samples;
    daq_trig_source_t trig_source;
    uint16_t          trig_threshold_mv;
} daq_acq_config_t;

typedef struct {
    daq_acq_config_t cfg;
    daq_acq_state_t  state;

    /* Caller-owned DMA buffers (avoids dynamic allocation on MCU) */
    uint16_t *stream_dma_buf;
    size_t    stream_buf_len;
    uint16_t *burst_dma_buf;
    size_t    burst_buf_len;

    /* Live telemetry sampled from GPIOs / battery ADC */
    daq_range_code_t range_code;
    uint16_t         vbat_mv;

    /* Frame sequence counter */
    uint32_t seq;

    /* STREAM ping-pong pending flags (bit 0 = first half, bit 1 = second half) */
    volatile uint8_t stream_half_pending;

    /* BURST circular DMA state */
    uint32_t          burst_samples_captured;
    uint32_t          burst_trig_dma_pos;
    uint32_t          burst_start_idx;
    uint32_t          burst_readout_offset;
    daq_trig_source_t burst_last_trig_src;

    /* Diagnostics */
    uint32_t frames_emitted;
    uint32_t stream_overruns;
    uint32_t bursts_completed;
} daq_acq_ctx_t;

/* Initialize acquisition context with externally allocated DMA buffers */
bool daq_acq_init(
    daq_acq_ctx_t *ctx,
    uint16_t *stream_dma_buf,
    size_t stream_buf_len,
    uint16_t *burst_dma_buf,
    size_t burst_buf_len
);

/* Apply mode, sample rate, pre-trigger depth, and trigger settings (must be IDLE) */
bool daq_acq_configure(daq_acq_ctx_t *ctx, const daq_acq_config_t *cfg);

/* Start acquisition according to current configuration */
bool daq_acq_start(daq_acq_ctx_t *ctx);

/* Stop acquisition and return to IDLE */
void daq_acq_stop(daq_acq_ctx_t *ctx);

/* Update range switch and battery voltage telemetry */
void daq_acq_update_telemetry(
    daq_acq_ctx_t *ctx,
    daq_range_code_t range_code,
    uint16_t vbat_mv
);

/* STREAM mode DMA ISR notifications */
void daq_acq_on_stream_dma_half(daq_acq_ctx_t *ctx);
void daq_acq_on_stream_dma_full(daq_acq_ctx_t *ctx);

/*
 * BURST mode progression callbacks:
 * - on_burst_pretrig_ready: called once DMA has captured at least pretrig_samples
 * - on_burst_trigger: called from COMP1/EXTI ISR with current DMA write index
 * - on_burst_posttrig_complete: called when post-trigger DMA stop fires
 */
void daq_acq_on_burst_pretrig_ready(daq_acq_ctx_t *ctx);
bool daq_acq_on_burst_trigger(
    daq_acq_ctx_t *ctx,
    uint32_t dma_write_idx,
    daq_trig_source_t src
);
void daq_acq_on_burst_posttrig_complete(daq_acq_ctx_t *ctx);

/*
 * Circular ring-buffer chunk extraction helper (handles wrap-around cleanly).
 * Copies up to max_samples starting at (start_idx + chunk_offset) % ring_len.
 */
size_t daq_ring_extract_chunk(
    const uint16_t *ring,
    size_t ring_len,
    size_t start_idx,
    size_t chunk_offset,
    uint16_t *dst,
    size_t max_samples
);

/*
 * Poll for the next serialized wire frame (STREAM half-buffer or BURST chunk).
 * Returns true and writes *out_len bytes to out_frame_buf if a frame is ready.
 */
bool daq_acq_poll_next_frame(
    daq_acq_ctx_t *ctx,
    uint8_t *out_frame_buf,
    size_t out_cap,
    size_t *out_len
);

#ifdef __cplusplus
}
#endif

#endif /* DAQ_ACQUIRE_H */
