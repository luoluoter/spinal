# 墨水屏图像处理

此程序在串口所属主机获取相机 JPEG，通过本机 ComfyUI 做 img2img，再把黑白图提交给 EE05。需要 Pillow、pyserial、可用的 SDXL checkpoint 和两个空闲端口。

```sh
python3 apps/manga-paper/manga_paper.py --camera "$CAMERA_PORT" --paper "$DISPLAY_PORT" --output "$NEW_RUN_DIR"
```

已由脊髓网关接管的设备使用 [应用 Skill](../../skills/spinal-apps/SKILL.md) 完成拍照、显示和复核。
