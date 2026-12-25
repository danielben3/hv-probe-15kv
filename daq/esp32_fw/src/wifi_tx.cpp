#include "wifi_tx.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---------------- Portable lightweight JSON control parser ---------------- */

static const char *skip_ws(const char *p) {
    while (p && *p && isspace((unsigned char)*p)) {
        ++p;
    }
    return p;
}

/* Locate the value token after `"key" :` inside a flat JSON object */
static const char *find_json_key(const char *json, const char *key) {
    if (!json || !key) {
        return NULL;
    }
    char pattern[48];
    int n = snprintf(pattern, sizeof(pattern), "\"%s\"", key);
    if (n <= 0 || (size_t)n >= sizeof(pattern)) {
        return NULL;
    }

    const char *p = strstr(json, pattern);
    if (!p) {
        return NULL;
    }
    p += (size_t)n;
    p = skip_ws(p);
    if (*p != ':') {
        return NULL;
    }
    return skip_ws(p + 1);
}

static bool extract_json_string(const char *val_start, char *out, size_t out_cap) {
    if (!val_start || *val_start != '"' || !out || out_cap == 0) {
        return false;
    }
    const char *p = val_start + 1;
    size_t idx = 0;
    while (*p && *p != '"') {
        if (*p == '\\' && *(p + 1)) {
            ++p;
        }
        if (idx + 1 >= out_cap) {
            return false;
        }
        out[idx++] = *p++;
    }
    if (*p != '"') {
        return false;
    }
    out[idx] = '\0';
    return true;
}

static bool extract_json_uint32(const char *val_start, uint32_t *out_val) {
    if (!val_start || !out_val) {
        return false;
    }
    if (!isdigit((unsigned char)*val_start)) {
        return false;
    }
    char *endptr = NULL;
    unsigned long v = strtoul(val_start, &endptr, 10);
    if (endptr == val_start) {
        return false;
    }
    const char *after = skip_ws(endptr);
    if (*after != ',' && *after != '}' && *after != '\0') {
        return false;
    }
    *out_val = (uint32_t)v;
    return true;
}

bool daq_parse_ctrl_json(const char *json_str, daq_ctrl_cmd_t *out_cmd) {
    if (!json_str || !out_cmd) {
        return false;
    }
    memset(out_cmd, 0, sizeof(*out_cmd));
    out_cmd->type = DAQ_CTRL_INVALID;

    const char *p = skip_ws(json_str);
    if (*p != '{' || strrchr(p, '}') == NULL) {
        snprintf(out_cmd->error, sizeof(out_cmd->error), "malformed_json");
        return false;
    }

    const char *cmd_val = find_json_key(p, "cmd");
    char cmd_name[32];
    if (!extract_json_string(cmd_val, cmd_name, sizeof(cmd_name))) {
        snprintf(out_cmd->error, sizeof(out_cmd->error), "missing_cmd");
        return false;
    }

    if (strcmp(cmd_name, "arm") == 0) {
        out_cmd->type = DAQ_CTRL_ARM;
        return true;
    }
    if (strcmp(cmd_name, "disarm") == 0) {
        out_cmd->type = DAQ_CTRL_DISARM;
        return true;
    }
    if (strcmp(cmd_name, "status") == 0) {
        out_cmd->type = DAQ_CTRL_STATUS;
        return true;
    }
    if (strcmp(cmd_name, "set_mode") == 0) {
        const char *mode_val = find_json_key(p, "mode");
        if (!mode_val) {
            snprintf(out_cmd->error, sizeof(out_cmd->error), "missing_mode");
            return false;
        }
        char mode_str[16];
        uint32_t mode_num = 0;
        if (extract_json_string(mode_val, mode_str, sizeof(mode_str))) {
            if (strcmp(mode_str, "stream") == 0 || strcmp(mode_str, "STREAM") == 0) {
                out_cmd->mode = DAQ_MODE_STREAM;
            } else if (strcmp(mode_str, "burst") == 0 || strcmp(mode_str, "BURST") == 0) {
                out_cmd->mode = DAQ_MODE_BURST;
            } else {
                snprintf(out_cmd->error, sizeof(out_cmd->error), "invalid_mode");
                return false;
            }
        } else if (extract_json_uint32(mode_val, &mode_num) && mode_num <= DAQ_MODE_BURST) {
            out_cmd->mode = (uint8_t)mode_num;
        } else {
            snprintf(out_cmd->error, sizeof(out_cmd->error), "invalid_mode");
            return false;
        }
        out_cmd->type = DAQ_CTRL_SET_MODE;
        return true;
    }
    if (strcmp(cmd_name, "set_rate") == 0) {
        const char *rate_val = find_json_key(p, "rate_hz");
        uint32_t rate_hz = 0;
        if (!extract_json_uint32(rate_val, &rate_hz) ||
            rate_hz < DAQ_RATE_MIN_HZ || rate_hz > DAQ_RATE_MAX_HZ) {
            snprintf(out_cmd->error, sizeof(out_cmd->error), "invalid_rate_hz");
            return false;
        }
        out_cmd->type = DAQ_CTRL_SET_RATE;
        out_cmd->rate_hz = rate_hz;
        return true;
    }
    if (strcmp(cmd_name, "set_trig_mv") == 0) {
        const char *trig_val = find_json_key(p, "trig_mv");
        uint32_t trig_mv = 0;
        if (!extract_json_uint32(trig_val, &trig_mv) || trig_mv > DAQ_TRIG_MAX_MV) {
            snprintf(out_cmd->error, sizeof(out_cmd->error), "invalid_trig_mv");
            return false;
        }
        out_cmd->type = DAQ_CTRL_SET_TRIG_MV;
        out_cmd->trig_mv = (uint16_t)trig_mv;
        return true;
    }

    snprintf(out_cmd->error, sizeof(out_cmd->error), "unknown_cmd");
    return false;
}

size_t daq_format_stm32_cmd(const daq_ctrl_cmd_t *cmd, char *out_buf, size_t out_cap) {
    if (!cmd || !out_buf || out_cap == 0) {
        return 0;
    }
    int n = 0;
    switch (cmd->type) {
        case DAQ_CTRL_ARM:
            n = snprintf(out_buf, out_cap, "ARM\n");
            break;
        case DAQ_CTRL_DISARM:
            n = snprintf(out_buf, out_cap, "DISARM\n");
            break;
        case DAQ_CTRL_SET_MODE:
            n = snprintf(out_buf, out_cap, "MODE %u\n", (unsigned)cmd->mode);
            break;
        case DAQ_CTRL_SET_RATE:
            n = snprintf(out_buf, out_cap, "RATE %lu\n", (unsigned long)cmd->rate_hz);
            break;
        case DAQ_CTRL_SET_TRIG_MV:
            n = snprintf(out_buf, out_cap, "TRIG %u\n", (unsigned)cmd->trig_mv);
            break;
        default:
            return 0;
    }
    return (n > 0 && (size_t)n < out_cap) ? (size_t)n : 0;
}

/* ---------------- ESP-IDF WiFi + lwIP UDP/TCP Implementation ---------------- */
#ifdef ESP_PLATFORM

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "lwip/inet.h"
#include "lwip/netdb.h"
#include "lwip/sockets.h"
#include "nvs_flash.h"

#include "spi_slave_rx.h"

#ifndef DAQ_WIFI_STA_SSID
#define DAQ_WIFI_STA_SSID "HV_PROBE_LAB"
#endif
#ifndef DAQ_WIFI_STA_PASS
#define DAQ_WIFI_STA_PASS "hvprobe15kv"
#endif
#ifndef DAQ_WIFI_AP_SSID
#define DAQ_WIFI_AP_SSID "HV-PROBE-15KV-AP"
#endif
#ifndef DAQ_WIFI_AP_PASS
#define DAQ_WIFI_AP_PASS "hvprobe15kv"
#endif
#ifndef DAQ_DEFAULT_UDP_HOST
#define DAQ_DEFAULT_UDP_HOST "192.168.4.2"
#endif

static const char *TAG = "wifi_tx";

static constexpr EventBits_t WIFI_STA_CONNECTED_BIT = BIT0;
static constexpr EventBits_t WIFI_STA_FAIL_BIT = BIT1;
static constexpr int MAX_STA_RETRIES = 5;

static EventGroupHandle_t s_wifi_events = nullptr;
static int s_sta_retry_count = 0;
static portMUX_TYPE s_peer_mux = portMUX_INITIALIZER_UNLOCKED;
static uint32_t s_peer_ipv4_net = 0;
static bool s_ap_fallback_active = false;

static void wifi_event_handler(void *arg, esp_event_base_t event_base,
                               int32_t event_id, void *event_data) {
    (void)arg;
    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        if (s_sta_retry_count < MAX_STA_RETRIES) {
            esp_wifi_connect();
            s_sta_retry_count++;
            ESP_LOGW(TAG, "Retrying WiFi STA connection (%d/%d)", s_sta_retry_count, MAX_STA_RETRIES);
        } else {
            xEventGroupSetBits(s_wifi_events, WIFI_STA_FAIL_BIT);
        }
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        auto *event = static_cast<ip_event_got_ip_t *>(event_data);
        ESP_LOGI(TAG, "WiFi STA connected, IP=" IPSTR, IP2STR(&event->ip_info.ip));
        s_sta_retry_count = 0;
        xEventGroupSetBits(s_wifi_events, WIFI_STA_CONNECTED_BIT);
    }
}

void wifi_tx_set_peer_ip(uint32_t ipv4_net_order) {
    portENTER_CRITICAL(&s_peer_mux);
    s_peer_ipv4_net = ipv4_net_order;
    portEXIT_CRITICAL(&s_peer_mux);
}

static uint32_t wifi_tx_get_peer_ip(void) {
    uint32_t ip = 0;
    portENTER_CRITICAL(&s_peer_mux);
    ip = s_peer_ipv4_net;
    portEXIT_CRITICAL(&s_peer_mux);
    return ip;
}

static esp_err_t start_softap_fallback(void) {
    wifi_config_t ap_cfg = {};
    strncpy(reinterpret_cast<char *>(ap_cfg.ap.ssid), DAQ_WIFI_AP_SSID, sizeof(ap_cfg.ap.ssid) - 1);
    ap_cfg.ap.ssid_len = (uint8_t)strlen(DAQ_WIFI_AP_SSID);
    strncpy(reinterpret_cast<char *>(ap_cfg.ap.password), DAQ_WIFI_AP_PASS, sizeof(ap_cfg.ap.password) - 1);
    ap_cfg.ap.channel = 6;
    ap_cfg.ap.max_connection = 4;
    ap_cfg.ap.authmode = WIFI_AUTH_WPA2_PSK;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap_cfg));
    ESP_ERROR_CHECK(esp_wifi_start());
    s_ap_fallback_active = true;
    ESP_LOGW(TAG, "WiFi SoftAP fallback active: SSID=%s (192.168.4.1)", DAQ_WIFI_AP_SSID);
    return ESP_OK;
}

esp_err_t wifi_manager_init(void) {
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    esp_netif_create_default_wifi_ap();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    s_wifi_events = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, &wifi_event_handler, nullptr, nullptr));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, &wifi_event_handler, nullptr, nullptr));

    wifi_config_t sta_cfg = {};
    strncpy(reinterpret_cast<char *>(sta_cfg.sta.ssid), DAQ_WIFI_STA_SSID, sizeof(sta_cfg.sta.ssid) - 1);
    strncpy(reinterpret_cast<char *>(sta_cfg.sta.password), DAQ_WIFI_STA_PASS, sizeof(sta_cfg.sta.password) - 1);
    sta_cfg.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &sta_cfg));
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE)); /* Disable power-save for low jitter */
    ESP_ERROR_CHECK(esp_wifi_start());

    /* Default peer host until a PC control client connects */
    wifi_tx_set_peer_ip(inet_addr(DAQ_DEFAULT_UDP_HOST));

    EventBits_t bits = xEventGroupWaitBits(
        s_wifi_events,
        WIFI_STA_CONNECTED_BIT | WIFI_STA_FAIL_BIT,
        pdFALSE,
        pdFALSE,
        pdMS_TO_TICKS(8000));

    if (!(bits & WIFI_STA_CONNECTED_BIT)) {
        ESP_LOGW(TAG, "STA connection failed/timed out; switching to SoftAP fallback");
        esp_wifi_stop();
        return start_softap_fallback();
    }
    return ESP_OK;
}

static bool tcp_send_all(int sock, const uint8_t *data, size_t len) {
    size_t sent = 0;
    while (sent < len) {
        int n = send(sock, data + sent, len - sent, 0);
        if (n <= 0) {
            return false;
        }
        sent += (size_t)n;
    }
    return true;
}

static int ensure_burst_tcp_socket(int current_sock, uint32_t peer_ip_net) {
    if (current_sock >= 0) {
        return current_sock;
    }
    int sock = socket(AF_INET, SOCK_STREAM, IPPROTO_IP);
    if (sock < 0) {
        return -1;
    }
    int flag = 1;
    setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &flag, sizeof(flag));

    struct timeval tv = {};
    tv.tv_sec = 2;
    setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));

    struct sockaddr_in dest = {};
    dest.sin_family = AF_INET;
    dest.sin_port = htons(DAQ_PORT_BURST_TCP);
    dest.sin_addr.s_addr = peer_ip_net;

    if (connect(sock, reinterpret_cast<struct sockaddr *>(&dest), sizeof(dest)) != 0) {
        close(sock);
        return -1;
    }
    ESP_LOGI(TAG, "Connected TCP burst uploader to port %u", (unsigned)DAQ_PORT_BURST_TCP);
    return sock;
}

void wifi_tx_task(void *arg) {
    (void)arg;
    ESP_LOGI(TAG, "WiFi TX task started on core %d (UDP:%u, TCP burst:%u)",
             xPortGetCoreID(), (unsigned)DAQ_PORT_STREAM_UDP, (unsigned)DAQ_PORT_BURST_TCP);

    int udp_sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    int burst_sock = -1;

    daq_rx_frame_t frame = {};
    while (true) {
        if (!spi_slave_rx_dequeue_frame(&frame, pdMS_TO_TICKS(100))) {
            continue;
        }

        const uint32_t peer_ip = wifi_tx_get_peer_ip();
        if (frame.hdr.mode == DAQ_MODE_STREAM) {
            if (udp_sock >= 0) {
                struct sockaddr_in dest = {};
                dest.sin_family = AF_INET;
                dest.sin_port = htons(DAQ_PORT_STREAM_UDP);
                dest.sin_addr.s_addr = peer_ip;
                sendto(udp_sock, frame.raw, frame.frame_len, 0,
                       reinterpret_cast<struct sockaddr *>(&dest), sizeof(dest));
            }
        } else if (frame.hdr.mode == DAQ_MODE_BURST) {
            burst_sock = ensure_burst_tcp_socket(burst_sock, peer_ip);
            if (burst_sock >= 0) {
                if (!tcp_send_all(burst_sock, frame.raw, frame.frame_len)) {
                    ESP_LOGW(TAG, "TCP burst send failed; closing socket for reconnect");
                    close(burst_sock);
                    burst_sock = -1;
                }
            }
        }

        spi_slave_rx_release_frame(&frame);
    }
}

void wifi_ctrl_server_task(void *arg) {
    (void)arg;
    ESP_LOGI(TAG, "TCP JSON control server starting on core %d, port %u",
             xPortGetCoreID(), (unsigned)DAQ_PORT_CTRL_TCP);

    int listen_sock = socket(AF_INET, SOCK_STREAM, IPPROTO_IP);
    if (listen_sock < 0) {
        ESP_LOGE(TAG, "Failed to create control listen socket");
        vTaskDelete(nullptr);
        return;
    }

    int opt = 1;
    setsockopt(listen_sock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in bind_addr = {};
    bind_addr.sin_family = AF_INET;
    bind_addr.sin_addr.s_addr = htonl(INADDR_ANY);
    bind_addr.sin_port = htons(DAQ_PORT_CTRL_TCP);

    if (bind(listen_sock, reinterpret_cast<struct sockaddr *>(&bind_addr), sizeof(bind_addr)) != 0 ||
        listen(listen_sock, 2) != 0) {
        ESP_LOGE(TAG, "Failed to bind/listen on control port %u", (unsigned)DAQ_PORT_CTRL_TCP);
        close(listen_sock);
        vTaskDelete(nullptr);
        return;
    }

    char rx_buf[256];
    char resp_buf[384];
    char stm32_cmd[64];

    while (true) {
        struct sockaddr_in client_addr = {};
        socklen_t addr_len = sizeof(client_addr);
        int client_sock = accept(listen_sock, reinterpret_cast<struct sockaddr *>(&client_addr), &addr_len);
        if (client_sock < 0) {
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }

        /* Auto-learn PC receiver IPv4 address for UDP stream & TCP burst upload */
        wifi_tx_set_peer_ip(client_addr.sin_addr.s_addr);

        while (true) {
            int len = recv(client_sock, rx_buf, sizeof(rx_buf) - 1, 0);
            if (len <= 0) {
                break;
            }
            rx_buf[len] = '\0';

            daq_ctrl_cmd_t cmd = {};
            if (!daq_parse_ctrl_json(rx_buf, &cmd)) {
                int n = snprintf(resp_buf, sizeof(resp_buf),
                                 "{\"ok\":false,\"error\":\"%s\"}\n", cmd.error);
                tcp_send_all(client_sock, reinterpret_cast<const uint8_t *>(resp_buf), (size_t)n);
                continue;
            }

            if (cmd.type == DAQ_CTRL_STATUS) {
                daq_rx_stats_t st = {};
                spi_slave_rx_get_stats(&st);
                int n = snprintf(
                    resp_buf, sizeof(resp_buf),
                    "{\"ok\":true,\"armed\":%s,\"mode\":%u,\"range_code\":%u,"
                    "\"vbat_mv\":%u,\"flags\":%u,\"seq\":%lu,\"sample_rate_hz\":%lu,"
                    "\"rx_ok\":%lu,\"bad_magic\":%lu,\"bad_crc\":%lu,\"dropped\":%lu,"
                    "\"ap_fallback\":%s}\n",
                    st.armed ? "true" : "false",
                    (unsigned)st.last_mode,
                    (unsigned)st.last_range_code,
                    (unsigned)st.last_vbat_mv,
                    (unsigned)st.last_flags,
                    (unsigned long)st.last_seq,
                    (unsigned long)st.last_sample_rate_hz,
                    (unsigned long)st.frames_rx_ok,
                    (unsigned long)st.frames_bad_magic,
                    (unsigned long)st.frames_bad_crc,
                    (unsigned long)st.frames_dropped_full,
                    s_ap_fallback_active ? "true" : "false");
                tcp_send_all(client_sock, reinterpret_cast<const uint8_t *>(resp_buf), (size_t)n);
            } else {
                if (cmd.type == DAQ_CTRL_ARM) {
                    spi_slave_rx_set_armed(true);
                } else if (cmd.type == DAQ_CTRL_DISARM) {
                    spi_slave_rx_set_armed(false);
                }

                size_t cmd_len = daq_format_stm32_cmd(&cmd, stm32_cmd, sizeof(stm32_cmd));
                esp_err_t fwd_err = (cmd_len > 0) ? stm32_ctrl_forward(stm32_cmd) : ESP_FAIL;
                int n = snprintf(resp_buf, sizeof(resp_buf),
                                 "{\"ok\":%s,\"forwarded\":%s}\n",
                                 (fwd_err == ESP_OK) ? "true" : "false",
                                 (fwd_err == ESP_OK) ? "true" : "false");
                tcp_send_all(client_sock, reinterpret_cast<const uint8_t *>(resp_buf), (size_t)n);
            }
        }

        close(client_sock);
    }
}

#endif /* ESP_PLATFORM */
