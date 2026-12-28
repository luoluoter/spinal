#ifndef BODY_SERIAL_LINK_H
#define BODY_SERIAL_LINK_H

/* USB 串口即神经 —— 最小组合(一台主机 + 一根线,零网络)。
 * 帧流独占串口,启动即静默全部日志;传输细节见 link_serial.c。*/
void serial_link_start(void);

#endif
