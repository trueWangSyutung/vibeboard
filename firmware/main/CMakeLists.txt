idf_component_register(
    SRCS "main.cpp"
         "vibe_model.cpp"
         "vibe_link.cpp"
         "vibe_board.cpp"
         "vibe_ui.cpp"
         "vibe_storage.cpp"
    INCLUDE_DIRS "."
    REQUIRES "esp_bsp" "esp_lv_port" "vibe_fonts" "lvgl" "esp_timer" "espressif__cjson" "nvs_flash"
             "esp_driver_gpio" "esp_driver_uart" "esp_driver_usb_serial_jtag" "fatfs" "esp_driver_sdmmc"
)
