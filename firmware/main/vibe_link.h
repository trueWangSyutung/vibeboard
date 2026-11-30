// VibeBoard 通信层：USB CDC (USB-Serial-JTAG) + JSON Lines
#pragma once

#include <stdint.h>
#include "esp_err.h"
#include "vibe_model.h"

// 启动接收任务（内部会安装 USB-Serial-JTAG / UART0 驱动）
esp_err_t vibe_link_start(void);

// 取一份当前快照（线程安全）
bool vibe_bus_get(VibeSnapshot *out, int64_t *last_rx_ms, uint32_t *packets);

// 链路是否存活（3 秒内收到过合法报文）
bool vibe_link_alive(void);
