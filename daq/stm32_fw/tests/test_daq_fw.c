#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "daq_proto.h"
#include "daq_acquire.h"
#include "spi_link.h"

static int g_tests_run    = 0;
static int g_tests_failed = 0;

#define EXPECT_TRUE(cond, msg) do { \
    if (!(cond)) { \
        fprintf(stderr, "  [FAIL] %s (line %d): %s\n", __func__, __LINE__, (msg)); \
        return 1; \
    } \
} while (0)

#define EXPECT_EQ_U32(actual, expected, msg) do { \
    uint32_t _a = (uint32_t)(actual); \
    uint32_t _e = (uint32_t)(expected); \
    if (_a != _e) { \
        fprintf(stderr, "  [FAIL] %s (line %d): %s (got 0x%08X / %u, expected 0x%08X / %u)\n", \
                __func__, __LINE__, (msg), _a, _a, _e, _e); \
        return 1; \
    } \
} while (0)

#define RUN_TEST(fn) do { \
    g_tests_run++; \
    int _rc = fn(); \
    if (_rc == 0) { \
        printf("[PASS] %s\n", #fn); \
    } else { \
        g_tests_failed++; \
        printf("[FAIL] %s\n", #fn); \
    } \
} while (0)

/* Static DMA buffers for host tests (avoid 96 KB stack allocation) */
static uint16_t s_stream_dma[DAQ_STREAM_DMA_BUF_SAMPLES];
static uint16_t s_burst_dma[DAQ_BURST_BUF_SAMPLES];
static uint8_t  s_wire_buf[DAQ_MAX_FRAME_BYTES];

/* 1. Verify exact 24-byte packed header size and field offsets (<HBBBBHIIIHH) */
static int test_header_layout_and_size(void) {
    EXPECT_EQ_U32(sizeof(daq_frame_header_t), 24U, "sizeof(daq_frame_header_t) == 24");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, magic),          0U,  "offsetof magic");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, version),        2U,  "offsetof version");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, mode),           3U,  "offsetof mode");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, range_code),     4U,  "offsetof range_code");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, flags),          5U,  "offsetof flags");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, vbat_mv),        6U,  "offsetof vbat_mv");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, seq),            8U,  "offsetof seq");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, sample_rate_hz), 12U, "offsetof sample_rate_hz");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, trig_idx),       16U, "offsetof trig_idx");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, n_samples),      20U, "offsetof n_samples");
    EXPECT_EQ_U32(offsetof(daq_frame_header_t, reserved),       22U, "offsetof reserved");
    return 0;
}

/* 2. Verify IEEE 802.3 CRC32 standard test vector ("123456789" == 0xCBF43926) */
static int test_crc32_vectors(void) {
    const uint8_t vec[] = "123456789";
    EXPECT_EQ_U32(daq_crc32(vec, 9U), 0xCBF43926UL, "CRC32('123456789') == 0xCBF43926");
    EXPECT_EQ_U32(daq_crc32(vec, 0U), 0x00000000UL, "CRC32('') == 0");

    /* Incremental update must equal single-shot CRC32 */
    uint32_t crc = daq_crc32_update(0UL, vec, 4U);
    crc = daq_crc32_update(crc, vec + 4U, 5U);
    EXPECT_EQ_U32(crc, 0xCBF43926UL, "incremental CRC32 == 0xCBF43926");
    return 0;
}

/* 3. Verify exact wire bytes and serializer/validator round-trip */
static int test_frame_serialize_and_exact_wire_bytes(void) {
    daq_frame_header_t hdr;
    hdr.magic          = DAQ_PROTO_MAGIC;
    hdr.version        = DAQ_PROTO_VERSION;
    hdr.mode           = (uint8_t)DAQ_MODE_BURST;
    hdr.range_code     = (uint8_t)DAQ_RANGE_10000_BIP;
    hdr.flags          = (uint8_t)(DAQ_FLAG_TRIG | DAQ_FLAG_LOW_BAT);
    hdr.vbat_mv        = 3350U;        /* 0x0D16 -> LE: 16 0D */
    hdr.seq            = 0x01020304UL; /* LE: 04 03 02 01 */
    hdr.sample_rate_hz = 4000000UL;    /* 0x003D0900 -> LE: 00 09 3D 00 */
    hdr.trig_idx       = 9600UL;       /* 0x00002580 -> LE: 80 25 00 00 */
    hdr.n_samples      = 3U;           /* LE: 03 00 */
    hdr.reserved       = 0xFFFFU;      /* serializer must force 0x0000 */

    const uint16_t samples[3] = { 0x0123U, 0x0800U, 0x0FFFU };
    size_t wire_len = 0U;

    daq_proto_status_t st = daq_frame_serialize(&hdr, samples, s_wire_buf, sizeof(s_wire_buf), &wire_len);
    EXPECT_EQ_U32((uint32_t)st, (uint32_t)DAQ_PROTO_OK, "serialize returns OK");
    EXPECT_EQ_U32((uint32_t)wire_len, 24U + 6U + 4U, "wire_len == 34");

    /* Exact expected header + payload bytes (30 bytes before CRC32) */
    const uint8_t expected_prefix[30] = {
        0x55, 0xAA,             /* magic 0xAA55 */
        0x01,                   /* version 1 */
        0x01,                   /* mode BURST */
        0x02,                   /* range_code 10000_BIP */
        0x05,                   /* flags TRIG | LOW_BAT */
        0x16, 0x0D,             /* vbat_mv 3350 */
        0x04, 0x03, 0x02, 0x01, /* seq */
        0x00, 0x09, 0x3D, 0x00, /* sample_rate_hz 4,000,000 */
        0x80, 0x25, 0x00, 0x00, /* trig_idx 9600 */
        0x03, 0x00,             /* n_samples 3 */
        0x00, 0x00,             /* reserved 0 */
        0x23, 0x01,             /* sample[0] */
        0x00, 0x08,             /* sample[1] */
        0xFF, 0x0F              /* sample[2] */
    };
    EXPECT_TRUE(memcmp(s_wire_buf, expected_prefix, sizeof(expected_prefix)) == 0,
                "exact little-endian wire header + payload bytes match");

    /* Validate round-trip */
    daq_frame_header_t parsed;
    const uint8_t *samples_ptr = NULL;
    st = daq_frame_validate(s_wire_buf, wire_len, &parsed, &samples_ptr);
    EXPECT_EQ_U32((uint32_t)st, (uint32_t)DAQ_PROTO_OK, "validate returns OK");
    EXPECT_EQ_U32(parsed.magic, DAQ_PROTO_MAGIC, "parsed magic");
    EXPECT_EQ_U32(parsed.version, DAQ_PROTO_VERSION, "parsed version");
    EXPECT_EQ_U32(parsed.mode, DAQ_MODE_BURST, "parsed mode");
    EXPECT_EQ_U32(parsed.range_code, DAQ_RANGE_10000_BIP, "parsed range_code");
    EXPECT_EQ_U32(parsed.flags, DAQ_FLAG_TRIG | DAQ_FLAG_LOW_BAT, "parsed flags");
    EXPECT_EQ_U32(parsed.vbat_mv, 3350U, "parsed vbat_mv");
    EXPECT_EQ_U32(parsed.seq, 0x01020304UL, "parsed seq");
    EXPECT_EQ_U32(parsed.sample_rate_hz, 4000000UL, "parsed sample_rate_hz");
    EXPECT_EQ_U32(parsed.trig_idx, 9600UL, "parsed trig_idx");
    EXPECT_EQ_U32(parsed.n_samples, 3U, "parsed n_samples");
    EXPECT_EQ_U32(parsed.reserved, 0U, "parsed reserved == 0");
    EXPECT_TRUE(samples_ptr == &s_wire_buf[24], "samples_ptr points to offset 24");

    /* Flip one bit in payload -> must fail with BAD_CRC */
    s_wire_buf[25] ^= 0x01U;
    st = daq_frame_validate(s_wire_buf, wire_len, &parsed, NULL);
    EXPECT_EQ_U32((uint32_t)st, (uint32_t)DAQ_PROTO_ERR_BAD_CRC, "corrupted bit fails CRC");
    s_wire_buf[25] ^= 0x01U;

    /* Bad magic -> BAD_MAGIC */
    s_wire_buf[0] = 0x00U;
    st = daq_frame_validate(s_wire_buf, wire_len, &parsed, NULL);
    EXPECT_EQ_U32((uint32_t)st, (uint32_t)DAQ_PROTO_ERR_BAD_MAGIC, "bad magic rejected");

    return 0;
}

/* 4. Verify 2-bit range GPIO decoder */
static int test_range_gpio_decoder(void) {
    EXPECT_EQ_U32(daq_decode_range_gpio(0U, 0U), DAQ_RANGE_1000,      "00 -> 1:1000");
    EXPECT_EQ_U32(daq_decode_range_gpio(1U, 0U), DAQ_RANGE_5000_UNI,  "01 -> 1:5000 UNI");
    EXPECT_EQ_U32(daq_decode_range_gpio(0U, 1U), DAQ_RANGE_10000_BIP, "10 -> 1:10000 BIP");
    EXPECT_EQ_U32(daq_decode_range_gpio(1U, 1U), DAQ_RANGE_INVALID,   "11 -> INVALID");

    EXPECT_EQ_U32(daq_range_attenuation(DAQ_RANGE_1000),      1000U,  "atten 1000");
    EXPECT_EQ_U32(daq_range_attenuation(DAQ_RANGE_5000_UNI),  5000U,  "atten 5000");
    EXPECT_EQ_U32(daq_range_attenuation(DAQ_RANGE_10000_BIP), 10000U, "atten 10000");
    EXPECT_EQ_U32(daq_range_attenuation(DAQ_RANGE_INVALID),   0U,     "atten invalid");
    return 0;
}

/* 5. Verify STREAM mode ping-pong double buffering (512 samples per chunk) */
static int test_stream_mode_ping_pong_chunking(void) {
    daq_acq_ctx_t ctx;
    EXPECT_TRUE(daq_acq_init(&ctx, s_stream_dma, DAQ_STREAM_DMA_BUF_SAMPLES,
                             s_burst_dma, DAQ_BURST_BUF_SAMPLES), "init ok");

    daq_acq_config_t cfg = {
        .mode                  = DAQ_MODE_STREAM,
        .stream_rate_hz        = 50000UL,
        .burst_pretrig_samples = DAQ_BURST_DEFAULT_PRETRIG,
        .trig_source           = DAQ_TRIG_SRC_COMP1,
        .trig_threshold_mv     = 1650U
    };
    EXPECT_TRUE(daq_acq_configure(&ctx, &cfg), "configure stream");
    daq_acq_update_telemetry(&ctx, DAQ_RANGE_5000_UNI, 5800U); /* low battery (< 6000 mV, 2S LiFePO4) */
    EXPECT_TRUE(daq_acq_start(&ctx), "start stream");
    EXPECT_EQ_U32(ctx.state, DAQ_STATE_STREAMING, "state == STREAMING");

    /* Fill first half [0..511] with normal values (1000..1511) */
    for (uint16_t i = 0U; i < DAQ_STREAM_CHUNK_SAMPLES; ++i) {
        s_stream_dma[i] = (uint16_t)(1000U + i);
    }
    /* Fill second half [512..1023] with a clamped sample at index 10 */
    for (uint16_t i = 0U; i < DAQ_STREAM_CHUNK_SAMPLES; ++i) {
        s_stream_dma[DAQ_STREAM_CHUNK_SAMPLES + i] = (uint16_t)(2000U + i);
    }
    s_stream_dma[DAQ_STREAM_CHUNK_SAMPLES + 10U] = 4090U; /* triggers DAQ_FLAG_CLAMP */

    daq_acq_on_stream_dma_half(&ctx);
    size_t frame_len = 0U;
    EXPECT_TRUE(daq_acq_poll_next_frame(&ctx, s_wire_buf, sizeof(s_wire_buf), &frame_len), "poll half 0");
    EXPECT_EQ_U32((uint32_t)frame_len, (uint32_t)daq_frame_size(512U), "stream frame size 1052");

    daq_frame_header_t hdr;
    const uint8_t *samples_ptr = NULL;
    EXPECT_EQ_U32((uint32_t)daq_frame_validate(s_wire_buf, frame_len, &hdr, &samples_ptr),
                  (uint32_t)DAQ_PROTO_OK, "half 0 valid");
    EXPECT_EQ_U32(hdr.mode, DAQ_MODE_STREAM, "mode STREAM");
    EXPECT_EQ_U32(hdr.seq, 0U, "seq 0");
    EXPECT_EQ_U32(hdr.n_samples, 512U, "n_samples 512");
    EXPECT_EQ_U32(hdr.sample_rate_hz, 50000UL, "rate 50k");
    EXPECT_EQ_U32(hdr.flags, DAQ_FLAG_LOW_BAT, "only LOW_BAT flag set on half 0");
    uint16_t first_sample = (uint16_t)((uint16_t)samples_ptr[0] | ((uint16_t)samples_ptr[1] << 8));
    EXPECT_EQ_U32(first_sample, 1000U, "first sample == 1000");

    /* Trigger full transfer ISR -> second half */
    daq_acq_on_stream_dma_full(&ctx);
    EXPECT_TRUE(daq_acq_poll_next_frame(&ctx, s_wire_buf, sizeof(s_wire_buf), &frame_len), "poll half 1");
    EXPECT_EQ_U32((uint32_t)daq_frame_validate(s_wire_buf, frame_len, &hdr, &samples_ptr),
                  (uint32_t)DAQ_PROTO_OK, "half 1 valid");
    EXPECT_EQ_U32(hdr.seq, 1U, "seq 1");
    EXPECT_EQ_U32(hdr.flags, DAQ_FLAG_CLAMP | DAQ_FLAG_LOW_BAT, "CLAMP + LOW_BAT set on half 1");
    first_sample = (uint16_t)((uint16_t)samples_ptr[0] | ((uint16_t)samples_ptr[1] << 8));
    EXPECT_EQ_U32(first_sample, 2000U, "half 1 first sample == 2000");

    /* No more pending frames */
    EXPECT_TRUE(!daq_acq_poll_next_frame(&ctx, s_wire_buf, sizeof(s_wire_buf), &frame_len), "no extra frame");
    daq_acq_stop(&ctx);
    EXPECT_EQ_U32(ctx.state, DAQ_STATE_IDLE, "stopped -> IDLE");
    return 0;
}

/* 6. Verify BURST mode 48,000-sample circular DMA wrap-around pre-trigger extraction */
static int test_burst_ring_wraparound_pretrigger(void) {
    daq_acq_ctx_t ctx;
    EXPECT_TRUE(daq_acq_init(&ctx, s_stream_dma, DAQ_STREAM_DMA_BUF_SAMPLES,
                             s_burst_dma, DAQ_BURST_BUF_SAMPLES), "init ok");

    const uint32_t pretrig      = 9600U;
    const uint32_t trig_dma_pos = 1234U; /* forces wrap-around: start = (1234 + 48000 - 9600) % 48000 = 39634 */
    const uint32_t expected_start = (trig_dma_pos + DAQ_BURST_BUF_SAMPLES - pretrig) % DAQ_BURST_BUF_SAMPLES;

    daq_acq_config_t cfg = {
        .mode                  = DAQ_MODE_BURST,
        .stream_rate_hz        = 50000UL,
        .burst_pretrig_samples = pretrig,
        .trig_source           = DAQ_TRIG_SRC_COMP1,
        .trig_threshold_mv     = 2000U
    };
    EXPECT_TRUE(daq_acq_configure(&ctx, &cfg), "configure burst");
    daq_acq_update_telemetry(&ctx, DAQ_RANGE_10000_BIP, 6500U); /* nominal 2S LiFePO4 (>= 6000 mV) */
    EXPECT_TRUE(daq_acq_start(&ctx), "start burst");
    EXPECT_EQ_U32(ctx.state, DAQ_STATE_BURST_PRETRIG, "state == BURST_PRETRIG");

    /* Fill circular buffer so that chronological sample k sits at (expected_start + k) % 48000 */
    for (uint32_t k = 0U; k < DAQ_BURST_BUF_SAMPLES; ++k) {
        uint32_t ring_idx = (expected_start + k) % DAQ_BURST_BUF_SAMPLES;
        /* Keep values inside [100..3999] so clamp is not accidentally triggered */
        s_burst_dma[ring_idx] = (uint16_t)(100U + (k % 3800U));
    }

    /* Advance state machine: PRETRIG -> ARMED -> POSTTRIG -> READOUT */
    daq_acq_on_burst_pretrig_ready(&ctx);
    EXPECT_EQ_U32(ctx.state, DAQ_STATE_BURST_ARMED, "state == BURST_ARMED");

    EXPECT_TRUE(daq_acq_on_burst_trigger(&ctx, trig_dma_pos, DAQ_TRIG_SRC_COMP1), "trigger accepted");
    EXPECT_EQ_U32(ctx.state, DAQ_STATE_BURST_POSTTRIG, "state == BURST_POSTTRIG");
    EXPECT_EQ_U32(ctx.burst_start_idx, expected_start, "wrap-around burst_start_idx == 39634");

    daq_acq_on_burst_posttrig_complete(&ctx);
    EXPECT_EQ_U32(ctx.state, DAQ_STATE_BURST_READOUT, "state == BURST_READOUT");

    /* Drain all 48,000 samples across 94 chunks (93 * 512 + 384 = 48000) */
    uint32_t total_samples = 0U;
    uint32_t chunk_count   = 0U;
    size_t   frame_len     = 0U;

    while (daq_acq_poll_next_frame(&ctx, s_wire_buf, sizeof(s_wire_buf), &frame_len)) {
        daq_frame_header_t hdr;
        const uint8_t *samples_ptr = NULL;
        EXPECT_EQ_U32((uint32_t)daq_frame_validate(s_wire_buf, frame_len, &hdr, &samples_ptr),
                      (uint32_t)DAQ_PROTO_OK, "burst chunk valid CRC");
        EXPECT_EQ_U32(hdr.mode, DAQ_MODE_BURST, "mode BURST");
        EXPECT_EQ_U32(hdr.sample_rate_hz, DAQ_BURST_RATE_HZ, "rate 4 MSPS");
        EXPECT_EQ_U32(hdr.trig_idx, pretrig, "trig_idx == 9600");
        EXPECT_EQ_U32(hdr.flags, DAQ_FLAG_TRIG, "TRIG flag set");
        EXPECT_EQ_U32(hdr.seq, chunk_count, "monotonic seq");

        for (uint16_t i = 0U; i < hdr.n_samples; ++i) {
            uint16_t got = (uint16_t)((uint16_t)samples_ptr[2U * i] |
                                      ((uint16_t)samples_ptr[2U * i + 1U] << 8));
            uint16_t exp = (uint16_t)(100U + ((total_samples + i) % 3800U));
            EXPECT_EQ_U32(got, exp, "chronological sample across wrap-around matches");
        }

        total_samples += hdr.n_samples;
        chunk_count++;
    }

    EXPECT_EQ_U32(total_samples, DAQ_BURST_BUF_SAMPLES, "extracted all 48,000 samples");
    EXPECT_EQ_U32(chunk_count, 94U, "94 chunks (93*512 + 384)");
    EXPECT_EQ_U32(ctx.state, DAQ_STATE_IDLE, "returned to IDLE after readout");
    EXPECT_EQ_U32(ctx.bursts_completed, 1U, "bursts_completed == 1");
    return 0;
}

/* 7. Verify SPI Master DMA link handshake (DATA_READY -> ESP32_READY -> CS -> DMA -> ISR) */
typedef struct {
    bool     cs_asserted;
    bool     dr_asserted;
    uint32_t ready_polls_until_high;
    uint32_t dma_start_count;
    size_t   last_dma_len;
    bool     fail_next_dma;
} mock_spi_hw_t;

static void mock_set_cs(void *user, bool asserted) {
    ((mock_spi_hw_t *)user)->cs_asserted = asserted;
}

static void mock_set_dr(void *user, bool asserted) {
    ((mock_spi_hw_t *)user)->dr_asserted = asserted;
}

static bool mock_is_ready(void *user) {
    mock_spi_hw_t *m = (mock_spi_hw_t *)user;
    if (m->ready_polls_until_high > 0U) {
        m->ready_polls_until_high--;
        return false;
    }
    return true;
}

static bool mock_start_dma(void *user, const uint8_t *buf, size_t len) {
    (void)buf;
    mock_spi_hw_t *m = (mock_spi_hw_t *)user;
    if (m->fail_next_dma) {
        return false;
    }
    m->dma_start_count++;
    m->last_dma_len = len;
    return true;
}

static int test_spi_link_handshake_and_dma(void) {
    mock_spi_hw_t hw;
    memset(&hw, 0, sizeof(hw));
    hw.ready_polls_until_high = 3U;

    spi_link_hw_ops_t ops = {
        .set_cs         = mock_set_cs,
        .set_data_ready = mock_set_dr,
        .is_slave_ready = mock_is_ready,
        .start_dma_tx   = mock_start_dma,
        .user           = &hw
    };

    spi_link_t link;
    EXPECT_TRUE(spi_link_init(&link, &ops), "spi_link_init ok");
    EXPECT_TRUE(!hw.cs_asserted && !hw.dr_asserted, "idle lines deasserted");

    /* Send a valid 34-byte frame */
    spi_link_status_t st = spi_link_send_frame(&link, s_wire_buf, 34U);
    EXPECT_EQ_U32((uint32_t)st, (uint32_t)SPI_LINK_OK, "send_frame OK");
    EXPECT_TRUE(spi_link_is_busy(&link), "link busy during DMA");
    EXPECT_TRUE(hw.cs_asserted && hw.dr_asserted, "CS and DATA_READY asserted during DMA");
    EXPECT_EQ_U32(hw.dma_start_count, 1U, "DMA started once");
    EXPECT_EQ_U32((uint32_t)hw.last_dma_len, 34U, "DMA length 34");

    /* Second send while busy must return BUSY */
    st = spi_link_send_frame(&link, s_wire_buf, 34U);
    EXPECT_EQ_U32((uint32_t)st, (uint32_t)SPI_LINK_ERR_BUSY, "rejects concurrent send");

    /* Simulate DMA TX complete ISR */
    spi_link_on_dma_tx_complete(&link);
    EXPECT_TRUE(!spi_link_is_busy(&link), "idle after DMA complete");
    EXPECT_TRUE(!hw.cs_asserted && !hw.dr_asserted, "CS and DATA_READY deasserted after ISR");
    EXPECT_EQ_U32(link.tx_frames_ok, 1U, "tx_frames_ok == 1");
    EXPECT_EQ_U32(link.tx_bytes_ok, 34U, "tx_bytes_ok == 34");

    /* Simulate slave timeout */
    hw.ready_polls_until_high = 100000U;
    link.ready_timeout_polls  = 10U;
    st = spi_link_send_frame(&link, s_wire_buf, 34U);
    EXPECT_EQ_U32((uint32_t)st, (uint32_t)SPI_LINK_ERR_SLAVE_TMO, "slave timeout detected");
    EXPECT_TRUE(!hw.cs_asserted && !hw.dr_asserted, "lines cleaned up on timeout");
    EXPECT_EQ_U32(link.slave_timeouts, 1U, "slave_timeouts == 1");

    return 0;
}

int main(void) {
    printf("=== STM32G474 HV Probe DAQ Firmware Unit Tests ===\n");
    RUN_TEST(test_header_layout_and_size);
    RUN_TEST(test_crc32_vectors);
    RUN_TEST(test_frame_serialize_and_exact_wire_bytes);
    RUN_TEST(test_range_gpio_decoder);
    RUN_TEST(test_stream_mode_ping_pong_chunking);
    RUN_TEST(test_burst_ring_wraparound_pretrigger);
    RUN_TEST(test_spi_link_handshake_and_dma);

    printf("Summary: %d/%d tests passed.\n", g_tests_run - g_tests_failed, g_tests_run);
    return (g_tests_failed == 0) ? 0 : 1;
}
