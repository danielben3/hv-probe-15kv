#ifndef DAQ_PROTO_H
#define DAQ_PROTO_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Wire protocol constants (must match stm32_fw/include/daq_proto.h & pc_receiver/protocol.py) */
#define DAQ_PROTO_MAGIC             0xAA55u
#define DAQ_PROTO_VERSION           1u
#define DAQ_HEADER_SIZE             24u
#define DAQ_CRC_SIZE                4u
#define DAQ_MAX_SAMPLES_PER_FRAME   1024u
#define DAQ_DEFAULT_STREAM_SAMPLES  512u
#define DAQ_MAX_FRAME_BYTES         (DAQ_HEADER_SIZE + (DAQ_MAX_SAMPLES_PER_FRAME * 2u) + DAQ_CRC_SIZE)
#define DAQ_DMA_BUF_BYTES           2080u /* 4-byte aligned >= DAQ_MAX_FRAME_BYTES (2076) */

/* IEEE 802.3 reflected CRC32 polynomial */
#define DAQ_CRC32_POLY              0xEDB88320u

/* Network transport ports */
#define DAQ_PORT_CTRL_TCP           5050u
#define DAQ_PORT_STREAM_UDP         5051u
#define DAQ_PORT_BURST_TCP          5052u

/* Acquisition modes */
typedef enum {
    DAQ_MODE_STREAM = 0u,
    DAQ_MODE_BURST  = 1u
} daq_mode_t;

/* Divider attenuation range codes (decoded from 2-bit range switch on STM32) */
typedef enum {
    DAQ_RANGE_1000      = 0u, /* 1:1000 scope pass-through */
    DAQ_RANGE_5000_UNI  = 1u, /* 1:5000 unipolar (0..+15 kV) */
    DAQ_RANGE_10000_BIP = 2u  /* 1:10000 bipolar (-15..+15 kV) */
} daq_range_code_t;

/* Status flag bits */
typedef enum {
    DAQ_FLAG_NONE    = 0u,
    DAQ_FLAG_TRIG    = (1u << 0), /* b0: hardware/optical trigger occurred */
    DAQ_FLAG_CLAMP   = (1u << 1), /* b1: AFE overvoltage clamp active */
    DAQ_FLAG_LOW_BAT = (1u << 2)  /* b2: battery voltage below threshold */
} daq_flags_t;

/* Frame validation status codes */
typedef enum {
    DAQ_OK = 0,
    DAQ_ERR_NULL_PTR = -1,
    DAQ_ERR_TOO_SHORT = -2,
    DAQ_ERR_BAD_MAGIC = -3,
    DAQ_ERR_BAD_VERSION = -4,
    DAQ_ERR_BAD_MODE = -5,
    DAQ_ERR_BAD_RANGE = -6,
    DAQ_ERR_TOO_MANY_SAMPLES = -7,
    DAQ_ERR_LENGTH_MISMATCH = -8,
    DAQ_ERR_BAD_CRC = -9
} daq_status_t;

/**
 * Exact 24-byte packed little-endian DAQ frame header.
 * Python struct equivalent: "<HBBBBHIIIHH"
 *
 * Wire frame layout:
 *   [0..23]                       daq_frame_header_t (24 bytes)
 *   [24 .. 24 + 2*n_samples - 1]  uint16_t samples[n_samples] (little-endian)
 *   [24 + 2*n_samples .. +3]      uint32_t crc32 (IEEE 802.3 over header + samples)
 */
#if defined(_MSC_VER)
#pragma pack(push, 1)
#endif
typedef struct
#if defined(__GNUC__) || defined(__clang__)
    __attribute__((packed))
#endif
{
    uint16_t magic;          /* offset 0:  0xAA55 */
    uint8_t  version;        /* offset 2:  1 */
    uint8_t  mode;           /* offset 3:  0=STREAM, 1=BURST */
    uint8_t  range_code;     /* offset 4:  0=1000, 1=5000_UNI, 2=10000_BIP */
    uint8_t  flags;          /* offset 5:  b0=trig, b1=clamp, b2=low_bat */
    uint16_t vbat_mv;        /* offset 6:  battery voltage in mV */
    uint32_t seq;            /* offset 8:  monotonic frame sequence counter */
    uint32_t sample_rate_hz; /* offset 12: ADC sample rate in Hz */
    uint32_t trig_idx;       /* offset 16: trigger index within burst */
    uint16_t n_samples;      /* offset 20: number of u16 samples in payload */
    uint16_t reserved;       /* offset 22: 0 */
} daq_frame_header_t;
#if defined(_MSC_VER)
#pragma pack(pop)
#endif

#if defined(__cplusplus)
static_assert(sizeof(daq_frame_header_t) == DAQ_HEADER_SIZE,
              "daq_frame_header_t must be exactly 24 bytes");
#elif defined(__STDC_VERSION__) && (__STDC_VERSION__ >= 201112L)
_Static_assert(sizeof(daq_frame_header_t) == DAQ_HEADER_SIZE,
               "daq_frame_header_t must be exactly 24 bytes");
#endif

/* Compute total wire length of a frame with n_samples 16-bit samples */
static inline size_t daq_frame_total_size(uint16_t n_samples) {
    return (size_t)DAQ_HEADER_SIZE + ((size_t)n_samples * sizeof(uint16_t)) + (size_t)DAQ_CRC_SIZE;
}

/* Compute standard IEEE 802.3 CRC32 (reflected polynomial 0xEDB88320) */
static inline uint32_t daq_crc32_ieee(const uint8_t *data, size_t len) {
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint32_t)data[i];
        for (int bit = 0; bit < 8; ++bit) {
            if (crc & 1u) {
                crc = (crc >> 1) ^ DAQ_CRC32_POLY;
            } else {
                crc >>= 1;
            }
        }
    }
    return ~crc;
}

/* Little-endian u32 read/write helpers */
static inline uint32_t daq_read_u32_le(const uint8_t *p) {
    return ((uint32_t)p[0]) |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static inline void daq_write_u32_le(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

/**
 * Validate a raw DAQ wire frame (header fields + length + trailing IEEE CRC32).
 * Note: buf_len may be >= total_size (e.g. fixed-size SPI DMA transfer); the
 * exact frame length is derived from hdr.n_samples and checked against buf_len.
 */
static inline daq_status_t daq_frame_validate(const uint8_t *buf,
                                              size_t buf_len,
                                              daq_frame_header_t *out_hdr,
                                              size_t *out_frame_len) {
    if (buf == NULL) {
        return DAQ_ERR_NULL_PTR;
    }
    if (buf_len < (DAQ_HEADER_SIZE + DAQ_CRC_SIZE)) {
        return DAQ_ERR_TOO_SHORT;
    }

    daq_frame_header_t hdr;
    memcpy(&hdr, buf, DAQ_HEADER_SIZE);

    if (hdr.magic != DAQ_PROTO_MAGIC) {
        return DAQ_ERR_BAD_MAGIC;
    }
    if (hdr.version != DAQ_PROTO_VERSION) {
        return DAQ_ERR_BAD_VERSION;
    }
    if (hdr.mode > DAQ_MODE_BURST) {
        return DAQ_ERR_BAD_MODE;
    }
    if (hdr.range_code > DAQ_RANGE_10000_BIP) {
        return DAQ_ERR_BAD_RANGE;
    }
    if (hdr.n_samples > DAQ_MAX_SAMPLES_PER_FRAME) {
        return DAQ_ERR_TOO_MANY_SAMPLES;
    }

    const size_t expected_len = daq_frame_total_size(hdr.n_samples);
    if (buf_len < expected_len) {
        return DAQ_ERR_LENGTH_MISMATCH;
    }

    const size_t crc_offset = expected_len - DAQ_CRC_SIZE;
    const uint32_t expected_crc = daq_crc32_ieee(buf, crc_offset);
    const uint32_t wire_crc = daq_read_u32_le(buf + crc_offset);
    if (expected_crc != wire_crc) {
        return DAQ_ERR_BAD_CRC;
    }

    if (out_hdr != NULL) {
        *out_hdr = hdr;
    }
    if (out_frame_len != NULL) {
        *out_frame_len = expected_len;
    }
    return DAQ_OK;
}

/**
 * Serialize a DAQ frame (header + samples + CRC32) into out_buf.
 * Returns total bytes written, or 0 on error.
 */
static inline size_t daq_frame_build(uint8_t *out_buf,
                                     size_t out_cap,
                                     const daq_frame_header_t *hdr_in,
                                     const uint16_t *samples) {
    if (out_buf == NULL || hdr_in == NULL) {
        return 0u;
    }
    if (hdr_in->n_samples > DAQ_MAX_SAMPLES_PER_FRAME) {
        return 0u;
    }
    if (hdr_in->n_samples > 0u && samples == NULL) {
        return 0u;
    }

    const size_t total = daq_frame_total_size(hdr_in->n_samples);
    if (out_cap < total) {
        return 0u;
    }

    daq_frame_header_t hdr = *hdr_in;
    hdr.magic = DAQ_PROTO_MAGIC;
    hdr.version = DAQ_PROTO_VERSION;
    hdr.reserved = 0u;

    memcpy(out_buf, &hdr, DAQ_HEADER_SIZE);
    if (hdr.n_samples > 0u) {
        memcpy(out_buf + DAQ_HEADER_SIZE, samples, (size_t)hdr.n_samples * sizeof(uint16_t));
    }

    const size_t crc_offset = total - DAQ_CRC_SIZE;
    const uint32_t crc = daq_crc32_ieee(out_buf, crc_offset);
    daq_write_u32_le(out_buf + crc_offset, crc);
    return total;
}

#ifdef __cplusplus
}
#endif

#endif /* DAQ_PROTO_H */
