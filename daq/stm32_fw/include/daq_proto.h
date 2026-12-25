#ifndef DAQ_PROTO_H
#define DAQ_PROTO_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Wire protocol constants (must match ESP32-S3 and PC receiver byte-for-byte) */
#define DAQ_PROTO_MAGIC          0xAA55U
#define DAQ_PROTO_VERSION        1U
#define DAQ_HEADER_SIZE          24U
#define DAQ_CRC_SIZE             4U
#define DAQ_MAX_CHUNK_SAMPLES    512U
#define DAQ_MAX_FRAME_BYTES      (DAQ_HEADER_SIZE + (DAQ_MAX_CHUNK_SAMPLES * 2U) + DAQ_CRC_SIZE)
#define DAQ_CRC32_POLY           0xEDB88320UL
#define DAQ_TRIG_IDX_NONE        0xFFFFFFFFUL

/* Acquisition mode (wire field: mode, u8) */
typedef enum {
    DAQ_MODE_STREAM = 0U,
    DAQ_MODE_BURST  = 1U
} daq_mode_t;

/* Attenuation range code (wire field: range_code, u8) */
typedef enum {
    DAQ_RANGE_1000      = 0U,   /* 1:1000 scope pass-through */
    DAQ_RANGE_5000_UNI  = 1U,   /* 1:5000 unipolar (0..15 kV -> 0..3.0 V) */
    DAQ_RANGE_10000_BIP = 2U,   /* 1:10000 bipolar (-15..+15 kV -> 0.15..3.15 V) */
    DAQ_RANGE_INVALID   = 0xFFU
} daq_range_code_t;

/* Status flags bitmask (wire field: flags, u8) */
typedef enum {
    DAQ_FLAG_NONE    = 0x00U,
    DAQ_FLAG_TRIG    = (1U << 0), /* b0: trigger event captured */
    DAQ_FLAG_CLAMP   = (1U << 1), /* b1: AFE input clamp / ADC rail saturation */
    DAQ_FLAG_LOW_BAT = (1U << 2)  /* b2: battery voltage below warning threshold */
} daq_flags_t;

/* Protocol API return codes */
typedef enum {
    DAQ_PROTO_OK                = 0,
    DAQ_PROTO_ERR_NULL          = -1,
    DAQ_PROTO_ERR_BUF_TOO_SMALL = -2,
    DAQ_PROTO_ERR_BAD_MAGIC     = -3,
    DAQ_PROTO_ERR_BAD_VERSION   = -4,
    DAQ_PROTO_ERR_BAD_MODE      = -5,
    DAQ_PROTO_ERR_BAD_RANGE     = -6,
    DAQ_PROTO_ERR_BAD_LENGTH    = -7,
    DAQ_PROTO_ERR_BAD_CRC       = -8
} daq_proto_status_t;

/*
 * Exact 24-byte packed little-endian frame header.
 * Python struct equivalent: "<HBBBBHIIIHH"
 *
 * Offset  Size  Field
 * 0       2     magic          (0xAA55)
 * 2       1     version        (1)
 * 3       1     mode           (0=STREAM, 1=BURST)
 * 4       1     range_code     (0=1000, 1=5000_UNI, 2=10000_BIP)
 * 5       1     flags          (b0=trig, b1=clamp, b2=low_bat)
 * 6       2     vbat_mv        (battery voltage in millivolts)
 * 8       4     seq            (monotonic frame sequence number)
 * 12      4     sample_rate_hz (ADC sample rate in Hz)
 * 16      4     trig_idx       (trigger sample index; 0xFFFFFFFF if none)
 * 20      2     n_samples      (number of uint16_t ADC samples following header)
 * 22      2     reserved       (0)
 *
 * Followed on wire by:
 *   uint16_t samples[n_samples] (little-endian)
 *   uint32_t crc32              (little-endian IEEE 802.3 CRC32 over header + samples)
 */
#if defined(_MSC_VER)
#pragma pack(push, 1)
typedef struct daq_frame_header {
    uint16_t magic;
    uint8_t  version;
    uint8_t  mode;
    uint8_t  range_code;
    uint8_t  flags;
    uint16_t vbat_mv;
    uint32_t seq;
    uint32_t sample_rate_hz;
    uint32_t trig_idx;
    uint16_t n_samples;
    uint16_t reserved;
} daq_frame_header_t;
#pragma pack(pop)
#else
typedef struct __attribute__((packed)) daq_frame_header {
    uint16_t magic;
    uint8_t  version;
    uint8_t  mode;
    uint8_t  range_code;
    uint8_t  flags;
    uint16_t vbat_mv;
    uint32_t seq;
    uint32_t sample_rate_hz;
    uint32_t trig_idx;
    uint16_t n_samples;
    uint16_t reserved;
} daq_frame_header_t;
#endif

/* Compile-time guarantee that header is exactly 24 bytes */
typedef char daq_header_size_must_be_24[(sizeof(daq_frame_header_t) == DAQ_HEADER_SIZE) ? 1 : -1];

/* IEEE 802.3 CRC32 (reflected polynomial 0xEDB88320, matches zlib.crc32) */
uint32_t daq_crc32_update(uint32_t crc, const uint8_t *data, size_t len);
uint32_t daq_crc32(const uint8_t *data, size_t len);

/* Total wire frame length in bytes for a given sample count */
size_t daq_frame_size(uint16_t n_samples);

/* Serialize header + samples + IEEE CRC32 into out_buf (explicit little-endian) */
daq_proto_status_t daq_frame_serialize(
    const daq_frame_header_t *hdr,
    const uint16_t *samples,
    uint8_t *out_buf,
    size_t out_cap,
    size_t *out_len
);

/* Validate wire frame (magic, version, enums, length, CRC32) and parse header */
daq_proto_status_t daq_frame_validate(
    const uint8_t *frame,
    size_t frame_len,
    daq_frame_header_t *out_hdr,
    const uint8_t **out_samples_ptr
);

/*
 * Decode 2-bit mechanical range switch GPIOs into range_code:
 *   (b1=0, b0=0) -> DAQ_RANGE_1000      (1:1000)
 *   (b1=0, b0=1) -> DAQ_RANGE_5000_UNI  (1:5000 unipolar)
 *   (b1=1, b0=0) -> DAQ_RANGE_10000_BIP (1:10000 bipolar)
 *   (b1=1, b0=1) -> DAQ_RANGE_INVALID
 */
daq_range_code_t daq_decode_range_gpio(uint8_t gpio_b0, uint8_t gpio_b1);

/* Return nominal attenuation ratio (1000, 5000, 10000) or 0 if invalid */
uint32_t daq_range_attenuation(daq_range_code_t range_code);

#ifdef __cplusplus
}
#endif

#endif /* DAQ_PROTO_H */
