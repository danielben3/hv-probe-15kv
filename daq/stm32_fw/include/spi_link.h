#ifndef SPI_LINK_H
#define SPI_LINK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* SPI1 Master link parameters (APB2 = 170 MHz: /8 = 21.25 MHz, /4 = 42.5 MHz) */
#define SPI_LINK_DEFAULT_CLOCK_HZ     21250000UL
#define SPI_LINK_MAX_CLOCK_HZ         40000000UL
#define SPI_LINK_READY_TIMEOUT_POLLS  50000UL

typedef enum {
    SPI_LINK_IDLE = 0,
    SPI_LINK_WAIT_SLAVE_READY,
    SPI_LINK_DMA_BUSY,
    SPI_LINK_ERROR
} spi_link_state_t;

typedef enum {
    SPI_LINK_OK              = 0,
    SPI_LINK_ERR_NULL        = -1,
    SPI_LINK_ERR_BUSY        = -2,
    SPI_LINK_ERR_LEN         = -3,
    SPI_LINK_ERR_SLAVE_TMO   = -4,
    SPI_LINK_ERR_DMA_START   = -5
} spi_link_status_t;

/* Hardware abstraction callbacks (wired to STM32 HAL/LL in main.c or mocked in host tests) */
typedef struct {
    void (*set_cs)(void *user, bool asserted);         /* true = CS low (active), false = CS high */
    void (*set_data_ready)(void *user, bool asserted); /* true = DATA_READY high -> triggers ESP32 ISR */
    bool (*is_slave_ready)(void *user);                /* optional ESP32_READY pin (NULL = always ready) */
    bool (*start_dma_tx)(void *user, const uint8_t *buf, size_t len);
    void *user;
} spi_link_hw_ops_t;

typedef struct {
    spi_link_hw_ops_t hw;
    volatile spi_link_state_t state;
    uint32_t ready_timeout_polls;
    uint32_t tx_frames_ok;
    uint32_t tx_bytes_ok;
    uint32_t tx_errors;
    uint32_t slave_timeouts;
    size_t   active_tx_len;
} spi_link_t;

/* Initialize SPI master link and place CS/DATA_READY in idle state */
bool spi_link_init(spi_link_t *link, const spi_link_hw_ops_t *hw_ops);

/*
 * Initiate non-blocking DMA transmission of a framed packet to ESP32-S3:
 *   1. Assert DATA_READY high to wake ESP32-S3 SPI slave DMA RX task.
 *   2. Wait for ESP32_READY (if connected) up to ready_timeout_polls.
 *   3. Assert CS low and start SPI Master DMA TX.
 */
spi_link_status_t spi_link_send_frame(spi_link_t *link, const uint8_t *frame, size_t len);

/* Returns true if DMA transfer is currently in progress */
bool spi_link_is_busy(const spi_link_t *link);

/* ISR callbacks invoked from HAL_SPI_TxCpltCallback / HAL_SPI_ErrorCallback */
void spi_link_on_dma_tx_complete(spi_link_t *link);
void spi_link_on_dma_error(spi_link_t *link);

#ifdef __cplusplus
}
#endif

#endif /* SPI_LINK_H */
