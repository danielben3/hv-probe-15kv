#ifndef WIFI_TX_H
#define WIFI_TX_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "daq_proto.h"

#ifdef ESP_PLATFORM
#include "esp_err.h"
#endif

/* Control command types supported by TCP JSON server on port 5050 */
typedef enum {
    DAQ_CTRL_INVALID = 0,
    DAQ_CTRL_ARM,
    DAQ_CTRL_DISARM,
    DAQ_CTRL_SET_MODE,
    DAQ_CTRL_SET_RATE,
    DAQ_CTRL_SET_TRIG_MV,
    DAQ_CTRL_STATUS
} daq_ctrl_cmd_type_t;

typedef struct {
    daq_ctrl_cmd_type_t type;
    uint8_t  mode;        /* 0=STREAM, 1=BURST (valid for SET_MODE) */
    uint32_t rate_hz;     /* 1000..4000000 Hz (valid for SET_RATE) */
    uint16_t trig_mv;     /* 0..3300 mV (valid for SET_TRIG_MV) */
    char     error[64];   /* Populated when parsing fails */
} daq_ctrl_cmd_t;

/* Limits for control parameters */
#define DAQ_RATE_MIN_HZ     1000u
#define DAQ_RATE_MAX_HZ     4000000u
#define DAQ_TRIG_MAX_MV     3300u

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Parse a JSON control request string into daq_ctrl_cmd_t.
 * Supported commands:
 *   {"cmd": "arm"}
 *   {"cmd": "disarm"}
 *   {"cmd": "set_mode", "mode": "stream"|"burst"|0|1}
 *   {"cmd": "set_rate", "rate_hz": 100000}
 *   {"cmd": "set_trig_mv", "trig_mv": 1500}
 *   {"cmd": "status"}
 *
 * Returns true on valid command, false on malformed JSON or invalid parameters.
 */
bool daq_parse_ctrl_json(const char *json_str, daq_ctrl_cmd_t *out_cmd);

/**
 * Format a parsed control command as a compact ASCII line for STM32 UART forwarding.
 * Returns number of bytes written (excluding NUL), or 0 if command is local-only (status).
 */
size_t daq_format_stm32_cmd(const daq_ctrl_cmd_t *cmd, char *out_buf, size_t out_cap);

#ifdef __cplusplus
}
#endif

#ifdef ESP_PLATFORM

/**
 * Initialize WiFi in STA mode with automatic fallback to SoftAP (HV-PROBE-15KV-AP).
 */
esp_err_t wifi_manager_init(void);

/**
 * Core 0 FreeRTOS task: dequeues CRC-validated frames from SPI RX and routes:
 *   - DAQ_MODE_STREAM -> UDP port 5051 (low-latency live stream)
 *   - DAQ_MODE_BURST  -> TCP port 5052 (reliable burst upload)
 */
void wifi_tx_task(void *arg);

/**
 * Core 0 FreeRTOS task: TCP JSON control server on port 5050.
 * Accepts arm/disarm, set_mode, set_rate, set_trig_mv, status; forwards
 * acquisition control commands to STM32G474 over UART1.
 */
void wifi_ctrl_server_task(void *arg);

/**
 * Update target PC IPv4 address for UDP stream and TCP burst upload.
 */
void wifi_tx_set_peer_ip(uint32_t ipv4_net_order);

#endif /* ESP_PLATFORM */

#endif /* WIFI_TX_H */
