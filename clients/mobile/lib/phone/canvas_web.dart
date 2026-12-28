import 'package:flutter/widgets.dart';
import 'package:web/web.dart' as web;

class NerveCanvas extends StatelessWidget {
  const NerveCanvas({super.key, required this.organMode});

  final bool organMode;

  @override
  Widget build(BuildContext context) {
    return HtmlElementView.fromTagName(
      tagName: 'iframe',
      onElementCreated: (element) {
        final frame = element as web.HTMLIFrameElement;
        frame
          ..title = 'Body 神经系统'
          ..src = organMode
              ? 'assets/assets/nerve_canvas.html'
              : 'assets/assets/nerve_canvas.html?mode=spinal';
        frame.style
          ..border = '0'
          ..width = '100%'
          ..height = '100%';
      },
    );
  }
}
