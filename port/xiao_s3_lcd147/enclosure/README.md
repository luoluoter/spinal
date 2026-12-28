# LCD147 外壳

这是 `body` 的 LCD147 开源硬件外壳设计。仓库的 [MIT 许可证](../../../LICENSE) 适用于这里原创的 CAD 源码、模型和配套文件。Seeed 板卡 STEP 从厂家下载，用于装配参考。

| 目录 | 内容 |
| --- | --- |
| `source/` | 参数化前壳和后盖、装配预览脚本 |
| `cad/` | 可导入其他 CAD 软件的 STEP 实体 |
| `print/` | 可导入切片软件的 STL 和 Bambu Studio 项目 |
| `preview/` | 外观与装配预览 |

## PETG 端部分体壳样件

按键侧是黑色短壳，屏幕侧是绿色长壳。两件沿机身长度对接，接缝用黑壳左右两个斜背宽弹扣和绿壳底部 11.7 mm 宽插钩固定。黑壳底板以敞口缺口接住底钩。正面由短壳补齐屏幕靠按键一端的边框。开窗按原厂玻璃外轮廓放大到 22.65 × 42.56 mm、R4.26。外壳封闭 SD 和侧拨杆开孔，拆下短壳后可插拔卡和抽出板卡操作拨杆。

| 版本 | 电池与尺寸 | 打印文件 |
| --- | --- | --- |
| 无内置电池 | 壳厚 15.1 mm，JST 从侧孔可直接接线 | [黑壳 STL](print/end-split/no-battery/lcd147-black-double-latch.stl) · [绿壳 STL](print/end-split/no-battery/lcd147-green-double-latch.stl) · [P1S 工程](print/end-split/no-battery/lcd147-double-latch-P1S.3mf) · [合装](preview/end-split/no-battery-closed.png) · [分解](preview/end-split/three-latch-exploded.png) |
| 内置 402030 | 壳厚 19.8 mm，按 32 × 20 × 4 mm 电池包络设计，JST 在壳内连接 | [黑壳 STL](print/end-split/internal-battery/lcd147-internal-black.stl) · [绿壳 STL](print/end-split/internal-battery/lcd147-internal-green.stl) · [P1S 工程](print/end-split/internal-battery/lcd147-internal-battery-P1S.3mf) · [合装](preview/end-split/internal-battery-closed.png) · [分解](preview/end-split/internal-battery-exploded.png) |

STL 已摆好打印朝向，黑壳顶面贴床，绿壳底面贴床。两版均已用 Bambu Studio 按 P1S、0.4 mm 喷嘴、0.2 mm 层高、PETG HF 配置切片。开、关树状支撑分别切片。黑壳侧弹臂在关闭支撑时不再形成悬空或桥接路径。绿壳底钩从底面起印，钩尖过渡仍被标记为桥接或悬空墙线。黑壳底边缺口仍会生成支撑，部分侧卡口也生成支撑，归档的 Bambu 工程保留树状支撑。样件尚未实打，内置版还需核对真实 JST 线束的弯折和夹线情况。

两版 [CAD 源码](source/end-split/) 可用 text-to-cad 0.11.21 重建。进入源码目录，分别运行 `cad run lcd147_double_latch.py` 或 `cad run lcd147_internal_battery.py`。两份脚本都会生成 `short_print`、`long_print` 和合装模型。

## v2.10 横向长条前键

两颗前键按压面均为 9.00 × 2.90 mm，分别为胶囊形和圆角长方形，标称凸出约 0.70 mm。前壳导向孔按键帽形状配套，顶柱对准原开关位置，保留 v2.9 的定长尺寸。两键在 CAD 中均有 0.50 mm 壳体净行程。

[合盖预览](preview/v2.10/assembled.png) · [前壳与两键 STL](print/v2.10/front-and-keys.stl) · [配套后盖 STL](print/v2.10/battery-cover.stl) · [STEP](cad/v2.10/front-and-keys.step)

## v2.9 USB-C 端新扣位与加大前键

- 将靠 USB-C 的一对钩和扣位一起移到距该端约 8 mm 的位置。CAD 中四扣在闭合位无干涉，后盖抬起 0.16 mm 时四处都碰到斜面。使用同版前后壳试装。
- 刚性 PCB 导轨和端挡各让 0.10 mm，标称 PCB 包络检查无实体干涉。
- 圆键和圆角三角键的按压面积是 v2.8 的 1.96 倍。外移键帽后由内伸臂接触原位开关。顶柱按参考 STEP 的 2.915 mm 接触高度定尺寸，预览装配的静态间隙约 0.09 mm。实物验证键程、回弹和扣合。
- CAD 打印检查通过。前壳和键帽有局部支撑估算，特别是键帽内伸臂下方，切片时检查这些区域。

[前壳与两键 STL](print/v2.9/front-and-keys.stl) · [同版后盖 STL](print/v2.9/battery-cover.stl) · [合盖](preview/v2.9/assembled.png) · [装配分解](preview/v2.9/exploded.png)

## v2.8 加深并收紧前后壳卡扣

前壳四个扣位的标称咬合深度由 0.65 mm 增至 0.75 mm，后盖抬起后接触扣位斜面的标称空程从 0.30 mm 收到 0.15 mm。CAD 检查确认标称闭合无实体交叠。配合 v2.2 后盖，实际装卸手感和扣紧程度以试装为准。

[装配预览](preview/v2.8/exploded.png) · [新版前壳和两键 STL](print/v2.8/front-and-keys.stl) · [配套后盖 STL](print/v2.2/battery-cover.stl) · [STEP](cad/v2.8/front-and-keys.step)

## v2.7 配形前键与导向孔

圆键和圆角三角键各自使用对应轮廓的导向孔和内侧止挡，按压面凸出约 0.70 mm。CAD 核对两键均有 0.50 mm 无干涉按压行程。后盖沿用 v2.2。

[合盖预览](preview/v2.7/assembled.png) · [前壳和两键 STL](print/v2.7/front-and-keys.stl) · [圆键 STL](print/v2.7/round-key.stl) · [三角键 STL](print/v2.7/triangle-key.stl) · [STEP](cad/v2.7/front-and-keys.step)

## v2.6 圆形及圆角三角形前键

两颗前键的按压面各凸出约 0.70 mm，分别为圆形和圆角三角形。沿用 v2.5 导向尺寸和顶柱修剪余量。CAD 打印检查标出了键帽导向底面的小悬空，切片时可针对键帽生成支撑。

[合盖预览](preview/v2.6/assembled.png) · [前壳和两键 STL](print/v2.6/front-and-keys.stl) · [圆键 STL](print/v2.6/round-key.stl) · [三角键 STL](print/v2.6/triangle-key.stl) · [STEP](cad/v2.6/front-and-keys.step)

## v2.5 加宽凸起前键

前键按压面为 5.20 × 2.90 mm，标称凸出前壳 0.70 mm。按压面中心向 microSD 端移动 0.30 mm 给屏幕槽留壁厚，顶柱对准原开关中心并保留修剪余量。背面开发键及后盖沿用 v2.2。

[合盖预览](preview/v2.5/assembled.png) · [前壳和两个键帽 STL](print/v2.5/front-and-keys.stl) · [单个键帽 STL](print/v2.5/user-key.stl) · [后盖 STL](print/v2.2/battery-cover.stl) · [STEP](cad/v2.5/front-and-keys.step)

## v2.4 分体前键试装版

- 玻璃槽在 USB-C 端入口增加 0.10 mm 局部让位，保留可视窗及前挡边。
- 两个分体键帽从前壳内侧装入。顶柱按实物 V2.1 基准各加长 4.00 mm，毛坯高度 6.765 mm。先单独修剪顶柱并去毛刺，再放板试触发和回弹。三个零件在一份 STL 内同盘打印，彼此分开。
- 后盖沿用 v2.2，后盖卡扣与 v2.4 前壳的设计咬合深度为 0.65 mm。
- [前壳和两个键帽 STL](print/v2.4/front-and-keys.stl) · [单个补打键帽 STL](print/v2.4/user-key.stl) · [后盖 STL](print/v2.2/battery-cover.stl) · [前壳和键帽 STEP](cad/v2.4/front-and-keys.step)

## v2.3 前壳顶柱试装版

按实物反馈，前壳两根顶柱在 v2.2 基础上各加长 3.00 mm，顶端距前壳外侧基准面 5.885 mm。按原厂 STEP 的装配位置，顶柱越过标称开关接触面 2.97 mm。这个版本用于与实物核对，合装前先轻放板卡检查开关是否被预压。后盖使用 v2.2。

[前壳 STL](print/v2.3/front.stl) · [前壳 STEP](cad/v2.3/front.step) · [前壳内侧](preview/v2.3/front-inside.png)

## v2.2 A 款试装修订

- ESP 侧两个内顶柱各缩短 0.35 mm，保留三角加强筋。
- 前壳两个顶柱各加高 0.12 mm，按原厂 STEP 的标称静态间隙为 0.03 mm。
- 后盖四扣的咬合深度由 0.50 mm 增至 0.65 mm。CAD 中闭合无实体重叠，后盖抬起约 0.30 mm 后接触扣位斜面。实际扣紧程度和四键触发仍需试装。
- [前壳 STL](print/v2.2/front.stl) · [后盖 STL](print/v2.2/battery-cover.stl) · [前壳 STEP](cad/v2.2/front.step) · [后盖 STEP](cad/v2.2/battery-cover.step) · [装配预览](preview/v2.2/exploded.png)

## v2.1 A 款试装修订

| 试装反馈 | v2.1 改动 |
| --- | --- |
| 屏幕模组卡在开孔，板卡坐不平 | 可视窗由 21.4 × 41.4 mm 扩到 21.6 × 41.6 mm，圆角由 R3.8 改为 R3.5。玻璃槽加宽 0.60 mm、加深 0.16 mm，USB-C 端余量增至约 0.34 mm（按参考 STEP）。 |
| 正面两个按钮压不到开关 | 顶柱加高 0.08 mm，标称静态间隙从 0.23 mm 减至 0.15 mm。 |
| 合盖后会横向滑动 | 后盖增加六个带导入斜面的定位舌，侧面一对、两端各一对。四个卡扣继续承担垂直扣合。 |
| ESP 侧按钮顶柱偏细 | 每个顶柱沿活动悬臂加一条三角筋，标称静态间隙由 0.25 mm 减至 0.18 mm。 |

- 打印文件 [前壳 STL](print/v2.1/front.stl) · [后盖 STL](print/v2.1/battery-cover.stl)
- 可编辑实体 [前壳 STEP](cad/v2.1/front.step) · [后盖 STEP](cad/v2.1/battery-cover.step)
- 预览 [整机](preview/v2.1/assembled.png) · [前壳内侧](preview/v2.1/front-inside.png) · [后盖内侧](preview/v2.1/cover-inside.png)

按原厂 STEP 的装配位置，前壳与屏幕模组、主 PCB、正面两个开关均无实体重叠，后盖与 XIAO 模组无实体重叠。前后壳在标称闭合位置无实体重叠，沿 X、Y 任一方向偏移 0.15 mm 无接触，偏移 0.30 mm 时触及限位。两件均通过 PETG、0.4 mm 喷嘴、0.2 mm 层高的 CAD 打印检查，估算支撑体积为零。

本版尺寸按原厂 STEP 和试装反馈定为首件值，需实物复验屏幕是否平坐、四键的回弹与触发、以及后盖扣合后的滑动量。下方的 Bambu Studio 项目对应 v2 网格。

## v2 A 款样件

前壳外壁完整包住板卡和后盖四个卡扣。A 款机身长 52.5 mm、厚 18.4 mm，按键肩宽 38 mm，靠 USB-C 的屏幕段收至 33.3 mm。前壳和后盖的外缘有约 1 mm 自支撑倒角，卡扣移到较宽的区域，侧边接缝标称 0.35 mm。主键细槽可在打印后点橙色漆。外部保留 USB-C、microSD 和侧拨开关开口，电池线从内部走，外壳没有电池出线孔。装配图使用原厂板卡 STEP，并隐藏了原厂的外伸示例线，实际线束与插头需要首件验证。后盖由 USB-C 侧留出的浅撬口起盖。

- [前壳 STL](print/front.stl) · [电池后盖 STL](print/battery-cover.stl) · [前视装配](preview/assembled.png) · [背视装配](preview/assembled-back.png)
- PETG，0.4 mm 喷嘴，首件可用 0.2 mm 层高。前壳屏幕面贴床，后盖外侧贴床。
- 两件 CAD 的 45° 检查均估算零支撑。前壳原先的 3.17 mm³ 来自 USB-C 端的内围边覆盖玻璃让位槽 0.10 mm 形成的悬空小唇边，已在内侧消除。
- 用 PrusaSlicer 2.9.7 实际切片，0.4 mm 喷嘴、0.2 mm 层高、PETG、关闭支撑。前壳和后盖均生成 G-code，配置记录 `support_material = 0` 且文件没有支撑打印路径。仍需按实际打印机配置切片，并验证首件卡扣、四键、接口插拔和线束。

### Bambu Studio 项目

[LCD147-A-P1S.3mf](print/LCD147-A-P1S.3mf) 已在 Bambu Studio 打开核对，前壳与后盖同盘，P1S、0.4 mm 喷嘴、0.2 mm 层高、支撑关闭。项目内置 PLA Basic。用 PETG 打印时在 Bambu Studio 选择实际耗材对应的 PETG 预设后再切片。免支撑的实际切片记录来自上面的 PrusaSlicer 验证。

### 卡扣与首件验收

四个卡扣名义咬合 0.50 mm，弹臂越过凸台时最窄处仍约有 0.35 mm 横向余量。从设计合盖位置拉开，后盖约移动 0.30 mm 后才碰到扣位斜面。实物拔脱力、摇晃间隙与拆盖手感尚未验证。下一轮用 PETG 首件确认四扣是否都入位、握持与轻摇时是否松响、从 USB-C 一端能否拆盖，以及四键、接口和内走线是否正常。若只有轻微松响，再按实测间隙评估预压点。

v1 文件可通过 Git 标签 `lcd147-enclosure-v1.0.0` 恢复。

## 重建

在此目录运行 `cad run source/enclosure.py`，按输出的模型 ID 分别对 `lcd147_front_print_layout` 用 `cad model export ID cad/v2.10/front-and-keys.step`，再导出 `print/v2.10/front-and-keys.stl` 或 `cad model export ID cad/v2.9/battery-cover.step print/v2.9/battery-cover.stl`。装配预览使用 [Seeed 官方 STEP](https://wiki.seeedstudio.com/getting_started_1.47_inch_touch_display_esp32s3/#resources)。将其绝对路径设为 `LCD147_REFERENCE_STEP`，运行 `cad run source/preview_assembly.py`。
