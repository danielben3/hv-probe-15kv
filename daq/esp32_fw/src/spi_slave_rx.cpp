#include "spi_slave_rx.h"

#ifdef ESP_PLATFORM

#include <string.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "spi_slave_rx";

static QueueHandle_t s_free_buf_queue = nullptr;
static QueueHandle_t s_ready_frame_queue = nullptr;
static SemaphoreHandle_t s_data_ready_sem = nullptr;
static portMUX_TYPE s_stats_mux = portMUX_INITIALIZER_UNLOCKED;

static uint8_t *s_dma_pool[DAQ_RX_POOL_SIZE] = {nullptr};
static uint8_t *s_tx_dummy_buf = nullptr;
static daq_rx_stats_t s_stats = {};

static void IRAM_ATTR data_ready_isr_handler(void *arg) {
    (void)arg;
    BaseType_t high_prio_woken = pdFALSE;
    xSemaphoreGiveFromISR(s_data_ready_sem, &high_prio_woken);
    if (high_prio_woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

static uint32_t now_ms(void) {
    return (uint32_t)(esp_timer_get_time() / 1000ULL);
}

esp_err_t spi_slave_rx_init(void) {
    s_free_buf_queue = xQueueCreate(DAQ_RX_POOL_SIZE, sizeof(uint8_t *));
    s_ready_frame_queue = xQueueCreate(DAQ_RX_POOL_SIZE, sizeof(daq_rx_frame_t));
    s_data_ready_sem = xSemaphoreCreateCounting(DAQ_RX_POOL_SIZE, 0);

    if (!s_free_buf_queue || !s_ready_frame_queue || !s_data_ready_sem) {
        ESP_LOGE(TAG, "Failed to allocate FreeRTOS queues/semaphore");
        return ESP_ERR_NO_MEM;
    }

    for (size_t i = 0; i < DAQ_RX_POOL_SIZE; ++i) {
        s_dma_pool[i] = static_cast<uint8_t *>(
            heap_caps_malloc(DAQ_DMA_BUF_BYTES, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
        if (!s_dma_pool[i]) {
            ESP_LOGE(TAG, "Failed to allocate DMA RX buffer %u", (unsigned)i);
            return ESP_ERR_NO_MEM;
        }
        uint8_t *ptr = s_dma_pool[i];
        xQueueSend(s_free_buf_queue, &ptr, 0);
    }

    s_tx_dummy_buf = static_cast<uint8_t *>(
        heap_caps_calloc(1, DAQ_DMA_BUF_BYTES, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
    if (!s_tx_dummy_buf) {
        ESP_LOGE(TAG, "Failed to allocate DMA TX dummy buffer");
        return ESP_ERR_NO_MEM;
    }

    /* Configure SPI2 Slave bus with DMA (Mode 0: CPOL=0, CPHA=0, 20-40 MHz master clock) */
    spi_bus_config_t buscfg = {};
    buscfg.mosi_io_num = DAQ_PIN_SPI_MOSI;
    buscfg.miso_io_num = DAQ_PIN_SPI_MISO;
    buscfg.sclk_io_num = DAQ_PIN_SPI_SCLK;
    buscfg.quadwp_io_num = -1;
    buscfg.quadhd_io_num = -1;
    buscfg.max_transfer_sz = DAQ_DMA_BUF_BYTES;

    spi_slave_interface_config_t slvcfg = {};
    slvcfg.mode = 0;
    slvcfg.spics_io_num = DAQ_PIN_SPI_CS;
    slvcfg.queue_size = 4;
    slvcfg.flags = 0;

    /* Enable pull-ups on SPI control lines for clean idle state */
    gpio_set_pull_mode(DAQ_PIN_SPI_MOSI, GPIO_PULLUP_ONLY);
    gpio_set_pull_mode(DAQ_PIN_SPI_SCLK, GPIO_PULLUP_ONLY);
    gpio_set_pull_mode(DAQ_PIN_SPI_CS, GPIO_PULLUP_ONLY);

    esp_err_t err = spi_slave_initialize(DAQ_SPI_HOST, &buscfg, &slvcfg, SPI_DMA_CH_AUTO);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "spi_slave_initialize failed: %s", esp_err_to_name(err));
        return err;
    }

    /* Configure DATA_READY interrupt pin from STM32G474 (rising edge) */
    gpio_config_t drdy_cfg = {};
    drdy_cfg.intr_type = GPIO_INTR_POSEDGE;
    drdy_cfg.mode = GPIO_MODE_INPUT;
    drdy_cfg.pin_bit_mask = (1ULL << DAQ_PIN_DATA_READY);
    drdy_cfg.pull_down_en = GPIO_PULLDOWN_ENABLE;
    drdy_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
    err = gpio_config(&drdy_cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "DATA_READY gpio_config failed: %s", esp_err_to_name(err));
        return err;
    }

    err = gpio_install_isr_service(0);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "gpio_install_isr_service failed: %s", esp_err_to_name(err));
        return err;
    }
    err = gpio_isr_handler_add(DAQ_PIN_DATA_READY, data_ready_isr_handler, nullptr);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "gpio_isr_handler_add failed: %s", esp_err_to_name(err));
        return err;
    }

    /* Configure UART1 control channel to STM32G474 */
    uart_config_t uart_cfg = {};
    uart_cfg.baud_rate = DAQ_CTRL_UART_BAUD;
    uart_cfg.data_bits = UART_DATA_8_BITS;
    uart_cfg.parity = UART_PARITY_DISABLE;
    uart_cfg.stop_bits = UART_STOP_BITS_1;
    uart_cfg.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
    uart_cfg.source_clk = UART_SCLK_DEFAULT;

    err = uart_driver_install(DAQ_CTRL_UART_NUM, 512, 512, 0, nullptr, 0);
    if (err == ESP_OK) {
        uart_param_config(DAQ_CTRL_UART_NUM, &uart_cfg);
        uart_set_pin(DAQ_CTRL_UART_NUM, DAQ_CTRL_UART_TX_PIN, DAQ_CTRL_UART_RX_PIN,
                     UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
    } else {
        ESP_LOGW(TAG, "UART control channel init warning: %s", esp_err_to_name(err));
    }

    ESP_LOGI(TAG, "SPI2 Slave DMA RX ready (pool=%u x %u B, DATA_READY=GPIO%d)",
             (unsigned)DAQ_RX_POOL_SIZE, (unsigned)DAQ_DMA_BUF_BYTES, (int)DAQ_PIN_DATA_READY);
    return ESP_OK;
}

void spi_slave_rx_task(void *arg) {
    (void)arg;
    ESP_LOGI(TAG, "SPI Slave RX task started on core %d", xPortGetCoreID());

    while (true) {
        /* Wait for DATA_READY rising edge from STM32G474 (or 100 ms poll fallback) */
        xSemaphoreTake(s_data_ready_sem, pdMS_TO_TICKS(100));

        uint8_t *rx_buf = nullptr;
        if (xQueueReceive(s_free_buf_queue, &rx_buf, pdMS_TO_TICKS(10)) != pdTRUE) {
            portENTER_CRITICAL(&s_stats_mux);
            s_stats.frames_dropped_full++;
            portEXIT_CRITICAL(&s_stats_mux);
            continue;
        }

        spi_slave_transaction_t trans = {};
        trans.length = DAQ_DMA_BUF_BYTES * 8u; /* bits */
        trans.tx_buffer = s_tx_dummy_buf;
        trans.rx_buffer = rx_buf;

        esp_err_t err = spi_slave_transmit(DAQ_SPI_HOST, &trans, pdMS_TO_TICKS(50));
        if (err != ESP_OK || trans.trans_len == 0) {
            xQueueSend(s_free_buf_queue, &rx_buf, 0);
            continue;
        }

        const size_t rx_bytes = trans.trans_len / 8u;
        daq_frame_header_t hdr = {};
        size_t frame_len = 0;
        const daq_status_t st = daq_frame_validate(rx_buf, rx_bytes, &hdr, &frame_len);

        if (st != DAQ_OK) {
            portENTER_CRITICAL(&s_stats_mux);
            if (st == DAQ_ERR_BAD_MAGIC) {
                s_stats.frames_bad_magic++;
            } else if (st == DAQ_ERR_BAD_CRC) {
                s_stats.frames_bad_crc++;
            } else {
                s_stats.frames_bad_other++;
            }
            portEXIT_CRITICAL(&s_stats_mux);

            xQueueSend(s_free_buf_queue, &rx_buf, 0);
            continue;
        }

        portENTER_CRITICAL(&s_stats_mux);
        s_stats.frames_rx_ok++;
        s_stats.last_seq = hdr.seq;
        s_stats.last_sample_rate_hz = hdr.sample_rate_hz;
        s_stats.last_vbat_mv = hdr.vbat_mv;
        s_stats.last_mode = hdr.mode;
        s_stats.last_range_code = hdr.range_code;
        s_stats.last_flags = hdr.flags;
        s_stats.last_rx_ms = now_ms();
        portEXIT_CRITICAL(&s_stats_mux);

        daq_rx_frame_t frame = {};
        frame.hdr = hdr;
        frame.frame_len = frame_len;
        frame.raw = rx_buf;

        if (xQueueSend(s_ready_frame_queue, &frame, 0) != pdTRUE) {
            portENTER_CRITICAL(&s_stats_mux);
            s_stats.frames_dropped_full++;
            portEXIT_CRITICAL(&s_stats_mux);
            xQueueSend(s_free_buf_queue, &rx_buf, 0);
        }
    }
}

bool spi_slave_rx_dequeue_frame(daq_rx_frame_t *out_frame, TickType_t timeout_ticks) {
    if (!out_frame || !s_ready_frame_queue) {
        return false;
    }
    return xQueueReceive(s_ready_frame_queue, out_frame, timeout_ticks) == pdTRUE;
}

void spi_slave_rx_release_frame(const daq_rx_frame_t *frame) {
    if (!frame || !frame->raw || !s_free_buf_queue) {
        return;
    }
    uint8_t *ptr = frame->raw;
    xQueueSend(s_free_buf_queue, &ptr, 0);
}

esp_err_t stm32_ctrl_forward(const char *cmd_line) {
    if (!cmd_line) {
        return ESP_ERR_INVALID_ARG;
    }
    const size_t len = strlen(cmd_line);
    if (len == 0) {
        return ESP_ERR_INVALID_ARG;
    }
    const int written = uart_write_bytes(DAQ_CTRL_UART_NUM, cmd_line, len);
    if (written < 0) {
        return ESP_FAIL;
    }
    if (cmd_line[len - 1] != '\n') {
        const char nl = '\n';
        uart_write_bytes(DAQ_CTRL_UART_NUM, &nl, 1);
    }
    return ESP_OK;
}

void spi_slave_rx_set_armed(bool armed) {
    portENTER_CRITICAL(&s_stats_mux);
    s_stats.armed = armed ? 1u : 0u;
    portEXIT_CRITICAL(&s_stats_mux);
}

void spi_slave_rx_get_stats(daq_rx_stats_t *out_stats) {
    if (!out_stats) {
        return;
    }
    portENTER_CRITICAL(&s_stats_mux);
    *out_stats = s_stats;
    portEXIT_CRITICAL(&s_stats_mux);
}

#endif /* ESP_PLATFORM */
