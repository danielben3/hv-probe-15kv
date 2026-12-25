#include "daq_acquire.h"
#include <string.h>

static bool detect_adc_clamp(const uint16_t *samples, size_t count) {
    for (size_t i = 0; i < count; ++i) {
        const uint16_t s = samples[i] & 0x0FFFU;
        if (s >= DAQ_ADC_CLAMP_HIGH_COUNTS || s <= DAQ_ADC_CLAMP_LOW_COUNTS) {
            return true;
        }
    }
    return false;
}

bool daq_acq_init(
    daq_acq_ctx_t *ctx,
    uint16_t *stream_dma_buf,
    size_t stream_buf_len,
    uint16_t *burst_dma_buf,
    size_t burst_buf_len
) {
    if (ctx == NULL || stream_dma_buf == NULL || burst_dma_buf == NULL) {
        return false;
    }
    if (stream_buf_len < DAQ_STREAM_DMA_BUF_SAMPLES || burst_buf_len < DAQ_MAX_CHUNK_SAMPLES) {
        return false;
    }

    memset(ctx, 0, sizeof(*ctx));
    ctx->stream_dma_buf = stream_dma_buf;
    ctx->stream_buf_len = stream_buf_len;
    ctx->burst_dma_buf  = burst_dma_buf;
    ctx->burst_buf_len  = burst_buf_len;

    ctx->cfg.mode                  = DAQ_MODE_STREAM;
    ctx->cfg.stream_rate_hz        = DAQ_STREAM_DEFAULT_RATE_HZ;
    ctx->cfg.burst_pretrig_samples = (burst_buf_len >= DAQ_BURST_DEFAULT_PRETRIG)
                                     ? DAQ_BURST_DEFAULT_PRETRIG
                                     : (uint32_t)(burst_buf_len / 5U);
    ctx->cfg.trig_source           = DAQ_TRIG_SRC_COMP1;
    ctx->cfg.trig_threshold_mv     = 1650U;

    ctx->range_code = DAQ_RANGE_5000_UNI;
    ctx->vbat_mv    = 6400U; /* 2S LiFePO4 nominal (6.4 V) */
    ctx->state      = DAQ_STATE_IDLE;
    return true;
}

bool daq_acq_configure(daq_acq_ctx_t *ctx, const daq_acq_config_t *cfg) {
    if (ctx == NULL || cfg == NULL) {
        return false;
    }
    if (ctx->state != DAQ_STATE_IDLE) {
        return false;
    }
    if (cfg->mode != DAQ_MODE_STREAM && cfg->mode != DAQ_MODE_BURST) {
        return false;
    }
    if (cfg->stream_rate_hz < DAQ_STREAM_RATE_MIN_HZ ||
        cfg->stream_rate_hz > DAQ_STREAM_RATE_MAX_HZ) {
        return false;
    }
    if (cfg->burst_pretrig_samples >= ctx->burst_buf_len) {
        return false;
    }

    ctx->cfg = *cfg;
    return true;
}

bool daq_acq_start(daq_acq_ctx_t *ctx) {
    if (ctx == NULL || ctx->state != DAQ_STATE_IDLE) {
        return false;
    }

    ctx->stream_half_pending    = 0U;
    ctx->burst_samples_captured = 0U;
    ctx->burst_trig_dma_pos     = 0U;
    ctx->burst_start_idx        = 0U;
    ctx->burst_readout_offset   = 0U;

    if (ctx->cfg.mode == DAQ_MODE_STREAM) {
        ctx->state = DAQ_STATE_STREAMING;
    } else {
        if (ctx->cfg.burst_pretrig_samples == 0U) {
            ctx->state = DAQ_STATE_BURST_ARMED;
        } else {
            ctx->state = DAQ_STATE_BURST_PRETRIG;
        }
    }
    return true;
}

void daq_acq_stop(daq_acq_ctx_t *ctx) {
    if (ctx == NULL) {
        return;
    }
    ctx->stream_half_pending = 0U;
    ctx->state = DAQ_STATE_IDLE;
}

void daq_acq_update_telemetry(
    daq_acq_ctx_t *ctx,
    daq_range_code_t range_code,
    uint16_t vbat_mv
) {
    if (ctx == NULL) {
        return;
    }
    if (range_code <= DAQ_RANGE_10000_BIP) {
        ctx->range_code = range_code;
    }
    ctx->vbat_mv = vbat_mv;
}

void daq_acq_on_stream_dma_half(daq_acq_ctx_t *ctx) {
    if (ctx == NULL || ctx->state != DAQ_STATE_STREAMING) {
        return;
    }
    if ((ctx->stream_half_pending & 0x01U) != 0U) {
        ctx->stream_overruns++;
    }
    ctx->stream_half_pending |= 0x01U;
}

void daq_acq_on_stream_dma_full(daq_acq_ctx_t *ctx) {
    if (ctx == NULL || ctx->state != DAQ_STATE_STREAMING) {
        return;
    }
    if ((ctx->stream_half_pending & 0x02U) != 0U) {
        ctx->stream_overruns++;
    }
    ctx->stream_half_pending |= 0x02U;
}

void daq_acq_on_burst_pretrig_ready(daq_acq_ctx_t *ctx) {
    if (ctx == NULL) {
        return;
    }
    if (ctx->state == DAQ_STATE_BURST_PRETRIG) {
        ctx->state = DAQ_STATE_BURST_ARMED;
    }
}

bool daq_acq_on_burst_trigger(
    daq_acq_ctx_t *ctx,
    uint32_t dma_write_idx,
    daq_trig_source_t src
) {
    if (ctx == NULL || ctx->state != DAQ_STATE_BURST_ARMED) {
        return false;
    }

    const uint32_t ring_len = (uint32_t)ctx->burst_buf_len;
    const uint32_t trig_pos = dma_write_idx % ring_len;
    const uint32_t pretrig  = ctx->cfg.burst_pretrig_samples;

    ctx->burst_trig_dma_pos  = trig_pos;
    ctx->burst_start_idx     = (trig_pos + ring_len - pretrig) % ring_len;
    ctx->burst_last_trig_src = src;
    ctx->burst_readout_offset = 0U;

    const uint32_t posttrig = ring_len - pretrig;
    if (posttrig == 0U) {
        ctx->state = DAQ_STATE_BURST_READOUT;
    } else {
        ctx->state = DAQ_STATE_BURST_POSTTRIG;
    }
    return true;
}

void daq_acq_on_burst_posttrig_complete(daq_acq_ctx_t *ctx) {
    if (ctx == NULL) {
        return;
    }
    if (ctx->state == DAQ_STATE_BURST_POSTTRIG) {
        ctx->burst_readout_offset = 0U;
        ctx->state = DAQ_STATE_BURST_READOUT;
    }
}

size_t daq_ring_extract_chunk(
    const uint16_t *ring,
    size_t ring_len,
    size_t start_idx,
    size_t chunk_offset,
    uint16_t *dst,
    size_t max_samples
) {
    if (ring == NULL || dst == NULL || ring_len == 0U || chunk_offset >= ring_len) {
        return 0U;
    }

    const size_t remaining = ring_len - chunk_offset;
    const size_t n = (remaining < max_samples) ? remaining : max_samples;
    const size_t pos = (start_idx + chunk_offset) % ring_len;
    const size_t first_part = ring_len - pos;

    if (n <= first_part) {
        memcpy(dst, &ring[pos], n * sizeof(uint16_t));
    } else {
        memcpy(dst, &ring[pos], first_part * sizeof(uint16_t));
        memcpy(&dst[first_part], &ring[0], (n - first_part) * sizeof(uint16_t));
    }
    return n;
}

bool daq_acq_poll_next_frame(
    daq_acq_ctx_t *ctx,
    uint8_t *out_frame_buf,
    size_t out_cap,
    size_t *out_len
) {
    if (ctx == NULL || out_frame_buf == NULL) {
        return false;
    }

    if (ctx->state == DAQ_STATE_STREAMING) {
        const uint16_t *chunk_ptr = NULL;
        if ((ctx->stream_half_pending & 0x01U) != 0U) {
            ctx->stream_half_pending &= 0xFEU;
            chunk_ptr = &ctx->stream_dma_buf[0];
        } else if ((ctx->stream_half_pending & 0x02U) != 0U) {
            ctx->stream_half_pending &= 0xFDU;
            chunk_ptr = &ctx->stream_dma_buf[DAQ_STREAM_CHUNK_SAMPLES];
        } else {
            return false;
        }

        uint8_t flags = DAQ_FLAG_NONE;
        if (detect_adc_clamp(chunk_ptr, DAQ_STREAM_CHUNK_SAMPLES)) {
            flags |= DAQ_FLAG_CLAMP;
        }
        if (ctx->vbat_mv < DAQ_LOW_BAT_THRESHOLD_MV) {
            flags |= DAQ_FLAG_LOW_BAT;
        }

        daq_frame_header_t hdr;
        hdr.magic          = DAQ_PROTO_MAGIC;
        hdr.version        = DAQ_PROTO_VERSION;
        hdr.mode           = (uint8_t)DAQ_MODE_STREAM;
        hdr.range_code     = (uint8_t)ctx->range_code;
        hdr.flags          = flags;
        hdr.vbat_mv        = ctx->vbat_mv;
        hdr.seq            = ctx->seq;
        hdr.sample_rate_hz = ctx->cfg.stream_rate_hz;
        hdr.trig_idx       = DAQ_TRIG_IDX_NONE;
        hdr.n_samples      = DAQ_STREAM_CHUNK_SAMPLES;
        hdr.reserved       = 0U;

        if (daq_frame_serialize(&hdr, chunk_ptr, out_frame_buf, out_cap, out_len) != DAQ_PROTO_OK) {
            return false;
        }
        ctx->seq++;
        ctx->frames_emitted++;
        return true;
    }

    if (ctx->state == DAQ_STATE_BURST_READOUT) {
        if (ctx->burst_readout_offset >= ctx->burst_buf_len) {
            ctx->bursts_completed++;
            ctx->state = DAQ_STATE_IDLE;
            return false;
        }

        uint16_t chunk_tmp[DAQ_MAX_CHUNK_SAMPLES];
        const size_t n = daq_ring_extract_chunk(
            ctx->burst_dma_buf,
            ctx->burst_buf_len,
            ctx->burst_start_idx,
            ctx->burst_readout_offset,
            chunk_tmp,
            DAQ_MAX_CHUNK_SAMPLES
        );
        if (n == 0U) {
            ctx->bursts_completed++;
            ctx->state = DAQ_STATE_IDLE;
            return false;
        }

        uint8_t flags = DAQ_FLAG_TRIG;
        if (detect_adc_clamp(chunk_tmp, n)) {
            flags |= DAQ_FLAG_CLAMP;
        }
        if (ctx->vbat_mv < DAQ_LOW_BAT_THRESHOLD_MV) {
            flags |= DAQ_FLAG_LOW_BAT;
        }

        daq_frame_header_t hdr;
        hdr.magic          = DAQ_PROTO_MAGIC;
        hdr.version        = DAQ_PROTO_VERSION;
        hdr.mode           = (uint8_t)DAQ_MODE_BURST;
        hdr.range_code     = (uint8_t)ctx->range_code;
        hdr.flags          = flags;
        hdr.vbat_mv        = ctx->vbat_mv;
        hdr.seq            = ctx->seq;
        hdr.sample_rate_hz = DAQ_BURST_RATE_HZ;
        hdr.trig_idx       = ctx->cfg.burst_pretrig_samples;
        hdr.n_samples      = (uint16_t)n;
        hdr.reserved       = 0U;

        if (daq_frame_serialize(&hdr, chunk_tmp, out_frame_buf, out_cap, out_len) != DAQ_PROTO_OK) {
            return false;
        }

        ctx->burst_readout_offset += (uint32_t)n;
        ctx->seq++;
        ctx->frames_emitted++;

        if (ctx->burst_readout_offset >= ctx->burst_buf_len) {
            ctx->bursts_completed++;
            ctx->state = DAQ_STATE_IDLE;
        }
        return true;
    }

    return false;
}
