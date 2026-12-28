// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/foundation.dart';

import 'screen_preview_unavailable.dart'
    if (dart.library.io) 'screen_preview_native.dart';

class ScreenPreviewPage extends StatelessWidget {
  const ScreenPreviewPage({super.key});

  static bool get supported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  Widget build(BuildContext context) => CupertinoPageScaffold(
        navigationBar: CupertinoNavigationBar(
          automaticallyImplyLeading: false,
          leading: CupertinoButton(
            padding: EdgeInsets.zero,
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('‹ 返回'),
          ),
          middle: const Text('LCD147 图传发送端'),
        ),
        child: const SafeArea(child: ScreenPreviewContents()),
      );
}
