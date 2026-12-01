idf_component_register(
    SRCS "vf_12.c" "vf_16.c" "vf_24.c" "vf_96.c"
    INCLUDE_DIRS "."
    REQUIRES "lvgl"
)

# lv_font_conv 生成的字体默认按 "lvgl/lvgl.h" 引用头文件，
# ESP 版 lvgl 组件只暴露 lvgl.h，这里切到 simple 模式
target_compile_definitions(${COMPONENT_LIB} PRIVATE LV_LVGL_H_INCLUDE_SIMPLE)
