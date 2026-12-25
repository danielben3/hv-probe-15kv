#include "spi_link.h"
#include "daq_proto.h"
#include <string.h>

bool spi_link_init(spi_link_t *link, const spi_link_hw_ops_t *hw_ops) {
    if (link == NULL || hw_ops == NULL) {
        return false;
    }
    if (hw_ops->set_cs == NULL || hw_ops->set_data_ready == NULL || hw_ops->start_dma_tx == NULL) {
        return false;
    }

    memset(link, 0, sizeof(*link));
    link->hw                  = *hw_ops;
    link->state               = SPI_LINK_IDLE;
    link->ready_timeout_polls = SPI_LINK_READY_TIMEOUT_POLLS;

    /* Ensure idle bus lines: CS deasserted (high), DATA_READY deasserted (low) */
    link->hw.set_cs(link->hw.user, false);
    link->hw.set_data_ready(link->hw.user, false);
    return true;
}

bool spi_link_is_busy(const spi_link_t *link) {
    if (link == NULL) {
        return false;
    }
    return (link->state == SPI_LINK_DMA_BUSY || link->state == SPI_LINK_WAIT_SLAVE_READY);
}

spi_link_status_t spi_link_send_frame(spi_link_t *link, const uint8_t *frame, size_t len) {
    if (link == NULL || frame == NULL) {
        return SPI_LINK_ERR_NULL;
    }
    if (len < (size_t)(DAQ_HEADER_SIZE + DAQ_CRC_SIZE) || len > (size_t)DAQ_MAX_FRAME_BYTES) {
        return SPI_LINK_ERR_LEN;
    }
    if (spi_link_is_busy(link)) {
        return SPI_LINK_ERR_BUSY;
    }

    /* Step 1: Signal ESP32-S3 that a DMA frame is ready */
    link->state = SPI_LINK_WAIT_SLAVE_READY;
    link->hw.set_data_ready(link->hw.user, true);

    /* Step 2: Handshake with ESP32_READY if wired */
    if (link->hw.is_slave_ready != NULL) {
        uint32_t polls = 0U;
        while (!link->hw.is_slave_ready(link->hw.user)) {
            if (++polls >= link->ready_timeout_polls) {
                link->hw.set_data_ready(link->hw.user, false);
                link->slave_timeouts++;
                link->tx_errors++;
                link->state = SPI_LINK_IDLE;
                return SPI_LINK_ERR_SLAVE_TMO;
            }
        }
    }

    /* Step 3: Assert CS low and launch non-blocking SPI Master DMA TX */
    link->active_tx_len = len;
    link->state = SPI_LINK_DMA_BUSY;
    link->hw.set_cs(link->hw.user, true);

    if (!link->hw.start_dma_tx(link->hw.user, frame, len)) {
        link->hw.set_cs(link->hw.user, false);
        link->hw.set_data_ready(link->hw.user, false);
        link->active_tx_len = 0U;
        link->tx_errors++;
        link->state = SPI_LINK_ERROR;
        return SPI_LINK_ERR_DMA_START;
    }

    return SPI_LINK_OK;
}

void spi_link_on_dma_tx_complete(spi_link_t *link) {
    if (link == NULL) {
        return;
    }
    link->hw.set_cs(link->hw.user, false);
    link->hw.set_data_ready(link->hw.user, false);
    link->tx_frames_ok++;
    link->tx_bytes_ok += (uint32_t)link->active_tx_len;
    link->active_tx_len = 0U;
    link->state = SPI_LINK_IDLE;
}

void spi_link_on_dma_error(spi_link_t *link) {
    if (link == NULL) {
        return;
    }
    link->hw.set_cs(link->hw.user, false);
    link->hw.set_data_ready(link->hw.user, false);
    link->active_tx_len = 0U;
    link->tx_errors++;
    link->state = SPI_LINK_IDLE;
}
