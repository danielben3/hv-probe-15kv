#include "daq_proto.h"

/*
 * 16-entry nibble lookup table for IEEE 802.3 CRC32 (reflected poly 0xEDB88320).
 * Compact (64 bytes Flash) and 4x faster than bit-by-bit on Cortex-M4.
 */
static const uint32_t s_crc32_nibble_lut[16] = {
    0x00000000UL, 0x1DB71064UL, 0x3B6E20C8UL, 0x26D930ACUL,
    0x76DC4190UL, 0x6B6B51F4UL, 0x4DB26158UL, 0x5005713CUL,
    0xEDB88320UL, 0xF00F9344UL, 0xD6D6A3E8UL, 0xCB61B38CUL,
    0x9B64C2B0UL, 0x86D3D2D4UL, 0xA00AE278UL, 0xBDBDF21CUL
};

static void put_le16(uint8_t *dst, uint16_t val) {
    dst[0] = (uint8_t)(val & 0xFFU);
    dst[1] = (uint8_t)((val >> 8) & 0xFFU);
}

static void put_le32(uint8_t *dst, uint32_t val) {
    dst[0] = (uint8_t)(val & 0xFFUL);
    dst[1] = (uint8_t)((val >> 8) & 0xFFUL);
    dst[2] = (uint8_t)((val >> 16) & 0xFFUL);
    dst[3] = (uint8_t)((val >> 24) & 0xFFUL);
}

static uint16_t get_le16(const uint8_t *src) {
    return (uint16_t)((uint16_t)src[0] | ((uint16_t)src[1] << 8));
}

static uint32_t get_le32(const uint8_t *src) {
    return ((uint32_t)src[0]) |
           ((uint32_t)src[1] << 8) |
           ((uint32_t)src[2] << 16) |
           ((uint32_t)src[3] << 24);
}

uint32_t daq_crc32_update(uint32_t crc, const uint8_t *data, size_t len) {
    uint32_t c = crc ^ 0xFFFFFFFFUL;
    if (data == NULL) {
        return crc;
    }
    for (size_t i = 0; i < len; ++i) {
        c ^= (uint32_t)data[i];
        c = (c >> 4) ^ s_crc32_nibble_lut[c & 0x0FUL];
        c = (c >> 4) ^ s_crc32_nibble_lut[c & 0x0FUL];
    }
    return c ^ 0xFFFFFFFFUL;
}

uint32_t daq_crc32(const uint8_t *data, size_t len) {
    return daq_crc32_update(0UL, data, len);
}

size_t daq_frame_size(uint16_t n_samples) {
    return (size_t)DAQ_HEADER_SIZE + ((size_t)n_samples * 2U) + (size_t)DAQ_CRC_SIZE;
}

daq_proto_status_t daq_frame_serialize(
    const daq_frame_header_t *hdr,
    const uint16_t *samples,
    uint8_t *out_buf,
    size_t out_cap,
    size_t *out_len
) {
    if (hdr == NULL || out_buf == NULL) {
        return DAQ_PROTO_ERR_NULL;
    }
    if (hdr->n_samples > 0U && samples == NULL) {
        return DAQ_PROTO_ERR_NULL;
    }
    if (hdr->mode != (uint8_t)DAQ_MODE_STREAM && hdr->mode != (uint8_t)DAQ_MODE_BURST) {
        return DAQ_PROTO_ERR_BAD_MODE;
    }
    if (hdr->range_code > (uint8_t)DAQ_RANGE_10000_BIP) {
        return DAQ_PROTO_ERR_BAD_RANGE;
    }

    const size_t total_len = daq_frame_size(hdr->n_samples);
    if (out_cap < total_len) {
        return DAQ_PROTO_ERR_BUF_TOO_SMALL;
    }

    /* Serialize 24-byte header in explicit little-endian wire order */
    put_le16(&out_buf[0],  DAQ_PROTO_MAGIC);
    out_buf[2] = DAQ_PROTO_VERSION;
    out_buf[3] = hdr->mode;
    out_buf[4] = hdr->range_code;
    out_buf[5] = hdr->flags;
    put_le16(&out_buf[6],  hdr->vbat_mv);
    put_le32(&out_buf[8],  hdr->seq);
    put_le32(&out_buf[12], hdr->sample_rate_hz);
    put_le32(&out_buf[16], hdr->trig_idx);
    put_le16(&out_buf[20], hdr->n_samples);
    put_le16(&out_buf[22], 0U); /* reserved = 0 */

    /* Serialize uint16_t payload samples in little-endian */
    size_t offset = DAQ_HEADER_SIZE;
    for (uint16_t i = 0; i < hdr->n_samples; ++i) {
        put_le16(&out_buf[offset], samples[i]);
        offset += 2U;
    }

    /* Compute IEEE CRC32 over header + samples and append */
    const uint32_t crc = daq_crc32(out_buf, offset);
    put_le32(&out_buf[offset], crc);
    offset += DAQ_CRC_SIZE;

    if (out_len != NULL) {
        *out_len = offset;
    }
    return DAQ_PROTO_OK;
}

daq_proto_status_t daq_frame_validate(
    const uint8_t *frame,
    size_t frame_len,
    daq_frame_header_t *out_hdr,
    const uint8_t **out_samples_ptr
) {
    if (frame == NULL) {
        return DAQ_PROTO_ERR_NULL;
    }
    if (frame_len < (size_t)(DAQ_HEADER_SIZE + DAQ_CRC_SIZE)) {
        return DAQ_PROTO_ERR_BAD_LENGTH;
    }

    daq_frame_header_t hdr;
    hdr.magic          = get_le16(&frame[0]);
    hdr.version        = frame[2];
    hdr.mode           = frame[3];
    hdr.range_code     = frame[4];
    hdr.flags          = frame[5];
    hdr.vbat_mv        = get_le16(&frame[6]);
    hdr.seq            = get_le32(&frame[8]);
    hdr.sample_rate_hz = get_le32(&frame[12]);
    hdr.trig_idx       = get_le32(&frame[16]);
    hdr.n_samples      = get_le16(&frame[20]);
    hdr.reserved       = get_le16(&frame[22]);

    if (hdr.magic != DAQ_PROTO_MAGIC) {
        return DAQ_PROTO_ERR_BAD_MAGIC;
    }
    if (hdr.version != DAQ_PROTO_VERSION) {
        return DAQ_PROTO_ERR_BAD_VERSION;
    }
    if (hdr.mode != (uint8_t)DAQ_MODE_STREAM && hdr.mode != (uint8_t)DAQ_MODE_BURST) {
        return DAQ_PROTO_ERR_BAD_MODE;
    }
    if (hdr.range_code > (uint8_t)DAQ_RANGE_10000_BIP) {
        return DAQ_PROTO_ERR_BAD_RANGE;
    }

    const size_t expected_len = daq_frame_size(hdr.n_samples);
    if (frame_len != expected_len) {
        return DAQ_PROTO_ERR_BAD_LENGTH;
    }

    const size_t crc_offset = frame_len - DAQ_CRC_SIZE;
    const uint32_t rx_crc = get_le32(&frame[crc_offset]);
    const uint32_t calc_crc = daq_crc32(frame, crc_offset);
    if (rx_crc != calc_crc) {
        return DAQ_PROTO_ERR_BAD_CRC;
    }

    if (out_hdr != NULL) {
        *out_hdr = hdr;
    }
    if (out_samples_ptr != NULL) {
        *out_samples_ptr = &frame[DAQ_HEADER_SIZE];
    }
    return DAQ_PROTO_OK;
}

daq_range_code_t daq_decode_range_gpio(uint8_t gpio_b0, uint8_t gpio_b1) {
    const uint8_t code = (uint8_t)(((gpio_b1 ? 1U : 0U) << 1) | (gpio_b0 ? 1U : 0U));
    switch (code) {
        case 0U: return DAQ_RANGE_1000;
        case 1U: return DAQ_RANGE_5000_UNI;
        case 2U: return DAQ_RANGE_10000_BIP;
        default: return DAQ_RANGE_INVALID;
    }
}

uint32_t daq_range_attenuation(daq_range_code_t range_code) {
    switch (range_code) {
        case DAQ_RANGE_1000:      return 1000U;
        case DAQ_RANGE_5000_UNI:  return 5000U;
        case DAQ_RANGE_10000_BIP: return 10000U;
        default:                  return 0U;
    }
}
