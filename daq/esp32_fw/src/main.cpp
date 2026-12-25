/**
 * ESP32-S3 WiFi Bridge Main Entry Point (Wireless 15kV HV Probe DAQ)
 *
 * Dual-Core FreeRTOS Architecture:
 *   Core 1 (APP_CPU): SPI2 Slave DMA RX (20-40 MHz) + DATA_READY ISR + MAGIC/CRC32 validation
 *   Core 0 (PRO_CPU): WiFi STA/AP + UDP stream TX (5051) + TCP burst TX (5052)
 *                     + TCP JSON control server (5050) + Battery telemetry watchdog
 */

#include "daq_proto.h"
#include "spi_slave_rx.h"
#include "wifi_tx.h"

#ifdef ESP_PLATFORM

#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "esp32_bridge";

/* Dual-core task pinning */
static constexpr BaseType_t DAQ_CORE_WIFI = 0;
static constexpr BaseType_t DAQ_CORE_SPI  = 1;

/* Battery telemetry watchdog thresholds (2S LiFePO4 isolated pack: 6.4 V nom, 5.0-7.3 V) */
static constexpr uint16_t VBAT_WARN_MV       = 6000u;
static constexpr uint16_t VBAT_CRITICAL_MV   = 5500u;
static constexpr uint32_t RX_SILENCE_WARN_MS = 5000u;
static constexpr gpio_num_t STATUS_LED_GPIO  = GPIO_NUM_2;

static void battery_watchdog_task(void *arg) {
    (void)arg;
    gpio_config_t led_cfg = {};
    led_cfg.mode = GPIO_MODE_OUTPUT;
    led_cfg.pin_bit_mask = (1ULL << STATUS_LED_GPIO);
    gpio_config(&led_cfg);

    bool led_state = false;
    ESP_LOGI(TAG, "Battery telemetry watchdog started on core %d (warn=%u mV, crit=%u mV)",
             xPortGetCoreID(), (unsigned)VBAT_WARN_MV, (unsigned)VBAT_CRITICAL_MV);

    while (true) {
        vTaskDelay(pdMS_TO_TICKS(1000));

        daq_rx_stats_t st = {};
        spi_slave_rx_get_stats(&st);

        const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000ULL);
        const bool link_active = (st.frames_rx_ok > 0u) && ((now - st.last_rx_ms) <= RX_SILENCE_WARN_MS);

        if (st.last_vbat_mv > 0u) {
            if (st.last_vbat_mv <= VBAT_CRITICAL_MV) {
                ESP_LOGE(TAG, "CRITICAL BATTERY (%u mV <= %u mV): disarming STM32 acquisition",
                         (unsigned)st.last_vbat_mv, (unsigned)VBAT_CRITICAL_MV);
                spi_slave_rx_set_armed(false);
                stm32_ctrl_forward("DISARM\n");
                gpio_set_level(STATUS_LED_GPIO, 1);
                continue;
            }
            if (st.last_vbat_mv < VBAT_WARN_MV || (st.last_flags & DAQ_FLAG_LOW_BAT)) {
                ESP_LOGW(TAG, "Low battery warning: %u mV (flags=0x%02X)",
                         (unsigned)st.last_vbat_mv, (unsigned)st.last_flags);
            }
        }

        if (st.last_flags & DAQ_FLAG_CLAMP) {
            ESP_LOGW(TAG, "AFE overvoltage clamp flag active (seq=%lu)", (unsigned long)st.last_seq);
        }

        if (!link_active && st.frames_rx_ok > 0u) {
            ESP_LOGW(TAG, "SPI link idle > %lu ms (last_seq=%lu)",
                     (unsigned long)RX_SILENCE_WARN_MS, (unsigned long)st.last_seq);
        }

        /* Heartbeat LED toggle */
        led_state = !led_state;
        gpio_set_level(STATUS_LED_GPIO, led_state ? 1 : 0);
    }
}

extern "C" void app_main(void) {
    ESP_LOGI(TAG, "Wireless 15kV HV Probe ESP32-S3 WiFi Bridge booting (proto v%u, hdr=%u B)",
             (unsigned)DAQ_PROTO_VERSION, (unsigned)DAQ_HEADER_SIZE);

    ESP_ERROR_CHECK(spi_slave_rx_init());
    ESP_ERROR_CHECK(wifi_manager_init());

    /* Core 1: High-priority SPI Slave DMA RX + CRC32 validation */
    xTaskCreatePinnedToCore(
        spi_slave_rx_task,
        "spi_slave_rx",
        4096,
        nullptr,
        configMAX_PRIORITIES - 2,
        nullptr,
        DAQ_CORE_SPI);

    /* Core 0: WiFi UDP Stream (5051) + TCP Burst (5052) sender */
    xTaskCreatePinnedToCore(
        wifi_tx_task,
        "wifi_tx",
        4096,
        nullptr,
        6,
        nullptr,
        DAQ_CORE_WIFI);

    /* Core 0: TCP JSON Control Server (5050) */
    xTaskCreatePinnedToCore(
        wifi_ctrl_server_task,
        "wifi_ctrl_srv",
        4096,
        nullptr,
        5,
        nullptr,
        DAQ_CORE_WIFI);

    /* Core 0: Battery telemetry & link watchdog */
    xTaskCreatePinnedToCore(
        battery_watchdog_task,
        "bat_watchdog",
        3072,
        nullptr,
        3,
        nullptr,
        DAQ_CORE_WIFI);

    ESP_LOGI(TAG, "All dual-core FreeRTOS tasks launched successfully");
}

#endif /* ESP_PLATFORM */
