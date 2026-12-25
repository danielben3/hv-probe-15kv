#ifndef SPI_SLAVE_RX_H
#define SPI_SLAVE_RX_H

#include <stddef.h>
#include <stdint.h>

#include "daq_proto.h"

#ifdef ESP_PLATFORM
#include "driver/gpio.h"
#include "driver/spi_slave.h"
#include "driver/uart.h"
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#endif

/* ESP32-S3 SPI2 (FSPI) IOMUX pins for reliable 20-40 MHz SPI Slave DMA */
#define DAQ_SPI_HOST            SPI2_HOST
#define DAQ_PIN_SPI_MOSI        GPIO_NUM_11
#define DAQ_PIN_SPI_MISO        GPIO_NUM_13
#define DAQ_PIN_SPI_SCLK        GPIO_NUM_12
#define DAQ_PIN_SPI_CS          GPIO_NUM_10
#define DAQ_PIN_DATA_READY      GPIO_NUM_9  /* Active-high interrupt from STM32G474 */

/* Dedicated UART control channel to STM32G474 (arm/disarm/set_mode/set_rate/set_trig_mv) */
#define DAQ_CTRL_UART_NUM       UART_NUM_1
#define DAQ_CTRL_UART_TX_PIN    GPIO_NUM_17
#define DAQ_CTRL_UART_RX_PIN    GPIO_NUM_18
#define DAQ_CTRL_UART_BAUD      115200

/* Pre-allocated DMA frame buffer pool depth (zero-copy between Core 1 RX and Core 0 TX) */
#define DAQ_RX_POOL_SIZE        16u

/* One received, CRC-validated DAQ frame */
typedef struct {
    daq_frame_header_t hdr;
    size_t frame_len;
    uint8_t *raw; /* Points into DMA-aligned buffer pool */
} daq_rx_frame_t;

/* Thread-safe telemetry snapshot updated by SPI RX task */
typedef struct {
    uint32_t frames_rx_ok;
    uint32_t frames_bad_magic;
    uint32_t frames_bad_crc;
    uint32_t frames_bad_other;
    uint32_t frames_dropped_full;
    uint32_t last_seq;
    uint32_t last_sample_rate_hz;
    uint32_t last_rx_ms;
    uint16_t last_vbat_mv;
    uint8_t  last_mode;
    uint8_t  last_range_code;
    uint8_t  last_flags;
    uint8_t  armed;
} daq_rx_stats_t;

#ifdef ESP_PLATFORM

/**
 * Initialize SPI2 Slave DMA receiver, DATA_READY GPIO interrupt, UART control link,
 * and pre-allocated DMA frame buffer pool + FreeRTOS queues.
 */
esp_err_t spi_slave_rx_init(void);

/**
 * Core 1 FreeRTOS task entry: waits on DATA_READY ISR semaphore, executes SPI Slave DMA
 * transactions, validates MAGIC + IEEE CRC32, and pushes valid frames to the TX queue.
 */
void spi_slave_rx_task(void *arg);

/**
 * Dequeue a validated frame for WiFi transmission (called by Core 0 wifi_tx_task).
 * Caller MUST call spi_slave_rx_release_frame() once transmission finishes.
 */
bool spi_slave_rx_dequeue_frame(daq_rx_frame_t *out_frame, TickType_t timeout_ticks);

/**
 * Return a frame's DMA buffer back to the free pool.
 */
void spi_slave_rx_release_frame(const daq_rx_frame_t *frame);

/**
 * Forward a control command string (newline-terminated) to the STM32G474 over UART1
 * (and stage status in the SPI MISO response buffer if needed).
 */
esp_err_t stm32_ctrl_forward(const char *cmd_line);

/**
 * Update cached armed state (set by control server / battery watchdog).
 */
void spi_slave_rx_set_armed(bool armed);

/**
 * Copy a consistent snapshot of SPI RX and probe telemetry counters.
 */
void spi_slave_rx_get_stats(daq_rx_stats_t *out_stats);

#endif /* ESP_PLATFORM */

#endif /* SPI_SLAVE_RX_H */
