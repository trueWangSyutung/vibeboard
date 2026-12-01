// VibeBoard 通信层：USB CDC (USB-Serial-JTAG) + JSON Lines
#pragma once

#include <stdint.h>
#include "esp_err.h"
#include "vibe_model.h"

// 启动接收任务（内部会安装 USB-Serial-JTAG / UART0 驱动）
esp_err_t vibe_link_start(void);

// 取一份当前快照（线程安全）
bool vibe_bus_get(VibeSnapshot *out, int64_t *last_rx_ms, uint32_t *packets);

// 只要「有没有新数据」时的轻量查询：不复制快照（避免每秒几十次堆分配）
void vibe_bus_meta(int64_t *last_rx_ms, uint32_t *packets);

// 链路是否存活（3 秒内收到过合法报文）
bool vibe_link_alive(void);

// 向 PC 回传一行 JSON：设备上的操作（全部已读 / 刷新资讯 / 打开正文 / 消警）
bool vibe_link_send(const char *json);

// 便捷封装：{"ev":"cmd","k":"notif.read"}；id < 0 时不带 id 字段
void vibe_link_cmd(const char *key, int id);

// PC 端要求切页：返回 0-4，没有请求返回 -1（读一次就清掉）
int vibe_link_take_page(void);

// 消警回执：{"ev":"ack","id":"..."}
void vibe_link_ack(const char *id);

// 身份广播：{"ev":"ready","fw":..,"sn":..,"slot":..}
void vibe_link_ident(void);

// 页面切换通知：{"ev":"page","p":1}，PC 端镜像跟着翻页
void vibe_link_page(int page);

// 取按需下发的资讯正文；at_ms 返回到达时刻（单调时钟毫秒）
bool vibe_bus_detail(VibeNewsDetail *out, int64_t *at_ms);
