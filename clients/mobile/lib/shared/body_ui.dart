// Keep the bundled Cupertino widgets compatible with the app Flutter SDK.
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;

const bodyBackground = Color(0xfff7f6f0);
const bodySurface = Color(0xffe8ede3);
const bodyLine = Color(0xffd5dcd3);
const bodyInk = Color(0xff202c24);
const bodyMuted = Color(0xff536359);
const bodyAccent = Color(0xff17664d);

const _bodyPadding = EdgeInsets.fromLTRB(24, 24, 24, 32);

class BodyPage extends StatelessWidget {
  const BodyPage({
    super.key,
    required this.title,
    required this.children,
    this.trailing,
  });

  final String title;
  final List<Widget> children;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => CupertinoPageScaffold(
        navigationBar: CupertinoNavigationBar(
          middle: Text(title),
          trailing: trailing,
          backgroundColor: bodyBackground,
          border: const Border(bottom: BorderSide(color: bodyLine, width: .5)),
        ),
        child: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 560),
              child: ListView(
                padding: _bodyPadding,
                keyboardDismissBehavior:
                    ScrollViewKeyboardDismissBehavior.onDrag,
                children: children,
              ),
            ),
          ),
        ),
      );
}

class BodyHeading extends StatelessWidget {
  const BodyHeading(this.title, {super.key, this.description});
  final String title;
  final String? description;

  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style: const TextStyle(
                  color: bodyInk,
                  fontSize: 33,
                  height: 1.16,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -.9)),
          if (description != null) ...[
            const SizedBox(height: 9),
            Text(description!,
                style: const TextStyle(
                    color: bodyMuted, fontSize: 15, height: 1.48)),
          ],
        ],
      );
}

class BodySection extends StatelessWidget {
  const BodySection(this.title, {super.key, this.child});
  final String title;
  final Widget? child;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 28, bottom: 9),
        child: Row(
          children: [
            Expanded(
              child: Text(title,
                  style: const TextStyle(
                      color: bodyMuted,
                      fontSize: 13,
                      fontWeight: FontWeight.w600)),
            ),
            if (child != null) child!,
          ],
        ),
      );
}

class BodyAction extends StatelessWidget {
  const BodyAction(this.label, {super.key, this.onPressed});
  final String label;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) => CupertinoButton(
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 13),
        color: bodyAccent,
        disabledColor: bodySurface,
        borderRadius: BorderRadius.circular(14),
        onPressed: onPressed,
        child: Text(label,
            style: TextStyle(
                color: onPressed == null ? bodyMuted : bodyBackground,
                fontSize: 16,
                fontWeight: FontWeight.w700)),
      );
}

class BodyRow extends StatelessWidget {
  const BodyRow({
    super.key,
    required this.icon,
    required this.title,
    this.description,
    required this.onPressed,
  });

  final IconData icon;
  final String title;
  final String? description;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) => DecoratedBox(
        decoration: const BoxDecoration(
          border: Border(bottom: BorderSide(color: bodyLine, width: .7)),
        ),
        child: CupertinoButton(
          onPressed: onPressed,
          padding: const EdgeInsets.symmetric(vertical: 14),
          child: Row(
            children: [
              SizedBox(
                  width: 34, child: Icon(icon, color: bodyAccent, size: 21)),
              const SizedBox(width: 8),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(title,
                        style: const TextStyle(
                            color: bodyInk,
                            fontSize: 16,
                            fontWeight: FontWeight.w600)),
                    if (description != null) ...[
                      const SizedBox(height: 5),
                      Text(description!,
                          style: const TextStyle(
                              color: bodyMuted, fontSize: 13, height: 1.3)),
                    ],
                  ],
                ),
              ),
              if (onPressed != null)
                const Icon(Icons.chevron_right_rounded,
                    size: 21, color: bodyMuted),
            ],
          ),
        ),
      );
}

class BodyStatus extends StatelessWidget {
  const BodyStatus(this.text, {super.key, this.busy = false});
  final String text;
  final bool busy;

  @override
  Widget build(BuildContext context) => Semantics(
        liveRegion: true,
        child: Container(
          decoration: BoxDecoration(
            color: bodySurface,
            borderRadius: BorderRadius.circular(12),
          ),
          padding: const EdgeInsets.all(14),
          child: Row(
            children: [
              if (busy)
                const CupertinoActivityIndicator()
              else
                const Icon(Icons.info_outline_rounded,
                    size: 18, color: bodyAccent),
              const SizedBox(width: 10),
              Expanded(
                child: Text(text,
                    style: const TextStyle(
                        color: bodyInk, fontSize: 14, height: 1.4)),
              ),
            ],
          ),
        ),
      );
}
