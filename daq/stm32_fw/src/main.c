/*
 * STM32G474RE/CE Wireless 15 kV HV Probe DAQ Firmware - Hardware Integration Skeleton
 *
 * Target MCU : STM32G474 (170 MHz Cortex-M4F, 128 KB SRAM, 5x 12-bit 4 MSPS ADCs)
 * Pinout Map :
 *   PA0  - ADC1_IN1      : Clamped AFE output (0..3.3 V)
 *   PA1  - COMP1_INP     : Analog hardware trigger comparator positive input
 *   PA4  - DAC1_OUT1     : Internal COMP1_INM trigger threshold (0..3300 mV)
 *   PB0  - EXTI0         : Isolated optical fiber trigger input (rising edge)
 *   PC0  - RANGE_SW0     : 2-bit mechanical attenuation switch LSB
 *   PC1  - RANGE_SW1     : 2-bit mechanical attenuation switch MSB
 *   PA2  - ADC2_IN3      : 2S LiFePO4 battery voltage divider (3:1 ratio, 6.4 V nom)
 *   PA5  - SPI1_SCK      : 21.25 MHz (APB2 / 8) SPI Master clock to ESP32-S3
 *   PA6  - SPI1_MISO     : SPI Master RX (control feedback from ESP32-S3)
 *   PA7  - SPI1_MOSI     : SPI Master TX (DMA framed waveform upload)
 *   PB6  - SPI1_CS_N     : Active-low chip select to ESP32-S3
 *   PB7  - DATA_READY    : Active-high interrupt line to ESP32-S3 SPI slave
 *   PB8  - ESP32_READY   : Active-high slave ready handshake from ESP32-S3
 *
 * ADC1 Timing @ 4.000 MSPS (BURST mode):
 *   ADC12_CLK = 60 MHz (PLL_P = 60 MHz, prescaler /1)
 *   12-bit SAR = 12.5 cycles + 2.5 cycles sampling = 15.0 ADC cycles -> 4.000 MSPS
 *   Circular DMA buffer = 48,000 x uint16_t = 96 KB (fits inside 128 KB SRAM).
 */

#include <stdbool.h>
#include <stdint.h>
#include "daq_proto.h"
#include "daq_acquire.h"
#include "spi_link.h"

#ifdef STM32G474xx
#include "stm32g4xx_hal.h"
#endif

/* Static DMA buffers placed in SRAM1/SRAM2 (96 KB burst + 2 KB stream + 1 KB TX) */
static uint16_t g_stream_dma_buf[DAQ_STREAM_DMA_BUF_SAMPLES];
static uint16_t g_burst_dma_buf[DAQ_BURST_BUF_SAMPLES];
static uint8_t  g_spi_tx_frame_buf[DAQ_MAX_FRAME_BYTES];

static daq_acq_ctx_t g_acq;
static spi_link_t    g_spi_link;

#ifdef STM32G474xx

static ADC_HandleTypeDef  hadc1;
static ADC_HandleTypeDef  hadc2;
static DMA_HandleTypeDef  hdma_adc1;
static COMP_HandleTypeDef hcomp1;
static DAC_HandleTypeDef  hdac1;
static TIM_HandleTypeDef  htim2;
static TIM_HandleTypeDef  htim3;
static SPI_HandleTypeDef  hspi1;
static DMA_HandleTypeDef  hdma_spi1_tx;

/* --- Hardware GPIO / SPI Link Callbacks --- */
static void hw_spi_set_cs(void *user, bool asserted) {
    (void)user;
    HAL_GPIO_WritePin(GPIOB, GPIO_PIN_6, asserted ? GPIO_PIN_RESET : GPIO_PIN_SET);
}

static void hw_spi_set_data_ready(void *user, bool asserted) {
    (void)user;
    HAL_GPIO_WritePin(GPIOB, GPIO_PIN_7, asserted ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

static bool hw_spi_is_slave_ready(void *user) {
    (void)user;
    return (HAL_GPIO_ReadPin(GPIOB, GPIO_PIN_8) == GPIO_PIN_SET);
}

static bool hw_spi_start_dma_tx(void *user, const uint8_t *buf, size_t len) {
    (void)user;
    return (HAL_SPI_Transmit_DMA(&hspi1, (uint8_t *)buf, (uint16_t)len) == HAL_OK);
}

/* --- Peripheral Configuration Skeletons --- */
static void SystemClock_Config_170MHz(void) {
    /* HSE/HSI -> PLLN=85, PLLM=4, PLLR=2 => SYSCLK = 170 MHz, Range 1 Boost */
    /* PLLP = 60 MHz dedicated ADC12 clock for exact 4.000 MSPS @ 15 cycles    */
}

static void MX_GPIO_Init(void) {
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_GPIOC_CLK_ENABLE();

    GPIO_InitTypeDef gpio = {0};

    /* PC0, PC1: 2-bit range switch inputs with pull-down */
    gpio.Pin  = GPIO_PIN_0 | GPIO_PIN_1;
    gpio.Mode = GPIO_MODE_INPUT;
    gpio.Pull = GPIO_PULLDOWN;
    HAL_GPIO_Init(GPIOC, &gpio);

    /* PB6 (CS_N), PB7 (DATA_READY): push-pull outputs */
    gpio.Pin   = GPIO_PIN_6 | GPIO_PIN_7;
    gpio.Mode  = GPIO_MODE_OUTPUT_PP;
    gpio.Pull  = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
    HAL_GPIO_Init(GPIOB, &gpio);
    HAL_GPIO_WritePin(GPIOB, GPIO_PIN_6, GPIO_PIN_SET);
    HAL_GPIO_WritePin(GPIOB, GPIO_PIN_7, GPIO_PIN_RESET);

    /* PB8 (ESP32_READY): input */
    gpio.Pin  = GPIO_PIN_8;
    gpio.Mode = GPIO_MODE_INPUT;
    gpio.Pull = GPIO_PULLDOWN;
    HAL_GPIO_Init(GPIOB, &gpio);

    /* PB0 (Optical Trigger): rising-edge EXTI0 */
    gpio.Pin  = GPIO_PIN_0;
    gpio.Mode = GPIO_MODE_IT_RISING;
    gpio.Pull = GPIO_PULLDOWN;
    HAL_GPIO_Init(GPIOB, &gpio);
    HAL_NVIC_SetPriority(EXTI0_IRQn, 1, 0);
    HAL_NVIC_EnableIRQ(EXTI0_IRQn);
}

static void MX_TIM2_SetSampleRate(uint32_t rate_hz) {
    /* TIM2 clock = 170 MHz; ARR = (170_000_000 / rate_hz) - 1, TRGO on Update */
    if (rate_hz == 0U) {
        return;
    }
    uint32_t arr = (170000000UL / rate_hz);
    if (arr > 0U) {
        arr -= 1U;
    }
    __HAL_TIM_SET_AUTORELOAD(&htim2, arr);
    __HAL_TIM_SET_COUNTER(&htim2, 0U);
}

static void MX_DAC1_SetTriggerMv(uint16_t trig_mv) {
    /* 12-bit DAC1_CH1, Vref = 3300 mV -> internal COMP1_INM threshold */
    if (trig_mv > 3300U) {
        trig_mv = 3300U;
    }
    uint32_t code = ((uint32_t)trig_mv * 4095UL) / 3300UL;
    HAL_DAC_SetValue(&hdac1, DAC_CHANNEL_1, DAC_ALIGN_12B_R, code);
}

static void MX_ADC1_StartMode(daq_mode_t mode, uint32_t stream_rate_hz) {
    HAL_ADC_Stop_DMA(&hadc1);
    HAL_TIM_Base_Stop(&htim2);

    if (mode == DAQ_MODE_STREAM) {
        MX_TIM2_SetSampleRate(stream_rate_hz);
        HAL_ADC_Start_DMA(&hadc1, (uint32_t *)g_stream_dma_buf, DAQ_STREAM_DMA_BUF_SAMPLES);
        HAL_TIM_Base_Start(&htim2);
    } else {
        /* BURST mode: 4 MSPS continuous circular DMA into 48,000-sample ring */
        MX_TIM2_SetSampleRate(DAQ_BURST_RATE_HZ);
        HAL_ADC_Start_DMA(&hadc1, (uint32_t *)g_burst_dma_buf, DAQ_BURST_BUF_SAMPLES);
        HAL_TIM_Base_Start(&htim2);
    }
}

static void SampleTelemetry(void) {
    const uint8_t b0 = (HAL_GPIO_ReadPin(GPIOC, GPIO_PIN_0) == GPIO_PIN_SET) ? 1U : 0U;
    const uint8_t b1 = (HAL_GPIO_ReadPin(GPIOC, GPIO_PIN_1) == GPIO_PIN_SET) ? 1U : 0U;
    const daq_range_code_t range = daq_decode_range_gpio(b0, b1);

    /* Battery voltage via ADC2_IN3 with 3:1 divider (2S LiFePO4: 5.0..7.3 V, Vref = 3300 mV) */
    uint16_t vbat_mv = 6400U;
    if (HAL_ADC_Start(&hadc2) == HAL_OK) {
        if (HAL_ADC_PollForConversion(&hadc2, 2U) == HAL_OK) {
            const uint32_t raw = HAL_ADC_GetValue(&hadc2);
            vbat_mv = (uint16_t)((raw * 3300UL * 3UL) / 4095UL);
        }
        HAL_ADC_Stop(&hadc2);
    }

    daq_acq_update_telemetry(&g_acq, range, vbat_mv);
}

/* --- HAL Interrupt Callbacks --- */
void HAL_ADC_ConvHalfCpltCallback(ADC_HandleTypeDef *hadc) {
    if (hadc == &hadc1) {
        if (g_acq.cfg.mode == DAQ_MODE_STREAM) {
            daq_acq_on_stream_dma_half(&g_acq);
        } else if (g_acq.state == DAQ_STATE_BURST_PRETRIG) {
            /* Half of 48k = 24k samples >= default 9600 pre-trigger */
            daq_acq_on_burst_pretrig_ready(&g_acq);
        }
    }
}

void HAL_ADC_ConvCpltCallback(ADC_HandleTypeDef *hadc) {
    if (hadc == &hadc1) {
        if (g_acq.cfg.mode == DAQ_MODE_STREAM) {
            daq_acq_on_stream_dma_full(&g_acq);
        } else if (g_acq.state == DAQ_STATE_BURST_PRETRIG) {
            daq_acq_on_burst_pretrig_ready(&g_acq);
        }
    }
}

void HAL_COMP_TriggerCallback(COMP_HandleTypeDef *hcomp) {
    if (hcomp == &hcomp1 && g_acq.state == DAQ_STATE_BURST_ARMED) {
        const uint32_t cndtr = __HAL_DMA_GET_COUNTER(&hdma_adc1);
        const uint32_t write_idx = (DAQ_BURST_BUF_SAMPLES - cndtr) % DAQ_BURST_BUF_SAMPLES;
        if (daq_acq_on_burst_trigger(&g_acq, write_idx, DAQ_TRIG_SRC_COMP1)) {
            /* Start TIM3 one-shot for (48000 - pretrig) post-trigger samples @ 4 MSPS */
            uint32_t post_us = (DAQ_BURST_BUF_SAMPLES - g_acq.cfg.burst_pretrig_samples) / 4U;
            __HAL_TIM_SET_AUTORELOAD(&htim3, post_us);
            __HAL_TIM_SET_COUNTER(&htim3, 0U);
            HAL_TIM_Base_Start_IT(&htim3);
        }
    }
}

void HAL_GPIO_EXTI_Callback(uint16_t gpio_pin) {
    if (gpio_pin == GPIO_PIN_0 && g_acq.state == DAQ_STATE_BURST_ARMED) {
        const uint32_t cndtr = __HAL_DMA_GET_COUNTER(&hdma_adc1);
        const uint32_t write_idx = (DAQ_BURST_BUF_SAMPLES - cndtr) % DAQ_BURST_BUF_SAMPLES;
        if (daq_acq_on_burst_trigger(&g_acq, write_idx, DAQ_TRIG_SRC_OPTICAL)) {
            uint32_t post_us = (DAQ_BURST_BUF_SAMPLES - g_acq.cfg.burst_pretrig_samples) / 4U;
            __HAL_TIM_SET_AUTORELOAD(&htim3, post_us);
            __HAL_TIM_SET_COUNTER(&htim3, 0U);
            HAL_TIM_Base_Start_IT(&htim3);
        }
    }
}

void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim) {
    if (htim == &htim3 && g_acq.state == DAQ_STATE_BURST_POSTTRIG) {
        HAL_TIM_Base_Stop_IT(&htim3);
        HAL_ADC_Stop_DMA(&hadc1);
        HAL_TIM_Base_Stop(&htim2);
        daq_acq_on_burst_posttrig_complete(&g_acq);
    }
}

void HAL_SPI_TxCpltCallback(SPI_HandleTypeDef *hspi) {
    if (hspi == &hspi1) {
        spi_link_on_dma_tx_complete(&g_spi_link);
    }
}

void HAL_SPI_ErrorCallback(SPI_HandleTypeDef *hspi) {
    if (hspi == &hspi1) {
        spi_link_on_dma_error(&g_spi_link);
    }
}

int main(void) {
    HAL_Init();
    SystemClock_Config_170MHz();
    MX_GPIO_Init();

    (void)daq_acq_init(
        &g_acq,
        g_stream_dma_buf,
        DAQ_STREAM_DMA_BUF_SAMPLES,
        g_burst_dma_buf,
        DAQ_BURST_BUF_SAMPLES
    );

    spi_link_hw_ops_t spi_ops = {
        .set_cs         = hw_spi_set_cs,
        .set_data_ready = hw_spi_set_data_ready,
        .is_slave_ready = hw_spi_is_slave_ready,
        .start_dma_tx   = hw_spi_start_dma_tx,
        .user           = NULL
    };
    (void)spi_link_init(&g_spi_link, &spi_ops);

    MX_DAC1_SetTriggerMv(g_acq.cfg.trig_threshold_mv);
    SampleTelemetry();

    /* Default boot mode: STREAM @ 50 kSPS */
    if (daq_acq_start(&g_acq)) {
        MX_ADC1_StartMode(g_acq.cfg.mode, g_acq.cfg.stream_rate_hz);
    }

    uint32_t last_telem_tick = HAL_GetTick();
    for (;;) {
        if ((HAL_GetTick() - last_telem_tick) >= 100U) {
            last_telem_tick = HAL_GetTick();
            SampleTelemetry();
        }

        if (!spi_link_is_busy(&g_spi_link)) {
            size_t frame_len = 0U;
            if (daq_acq_poll_next_frame(&g_acq, g_spi_tx_frame_buf, sizeof(g_spi_tx_frame_buf), &frame_len)) {
                (void)spi_link_send_frame(&g_spi_link, g_spi_tx_frame_buf, frame_len);
            }
        }
    }
}

#endif /* STM32G474xx */
