idf_component_register(
    SRCS "bsp_i2c.c"
         "bsp_display.c"
         "bsp_touch.c"
         "bsp_pcf85063.c"
         "bsp_qmi8658.c"
         "bsp_axp2101.cpp"
    INCLUDE_DIRS "."
    REQUIRES "esp_lcd" "esp_driver_ledc" "esp_driver_gpio" "esp_driver_i2c" "esp_driver_spi" "esp_timer"
             "driver" "espressif__esp_lcd_axs15231b" "XPowersLib"
)
